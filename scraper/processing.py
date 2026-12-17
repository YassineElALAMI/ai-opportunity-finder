"""Normalize public listings, match technical fields and maintain opportunity history."""
from datetime import date, datetime, timedelta, timezone
from difflib import SequenceMatcher
from email.utils import parsedate_to_datetime
from hashlib import sha256
from html import unescape
import ipaddress
import re
import unicodedata
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from .text import TextExtractor
from .language import language_allowed


def safe_url(value):
    if not isinstance(value, str) or "\\" in value or re.search(r"\s|[\x00-\x1f]", value):
        return None
    try:
        url = urlsplit(value)
        host = url.hostname
        if url.scheme not in {"http", "https"} or not host or "." not in host or url.username or url.password:
            return None
        if host.lower().rstrip(".").endswith((".localhost", ".local", ".internal")):
            return None
        if url.port not in (None, 80, 443):
            return None
        try:
            address = ipaddress.ip_address(host)
        except ValueError:
            address = None
        if address and not address.is_global:
            return None
    except ValueError:
        return None
    tracking = {"ref", "source", "fbclid", "gclid", "gh_src"}
    params = [(key, val) for key, val in parse_qsl(url.query, keep_blank_values=True)
              if not key.lower().startswith("utm_") and key.lower() not in tracking]
    return urlunsplit((url.scheme, url.netloc.lower(), url.path or "/", urlencode(sorted(params)), ""))


def plain(value):
    if value is None:
        return ""
    parser = TextExtractor()
    parser.feed(unescape(str(value)))
    parser.close()
    return " ".join(" ".join(parser.parts).split())


def fold(value):
    return re.sub(r"[\s‐‑–—-]+", " ", "".join(
        c for c in unicodedata.normalize("NFKD", str(value or "").casefold())
        if not unicodedata.combining(c))).strip()


def phrase(term):
    return re.compile(r"(?<!\w)" + re.escape(fold(term)) + r"(?!\w)")


def has(value, *terms):
    return any(phrase(term).search(fold(value)) for term in terms)


ACRONYM_CONTEXT = {
    "AI": r"\b(?:engineer|research|model|developer|automation|generative|artificial intelligence)\b",
    "ML": r"\b(?:engineer|model|research|machine learning|mlops)\b",
    "DL": r"\b(?:neural|deep learning|pytorch|tensorflow)\b",
    "RL": r"\b(?:reinforcement|policy gradient|simulation|reward)\b",
    "RAG": r"\b(?:retrieval|llm|embeddings?|vector database|language model)\b",
    "CNN": r"\b(?:neural|convolutional|model|vision|pytorch)\b",
    "RNN": r"\b(?:neural|recurrent|model|pytorch)\b",
    "NLP": r"\b(?:language|text|speech|engineer|model)\b",
    "ETL": r"\b(?:pipeline|data|warehouse|engineer)\b",
    "LLM": r"\b(?:model|ai|language|engineer|fine tuning|inference)\b",
}


class Matcher:
    def __init__(self, groups):
        self.terms = [(category, term, fold(term), phrase(term)) for category, config in groups.items()
                      if config["enabled"] and category not in {"Academic opportunities", "Professional eligibility keywords"}
                      for term in config["terms"] if isinstance(term, str) or term.get("enabled", True)
                      for term in [term if isinstance(term, str) else term["term"]]
                      if term != "Wissenschaftlicher Mitarbeiter"]

    def match(self, title, description):
        def in_text(term, folded_term, pattern, original, normalized, context=""):
            if folded_term not in normalized:
                return False
            if term not in ACRONYM_CONTEXT:
                return bool(pattern.search(normalized))
            return any(re.search(ACRONYM_CONTEXT[term], fold(original[max(0, match.start() - 65):match.end() + 65] + " " + context))
                       for match in re.finditer(r"(?<!\w)" + term + r"(?!\w)", original))
        title_text, body_text = fold(title), fold(description)
        return [(category, term, in_title) for category, term, folded_term, pattern in self.terms
                if (in_title := in_text(term, folded_term, pattern, title, title_text, description[:240]))
                or in_text(term, folded_term, pattern, description, body_text)]


COUNTRY_CODES = dict(zip(
    "MA DE FR NL BE CH LU GB IE CA US SE NO DK FI AT ES AE SA QA".split(),
    ("Morocco", "Germany", "France", "Netherlands", "Belgium", "Switzerland", "Luxembourg",
     "United Kingdom", "Ireland", "Canada", "United States", "Sweden", "Norway", "Denmark",
     "Finland", "Austria", "Spain", "United Arab Emirates", "Saudi Arabia", "Qatar")))


def country_name(explicit, location, config):
    if explicit:
        return COUNTRY_CODES.get(str(explicit).upper(), str(explicit))
    matches = set()
    for name in config["preferred"]:
        for alias in [name, *config["aliases"].get(name, [])]:
            if len(alias) <= 3:
                match = bool(re.search(r"(?<!\w)" + re.escape(alias) + r"(?!\w)", location))
            else:
                match = has(location, alias)
            if match:
                matches.add(name)
    return next(iter(matches)) if len(matches) == 1 else None


