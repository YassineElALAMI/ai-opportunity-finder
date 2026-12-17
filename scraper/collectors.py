"""Public read-only collectors. An incomplete page set cannot age listings out."""
import json
import re
import time
from urllib.parse import urlencode, urljoin, urlsplit

import requests
from tenacity import retry, retry_if_exception_type, stop_after_attempt, wait_exponential

from .processing import plain, safe_url


class TemporaryError(Exception):
    pass


class Client:
    def __init__(self, source, settings):
        self.session = requests.Session()
        self.agent = settings["robots_user_agent"]
        self.session.headers["User-Agent"] = self.agent + "/1.0 (public opportunity discovery)"
        self.timeout = settings["timeout_seconds"]
        self.delay = source["rate_limit_seconds"]
        self.robots = {}
        self.next_request = 0

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.session.close()

    @retry(retry=retry_if_exception_type((TemporaryError, requests.ConnectionError, requests.Timeout)),
           stop=stop_after_attempt(3), wait=wait_exponential(min=1, max=8), reraise=True)
    def request(self, url):
        time.sleep(max(0, self.next_request - time.monotonic()))
        self.next_request = time.monotonic() + self.delay
        response = self.session.get(url, timeout=self.timeout, allow_redirects=False)
        if response.status_code == 429 or 500 <= response.status_code < 600:
            if response.headers.get("Retry-After"):
                raise RuntimeError("Source requested a retry delay. Collection deferred to the next run.")
            raise TemporaryError(f"HTTP {response.status_code}")
        return response

    def allowed(self, url):
        from protego import Protego
        if not safe_url(url):
            raise ValueError("Expected a public HTTP(S) URL")
        parts = urlsplit(url)
        origin = f"{parts.scheme}://{parts.netloc}"
        if origin not in self.robots:
            response = self.request(origin + "/robots.txt")
            # RFC 9309 treats a 4xx robots response (except rate limiting) as unavailable.
            if 400 <= response.status_code < 500 and response.status_code != 429:
                policy = Protego.parse("")
            else:
                response.raise_for_status()
                if response.is_redirect or "<html" in response.text[:500].lower():
                    raise RuntimeError("Could not verify robots.txt")
                policy = Protego.parse(response.text)
            self.robots[origin] = policy
        policy = self.robots[origin]
        self.delay = max(self.delay, policy.crawl_delay(self.agent) or 0)
        if not policy.can_fetch(url, self.agent):
            raise RuntimeError("Collection disallowed by robots.txt")

    def get(self, url):
        for _ in range(6):
            self.allowed(url)
            response = self.request(url)
            if response.is_redirect:
                url = urljoin(url, response.headers["Location"])
                continue
            response.raise_for_status()
            return response
        raise RuntimeError("Too many redirects")


def field(row, path, default=None):
    for key in path.split("."):
        if not isinstance(row, dict):
            return default
        row = row.get(key)
    return default if row is None else row


def item(title, url, **fields):
    return dict(title=title, url=url, **fields)


