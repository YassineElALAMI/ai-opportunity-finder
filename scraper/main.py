"""Collect, validate and publish opportunities from the project directory."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import json
import logging
import os
from pathlib import Path
import tempfile
import time

from .collectors import collect
from .processing import Matcher, normalize, safe_url, update_history
from .language import language_allowed

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "public" / "data"
CONFIG = ROOT / "config"
METHODS = {"greenhouse", "ashby", "lever", "smartrecruiters", "json", "rss", "atom", "html", "jsonld", "browser", "manual"}
FIELDS = set("""id title organization original_url source_name source_url country location opportunity_type categories
matched_keywords description_snippet published_at deadline first_seen_at last_seen_at remote remote_eligibility visa_sponsorship
relocation_assistance experience_level funding_status salary currency relevance_score status source_id""".split())


def read(path, default=None):
    if not path.exists() and default is not None:
        return default
    return json.loads(path.read_text(encoding="utf-8"))


def load_config():
    sources = read(CONFIG / "websites.json")
    settings = read(CONFIG / "settings.json")
    countries = read(CONFIG / "countries.json")
    keywords = read(CONFIG / "keywords.json")
    ids = set()
    for source in sources:
        if source["id"] in ids or source["method"] not in METHODS or not isinstance(source["enabled"], bool):
            raise ValueError(f"Invalid source id, method or enabled flag: {source['id']}")
        ids.add(source["id"])
        if not all(safe_url(source[key]) for key in ("homepage", "search_url")):
            raise ValueError(f"Invalid source URL: {source['id']}")
        if source["enabled"] and (source["method"] == "manual" or not safe_url(source["collection_url"])):
            raise ValueError(f"Invalid collector: {source['id']}")
        pagination = source["pagination"]
        if not 1 <= pagination["max_pages"] <= 50 or not 1 <= pagination["page_size"] <= 100 or source["rate_limit_seconds"] < .2:
            raise ValueError(f"Invalid pagination or request rate: {source['id']}")
    if not 1 <= settings["workers"] <= 8 or settings["absence_runs"] < 2 or not 1 <= settings["timeout_seconds"] <= 60:
        raise ValueError("Invalid settings")
    if not countries["preferred"] or not isinstance(countries["aliases"], dict):
        raise ValueError("Invalid country configuration")
    for group in keywords.values():
        if not isinstance(group["enabled"], bool) or not isinstance(group["terms"], list):
            raise ValueError("Invalid keyword group")
        for term in group["terms"]:
            if isinstance(term, dict):
                if not isinstance(term.get("enabled", True), bool):
                    raise ValueError("Invalid keyword enabled flag")
                term = term.get("term")
            if not isinstance(term, str) or not term.strip():
                raise ValueError("Invalid keyword")
    return sources, settings, countries, keywords


def validate(active, archived):
    ids = set()
    for rows, status in [(active, "active"), (archived, "expired")]:
        if not isinstance(rows, list):
            raise ValueError("Expected an array of opportunities")
        for job in rows:
            if (FIELDS - job.keys() or job["id"] in ids or job["status"] != status
                or not safe_url(job["original_url"]) or not safe_url(job["source_url"])
                or not isinstance(job["title"], str) or not job["title"].strip()
                or not isinstance(job["categories"], list) or not isinstance(job["matched_keywords"], list)
                or not isinstance(job["relevance_score"], (int, float))):
                raise ValueError(f"Invalid opportunity: {job.get('id')}")
            for key in ("first_seen_at", "last_seen_at"):
                if datetime.fromisoformat(job[key]).tzinfo is None:
                    raise ValueError("Timestamps must include timezone")
            ids.add(job["id"])


def atomic_write(path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    encoded = json.dumps(payload, indent=2, ensure_ascii=False, allow_nan=False) + "\n"
    if path.exists() and path.read_text(encoding="utf-8") == encoded:
        return
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", newline="\n", dir=path.parent, delete=False) as stream:
        temporary = Path(stream.name)
        stream.write(encoded)
        stream.flush()
        os.fsync(stream.fileno())
    try:
        for attempt in range(3):
            try:
                temporary.replace(path)
                break
            except PermissionError:
                if attempt == 2:
                    raise
                time.sleep(.1)
    finally:
        temporary.unlink(missing_ok=True)


def statistics(jobs, health, now):
    return {
        "total": len(jobs), "new": sum(datetime.fromisoformat(j["first_seen_at"]) > now - timedelta(days=1) for j in jobs),
        "remote": sum(j["remote"] is True for j in jobs),
        "phd": sum(j["opportunity_type"] == "phd" and j["funding_status"] == "funded" for j in jobs),
        "morocco": sum(j["country"] == "Morocco" and j["opportunity_type"] in {"job", "internship"} for j in jobs),
        "international": sum(j["country"] not in (None, "Morocco") and j["opportunity_type"] in {"job", "internship"} for j in jobs),
        "freelance": sum(j["opportunity_type"] == "freelance" for j in jobs),
        "sources": sum(source["enabled"] and source["status"] == "healthy" for source in health),
        "errors": sum(source["status"] == "error" for source in health),
    }


def run(sources, settings, countries, keywords, source_ids):
    current = read(DATA / "jobs.json", [])
    for job in current:
        if job["source_id"] == "radarak-morocco" and not job.get("location"):
            job["country"] = None
            organization = (job.get("organization") or "").split(" · ", 1)[0]
            if organization and job["title"].endswith(" — " + organization):
                job["title"] = job["title"][:-(len(organization) + 3)]
                job["organization"] = organization
    archive = read(DATA / "archived_jobs.json", [])
    previous = {row["id"]: row for row in read(DATA / "sources.json", [])}
    health = {source["id"]: dict(previous.get(source["id"], {}), id=source["id"], name=source["name"],
                                homepage=source["homepage"], search_url=source["search_url"], enabled=source["enabled"],
                                method=source["method"], source_type=source["type"], coverage=source["coverage"],
                                status=("manual" if source["method"] == "manual" else "disabled" if not source["enabled"]
                                        else previous.get(source["id"], {}).get("status", "pending"))) for source in sources}
    now = datetime.now(timezone.utc)
    matcher = Matcher(keywords)
    selected = [source for source in sources if source["enabled"] and (not source_ids or source["id"] in source_ids)]
    if not selected:
        raise ValueError("No enabled sources selected")
    full, incoming, successes = set(), [], 0
    with ThreadPoolExecutor(max_workers=settings["workers"]) as pool:
        futures = [(source, pool.submit(collect, source, settings)) for source in selected]
        for source, future in futures:
            row = health[source["id"]]
            row["last_attempt"] = now.isoformat()
            try:
                records, complete = future.result()
                accepted = [job for raw in records if (job := normalize(raw, source, matcher, countries, settings, now))]
                if records and not any(isinstance(raw.get("url"), str) and safe_url(raw["url"]) for raw in records):
                    raise ValueError("Response contains no valid posting links")
                incoming.extend(accepted)
                if complete:
                    full.add(source["id"])
                successes += 1
                row.update(status="healthy", last_success=now.isoformat(), last_error=None,
                           collected=len(accepted), retrieved=len(records), complete=complete)
                logging.info("%s: %s relevant of %s (%s)", source["name"], len(accepted), len(records),
                             "full listing" if complete else "partial listing")
            except Exception as error:
                row.update(status="error", last_error=" ".join(str(error).split())[:250])
                logging.error("%s: %s", source["name"], row["last_error"])
    if successes:
        current, archive = update_history(current, archive, incoming, full, now, settings["absence_runs"])
        enabled_ids = {source["id"] for source in sources if source["enabled"]}
        stale = [job for job in current if job["source_id"] not in enabled_ids or
                 not language_allowed(job["title"], job.get("description_snippet"))]
        stale_ids = {job["id"] for job in stale}
        current = [job for job in current if job["id"] not in stale_ids]
        archive.extend(dict(job, status="expired", archived_at=now.isoformat(),
                            archive_reason="source_disabled" if job["source_id"] not in enabled_ids else "unsupported_language")
                       for job in stale)
        validate(current, archive)
        atomic_write(DATA / "jobs.json", current)
        atomic_write(DATA / "archived_jobs.json", archive)
        atomic_write(DATA / "last_update.json", {"last_success": now.isoformat()})
        atomic_write(DATA / "stats.json", statistics(current, list(health.values()), now))
    atomic_write(DATA / "sources.json", list(health.values()))
    return successes > 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", action="append", help="Collect only this enabled source ID. Repeat for multiple sources.")
    parser.add_argument("--validate-config", action="store_true")
    parser.add_argument("--validate-data", action="store_true")
    args = parser.parse_args()
    logging.basicConfig(format="%(levelname)s %(message)s", level=logging.INFO)
    config = load_config()
    if args.validate_config or args.validate_data:
        if args.validate_data:
            validate(read(DATA / "jobs.json"), read(DATA / "archived_jobs.json"))
        print("Validation passed")
        return 0
    if args.source:
        enabled = {source["id"] for source in config[0] if source["enabled"]}
        if missing := set(args.source) - enabled:
            parser.error(f"Unknown or disabled source: {', '.join(sorted(missing))}")
    return 0 if run(*config, args.source) else 2


if __name__ == "__main__":
    raise SystemExit(main())