def date_value(value):
    if value is None or isinstance(value, bool):
        return None
    try:
        if isinstance(value, (float, int)):
            return datetime.fromtimestamp(value, timezone.utc).date().isoformat()
        return date.fromisoformat(str(value)[:10]).isoformat()
    except (TypeError, ValueError, OverflowError, OSError):
        try:
            return parsedate_to_datetime(str(value)).date().isoformat()
        except (TypeError, ValueError, OverflowError):
            return None


def explicit_status(text, positive, negative):
    if has(text, *negative):
        return False
    return True if has(text, *positive) else None


def normalize(raw, source, matcher, countries, settings, now):
    title = raw.get("title")
    if not isinstance(title, str) or not title.strip():
        return None
    url = safe_url(raw.get("url"))
    if not url or url in {safe_url(source[k]) for k in ("homepage", "search_url", "collection_url")}:
        return None
    parts = urlsplit(url)
    if parts.path == "/" and not parts.query:
        return None
    description = plain(raw.get("description"))
    if not language_allowed(title, description):
        return None
    matches = matcher.match(title, description)
    if not matches:
        return None
    # Employer-wide boilerplate can mention AI on every posting. A body-only
    # match needs a technical role signal in the original title.
    if not any(in_title for _, _, in_title in matches) and not has(
            title, "engineer", "developer", "scientist", "researcher", "research assistant",
            "analyst", "architect", "data", "software", "machine learning",
            "infrastructure", "security", "robotics", "phd", "doctoral",
            "intern", "devops", "platform", "ingénieur", "développeur",
            "informatique", "chercheur", "stagiaire"):
        return None
    location = plain(raw.get("location"))
    text = " ".join((title, location, description))
    country = country_name(raw.get("country") or source.get("country"), location, countries)
    phd = has(title, "phd", "ph.d", "doctorant", "doctoral", "doktorand", "doctorat", "thèse", "studentship", "doktorand")
    research = has(title, "research assistant", "research associate", "wissenschaftlicher mitarbeiter",
                   "postdoc", "postdoctoral", "research fellow", "chercheur")
    kind = ("phd" if phd else "research" if research or source["type"] == "academic"
            else "freelance" if source["type"] == "freelance projects"
            else "internship" if has(title, "internship", "intern", "stagiaire", "praktikum") else "job")
    senior = has(title, "senior", "staff", "principal", "director", "head of", "lead")
    junior = not senior and has(title, "junior", "entry level", "graduate", "new grad", "débutant", "intern", "internship")
    remote = raw.get("remote")
    if remote is None and (source["type"] == "remote" or has(location, "remote", "télétravail") or has(title, "remote")):
        remote = True
    eligibility = raw.get("eligibility")
    if remote is True and eligibility in {None, "unknown"}:
        if has(text, "worldwide remote", "work from anywhere in the world", "remote worldwide", "anywhere in the world"):
            eligibility = "worldwide"
        elif has(text, "must be based in", "must reside in", "remote friendly travel required"):
            eligibility = "restricted"
    if remote is not True:
        eligibility = None
    visa = explicit_status(text, ("visa sponsorship available", "we sponsor visas", "we offer visa sponsorship",
                                 "visa sponsorship is provided", "sponsorship is available"),
                           ("no visa sponsorship", "unable to sponsor", "cannot sponsor", "visa sponsorship is not available",
                            "do not sponsor", "do not sponsor visas", "not eligible for visa sponsorship", "without visa sponsorship",
                            "without sponsorship", "visa sponsorship will not be provided"))
    relocation = explicit_status(text, ("relocation assistance available", "relocation assistance is available",
                                        "we offer relocation assistance", "relocation support is provided"),
                                 ("no relocation assistance", "relocation assistance is not available",
                                  "relocation assistance is not provided"))
    funded = explicit_status(text, ("fully funded", "funded phd", "thèse financée", "phd studentship", "paid doctoral employment"),
                             ("self funded", "unfunded"))
    published = date_value(raw.get("published"))
    weight = settings["weights"]
    score = sum(weight["title" if in_title else "description"] for _, _, in_title in matches)
    for eligible, name in [
        (junior, "junior"), (phd and funded, "funded_phd"), (eligibility == "worldwide", "worldwide"),
        (visa, "sponsorship"), (relocation, "relocation"), (country in countries["preferred"], "preferred_country"),
        (published and now.date() - timedelta(days=7) <= date.fromisoformat(published) <= now.date(), "recent"),
    ]:
        if eligible:
            score += weight[name]
    key = f"{source['id']}:{raw['origin_id']}" if raw.get("origin_id") else url
    return {
        "id": sha256(key.encode()).hexdigest()[:24], "title": title, "organization": plain(raw.get("organization")) or None,
        "original_url": raw["url"] if source["id"] == "himalayas" else url, "source_id": source["id"], "source_name": source["name"], "source_url": source["homepage"],
        "country": country, "location": location or None, "opportunity_type": kind,
        "categories": sorted({category for category, _, _ in matches}),
        "matched_keywords": sorted({term for _, term, _ in matches}), "description_snippet": description[:250] or None,
        "published_at": published, "deadline": date_value(raw.get("deadline")), "first_seen_at": now.isoformat(),
        "last_seen_at": now.isoformat(), "remote": remote, "remote_eligibility": (eligibility or "unknown") if remote else None,
        "visa_sponsorship": visa, "relocation_assistance": relocation, "experience_level": "senior" if senior else "junior" if junior else None,
        "funding_status": "funded" if funded else "unfunded" if funded is False else None,
        "salary": raw.get("salary"), "currency": raw.get("currency"), "relevance_score": score, "status": "active",
    }