def from_api(row, source):
    method = source["method"]
    name = source["name"]
    if method == "greenhouse":
        return item(row["title"], row["absolute_url"], origin_id=row["id"],
                    organization=row.get("company_name") or name,
                    location=field(row, "location.name"), description=row.get("content"),
                    published= row.get("first_published"))
    if method == "lever":
        return item(row["text"], row["hostedUrl"], origin_id=row["id"], organization=name,
                    location=field(row, "categories.location"), description=row.get("descriptionPlain"),
                    remote=True if row.get("workplaceType") == "remote" else None)
    if method == "ashby":
        if row.get("isListed") is False:
            return None
        return item(row["title"], row["jobUrl"], origin_id=row.get("id"), organization=name,
                    location=row.get("location"), description=row.get("descriptionPlain"),
                    published=row.get("publishedAt"),
                    remote=({"Remote": True, "Hybrid": False, "OnSite": False}.get(
                        row.get("workplaceType"), row.get("isRemote"))),
                    country=field(row, "address.postalAddress.addressCountry"),
                    salary=field(row, "compensation.compensationTierSummary"))
    if method == "smartrecruiters":
        location = row.get("location", {})
        return item(row["name"], row.get("postingUrl") or f"https://jobs.smartrecruiters.com/{row['company']['identifier']}/{row['id']}",
                    origin_id=row["id"], organization=row["company"]["name"],
                    location=", ".join(filter(None, [location.get("city"), location.get("country")])),
                    country=location.get("country"), published=row.get("releasedDate"),
                    remote=True if location.get("remote") is True else None)
    if source["id"] == "himalayas":
        restrictions = row.get("locationRestrictions") or []
        return item(row["title"], row["applicationLink"], origin_id=row.get("guid"),
                    organization=row.get("companyName"), location=", ".join(restrictions) or None,
                    description=row.get("description"), published=row.get("pubDate"),
                    deadline=row.get("expiryDate"), remote=True,
                    eligibility="restricted" if restrictions else (
                        "unknown" if row.get("timezoneRestrictions") else "worldwide"),
                    salary="–".join(str(row[k]) for k in ("minSalary", "maxSalary") if row.get(k) is not None) or None,
                    currency=row.get("currency"))
    if source["id"] == "jobicy":
        geo = row.get("jobGeo") or ""
        return item(row["jobTitle"], row["url"], origin_id=row.get("id"),
                    organization=row.get("companyName"), location=geo,
                    description=row.get("jobDescription") or row.get("jobExcerpt"),
                    published=row.get("pubDate"), deadline=row.get("expiryDate"),
                    remote=True, eligibility="worldwide" if geo.casefold() in {"anywhere", "worldwide"} else "restricted",
                    salary="-".join(str(row[k]) for k in ("salaryMin", "salaryMax") if row.get(k) is not None) or None,
                    currency=row.get("salaryCurrency"))
    mapping = source.get("fields", {"title": "title", "url": "url"})
    record = {key: field(row, path) for key, path in mapping.items()}
    if source["id"] == "remotive":
        region = str(record.get("location") or "").strip().casefold()
        record["remote"] = True
        record["eligibility"] = "worldwide" if region == "worldwide" else "restricted" if region else "unknown"
    return record


def collect_api(client, source):
    method = source["method"]
    pagination = source["pagination"]
    base_url = source["collection_url"]
    path = {"ashby": "jobs", "greenhouse": "jobs", "smartrecruiters": "content"}.get(
        method, "jobs" if source["id"] in {"himalayas", "jobicy"} else source.get("items_path", ""))
    paged = method == "smartrecruiters" or source["id"] in {"himalayas", "jobicy"} or bool(source.get("offset_pagination"))
    size = pagination["page_size"]
    records = []
    cursor = None
    for page in range(pagination["max_pages"]):
        params = {"limit": size, "offset": page * size}
        if source["id"] in {"himalayas", "jobicy"}:
            params = {"limit" if source["id"] == "himalayas" else "count": size}
            if cursor:
                params["cursor"] = cursor
        suffix = ("&" if "?" in base_url else "?") + urlencode(params)
        payload = client.get(base_url + suffix if paged else base_url).json()
        rows = field(payload, path) if path else payload
        if not isinstance(rows, list):
            raise ValueError("Unexpected response structure")
        records.extend(record for row in rows if (record := from_api(row, source)) is not None)
        if not paged:
            return records, method != "json" or bool(source.get("full_listing"))
        if source["id"] in {"himalayas", "jobicy"}:
            previous_cursor, cursor = cursor, payload.get("nextCursor")
            if not cursor or cursor == previous_cursor:
                return records, False
            continue
        total = payload.get("totalFound", payload.get("totalCount")) if isinstance(payload, dict) else None
        if (isinstance(total, int) and (page * size) + len(rows) >= total) or len(rows) < size:
            return records, True
    return records, False


def collect_feed(client, source):
    import feedparser
    feed = feedparser.parse(client.get(source["collection_url"]).content)
    if feed.bozo and not feed.entries:
        raise ValueError("Unable to parse feed")
    records = [item(e.get("title"), e.get("link"), origin_id=e.get("id"),
                    organization=e.get("author"), description=e.get("summary"),
                    published=e.get("published")) for e in feed.entries]
    if source["id"] == "radarak-morocco":
        records = [record for record in records if
                   urlsplit(record.get("url") or "").path.startswith("/job/")]
        for record in records:
            summary = plain(record.get("description"))
            parts = summary.split(" · ")
            organization = parts[0].strip()
            if organization and record["title"].endswith(" — " + organization):
                record["title"] = record["title"][:-(len(organization) + 3)]
            record["organization"] = organization or None
            record["location"] = parts[1].strip() if len(parts) > 1 and parts[1].strip().lower() != "remote" else None
            record["remote"] = len(parts) > 1 and parts[1].strip().lower() == "remote"
    if source["id"] == "kth":
        for record in records:
            record["organization"] = source["name"]
            deadline = re.search(
                r"(?:last application date|application deadline|sista ansökningsdag)\s*:?\s*(\d{4}-\d{2}-\d{2})",
                plain(record["description"]), re.I)
            if deadline:
                record["deadline"] = deadline[1]
    return records, False