def duplicate(left, right):
    if left["id"] == right["id"] or safe_url(left["original_url"]) == safe_url(right["original_url"]):
        return True
    if left["source_id"] == right["source_id"] == "kth":
        def posting_number(job):
            return re.search(r"(?:lediga-jobb/|jobID:)(\d+)", job["original_url"], re.I)
        a, b = posting_number(left), posting_number(right)
        if a and b and a[1] == b[1]:
            return True
    if left["source_id"] == right["source_id"]:
        return False
    identity_fields = ("organization", "location", "published_at")
    if not all(fold(left[key]) and fold(left[key]) == fold(right[key]) for key in identity_fields):
        return False
    a, b = (fold(job["title"]) for job in (left, right))
    a, b = (re.sub(r"[,:().]", "", title) for title in (a, b))
    return a == b or (sorted(a.split()) == sorted(b.split()) and SequenceMatcher(None, a, b).ratio() >= .96)


def update_history(current, archived, incoming, complete, now, absence_runs):
    history = {job["id"]: job for job in [*archived, *current]}
    updated = {}
    seen_at = now.isoformat()
    def identity(job):
        parts = tuple(fold(job.get(key)) for key in ("organization", "location", "published_at"))
        return parts if all(parts) else None

    def posting_number(job):
        if job["source_id"] != "kth":
            return None
        match = re.search(r"(?:lediga-jobb/|jobID:)(\d+)", job["original_url"], re.I)
        return match[1] if match else None

    def make_index(rows):
        by_url, by_kth, by_identity = {}, {}, {}
        for row in rows:
            by_url.setdefault(safe_url(row["original_url"]), row)
            if number := posting_number(row):
                by_kth.setdefault(number, row)
            if key := identity(row):
                by_identity.setdefault(key, []).append(row)
        return by_url, by_kth, by_identity

    def find_match(job, index):
        by_url, by_kth, by_identity = index
        if match := by_url.get(safe_url(job["original_url"])):
            return match
        if number := posting_number(job):
            if match := by_kth.get(number):
                return match
        if key := identity(job):
            return next((row for row in by_identity.get(key, ()) if duplicate(row, job)), None)
        return None

    history_index = make_index(history.values())
    updated_index = ({}, {}, {})
    for job in incoming:
        previous = history.get(job["id"]) or find_match(job, history_index)
        if previous:
            job["id"] = previous["id"]
            job["first_seen_at"] = previous["first_seen_at"]
            for field in ("published_at", "deadline", "salary", "currency"):
                if job[field] is None and job["source_id"] == previous["source_id"]:
                    job[field] = previous[field]
        if job["id"] in updated:
            continue
        twin = find_match(job, updated_index)
        if twin:
            continue
        job["misses"] = 0
        updated[job["id"]] = job
        url_index, kth_index, identity_index = updated_index
        url_index.setdefault(safe_url(job["original_url"]), job)
        if number := posting_number(job):
            kth_index.setdefault(number, job)
        if key := identity(job):
            identity_index.setdefault(key, []).append(job)
    for job in current:
        if job["id"] not in updated:
            job = dict(job)
            if job["source_id"] in complete:
                job["misses"] = job.get("misses", 0) + 1
            updated[job["id"]] = job
    archive = {job["id"]: job for job in archived
               if job["id"] not in updated and job["source_id"] != "himalayas"}
    active = []
    for job in updated.values():
        past_deadline = job["deadline"] and job["deadline"] < now.date().isoformat()
        missing = job.get("misses", 0) >= absence_runs
        if past_deadline or missing:
            if job["source_id"] == "himalayas":
                continue
            archive[job["id"]] = dict(job, status="expired", archived_at=seen_at,
                                      archive_reason="deadline" if past_deadline else "repeated_absence")
        else:
            active.append(job)
    return sorted(active, key=lambda job: (-job["relevance_score"], job["id"])), sorted(
        archive.values(), key=lambda job: (job["first_seen_at"], job["id"]), reverse=True)