def job_nodes(data):
    if isinstance(data, list):
        for node in data:
            yield from job_nodes(node)
    elif isinstance(data, dict):
        kinds = data.get("@type", [])
        if "JobPosting" in ([kinds] if isinstance(kinds, str) else kinds):
            yield data
        for key in ("@graph", "mainEntity", "itemListElement", "item"):
            if key in data:
                yield from job_nodes(data[key])


def parse_html(html, url, selectors, detail=False):
    from bs4 import BeautifulSoup
    soup = BeautifulSoup(html, "lxml")
    records = []
    for script in soup.select('script[type="application/ld+json"]'):
        try:
            data = json.loads(script.string or "")
        except ValueError:
            continue
        for row in job_nodes(data):
            address = row.get("jobLocation") or {}
            if isinstance(address, list):
                address = address[0] if address else {}
            country = field(address, "address.addressCountry")
            records.append(item(row.get("title"), row.get("url") or (url if detail else None),
                                organization=field(row, "hiringOrganization.name"),
                                country=country.get("name") if isinstance(country, dict) else country,
                                location=field(address, "address.addressLocality"),
                                description=row.get("description"), deadline=row.get("validThrough"),
                                published=row.get("datePosted"), salary=field(row, "baseSalary.value.value"),
                                currency=field(row, "baseSalary.currency"),
                                remote=True if row.get("jobLocationType") == "TELECOMMUTE" else None))
    if not records and selectors.get("card"):
        for card in soup.select(selectors["card"]):
            link = card.select_one(selectors.get("link", "a[href]"))
            if link is None or not link.get("href"):
                continue
            def text_for(key):
                element = card.select_one(selectors[key]) if selectors.get(key) else None
                return element.get_text(" ", strip=True) if element else None
            records.append(item(text_for("title") or link.get_text(" ", strip=True), link["href"],
                                organization=text_for("organization"), location=text_for("location"),
                                description=text_for("description"), deadline=text_for("deadline"),
                                published=text_for("published")))
    for record in records:
        if record.get("url"):
            record["url"] = urljoin(url, record["url"])
    next_link = soup.select_one(selectors.get("next", 'a[rel="next"]'))
    return records, urljoin(url, next_link["href"]) if next_link and next_link.get("href") else None


def browser_html(client, url, ready_selector):
    from playwright.sync_api import sync_playwright
    client.allowed(url)
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        context = browser.new_context(user_agent=client.agent, service_workers="block")
        page = context.new_page()
        def route_request(route):
            if route.request.method not in {"GET", "HEAD"} or route.request.resource_type in {"image", "font", "media"}:
                route.abort()
                return
            if urlsplit(route.request.url).netloc != urlsplit(url).netloc:
                route.abort()
                return
            try:
                client.allowed(route.request.url)
            except (RuntimeError, ValueError, requests.RequestException, TemporaryError):
                route.abort()
                return
            time.sleep(max(0, client.next_request - time.monotonic()))
            client.next_request = time.monotonic() + client.delay
            route.continue_()
        page.route("**/*", route_request)
        response = page.goto(url, wait_until="domcontentloaded", timeout=client.timeout * 1000)
        if not response or response.status >= 400:
            raise RuntimeError(f"Browser HTTP {response.status if response else 'unknown'}")
        if ready_selector:
            page.locator(ready_selector).first.wait_for(timeout=client.timeout * 1000)
        return page.content(), page.url


def collect_html(client, source):
    url = source["collection_url"]
    records = []
    seen = set()
    for _ in range(source["pagination"]["max_pages"]):
        if url in seen:
            raise ValueError("Pagination loop")
        seen.add(url)
        if source["method"] == "browser":
            html, page_url = browser_html(client, url, source["selectors"].get("ready") or source["selectors"].get("card"))
        else:
            page = client.get(url)
            html, page_url = page.text, page.url
        entries, next_url = parse_html(html, page_url, source["selectors"], source.get("detail_page", False))
        records.extend(entries)
        if not next_url:
            return records, bool(source.get("full_listing")) and bool(records)
        url = next_url
    return records, False


def collect(source, settings):
    with Client(source, settings) as client:
        method = source["method"]
        if method in {"rss", "atom"}:
            return collect_feed(client, source)
        if method in {"html", "jsonld", "browser"}:
            return collect_html(client, source)
        return collect_api(client, source)
