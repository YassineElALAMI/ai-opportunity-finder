from datetime import datetime, timezone
from pathlib import Path
from importlib.util import find_spec
import tempfile
import unittest
from unittest.mock import MagicMock, patch

from scraper import main
from scraper.collectors import Client, collect_api, collect_feed, parse_html
from scraper.processing import Matcher, duplicate, normalize, safe_url, update_history
from scraper.language import language_allowed

NOW = datetime(2026, 12, 9, tzinfo=timezone.utc)
SOURCES, SETTINGS, COUNTRIES, KEYWORDS = main.load_config()
SOURCE = next(s for s in SOURCES if s["id"] == "anthropic")
MATCHER = Matcher(KEYWORDS)


def job(title="Junior Machine Learning Engineer", url="https://jobs.example.org/posting/12", **data):
    return normalize(dict(title=title, url=url, organization="Example Lab", location="Paris",
                          **data), SOURCE, MATCHER, COUNTRIES, SETTINGS, NOW)


class ProcessingTests(unittest.TestCase):
    def test_supported_languages_and_english_working_language(self):
        self.assertTrue(language_allowed("Machine Learning Engineer", "Build and deploy reliable language models for customers."))
        self.assertTrue(language_allowed("Ingénieur données", "Développer des pipelines de données pour une équipe de recherche."))
        self.assertTrue(language_allowed("مهندس تعلم الآلة", "نبحث عن مهندس لتطوير نماذج التعلم الآلي وتحليل البيانات."))
        self.assertTrue(language_allowed("Softwareentwickler", "Wir suchen erfahrene Entwickler für unser Team in Berlin und erwarten sehr gute Deutschkenntnisse."))
        self.assertFalse(language_allowed("Ingegnere del software", "Cerchiamo sviluppatori esperti per il nostro team a Milano e richiediamo ottima conoscenza dell'italiano."))
        self.assertTrue(language_allowed("Softwareentwickler", "Wir suchen erfahrene Entwickler. English is the working language of our team."))

    def test_only_technical_opportunities_match(self):
        for title in ["Junior Accountant", "PhD in Art History", "Graduate ML Coordinator"]:
            self.assertFalse(MATCHER.match(title, "RAG status reports and 50 mL samples"))
        self.assertTrue(MATCHER.match("RAG Engineer", "Develop retrieval and embedding pipelines"))
        self.assertTrue(MATCHER.match("Ingénieur IA", ""))
        self.assertTrue(MATCHER.match("Maschinelles Lernen", ""))
        self.assertIsNone(job("Office Manager", description="We build machine learning products."))
        self.assertIsNotNone(job("Platform Engineer", description="Build machine learning infrastructure."))

    def test_keywords_can_be_disabled(self):
        categories = {"Basics": {"enabled": True, "terms": [{"term": "Data Science", "enabled": False}]}}
        self.assertFalse(Matcher(categories).match("Data Science", ""))

    def test_url_normalization(self):
        self.assertEqual(safe_url("https://EXAMPLE.org/jobs?id=2&utm_source=abc#top"),
                         "https://example.org/jobs?id=2")
        for url in ["javascript:alert(1)", "http://127.0.0.1/jobs", "https://a:b@example.org/job",
                    "https://test.local/job", "http://example.org:9999/jobs"]:
            self.assertIsNone(safe_url(url))

    def test_relevance_ranking_and_explicit_eligibility(self):
        first = job(description="Visa sponsorship is available")
        second = job("Analyst", description="Machine Learning. We do not sponsor visas.")
        self.assertGreater(first["relevance_score"], second["relevance_score"])
        self.assertEqual(first["country"], "France")
        self.assertTrue(first["visa_sponsorship"])
        self.assertFalse(second["visa_sponsorship"])
        self.assertIsNone(job()["visa_sponsorship"])
        self.assertEqual(job(remote=True)["remote_eligibility"], "unknown")
        self.assertEqual(job(remote=True, eligibility="worldwide")["remote_eligibility"], "worldwide")

    def test_keeps_original_title_and_cleans_html(self):
        title = "Développeur Python – IA / Data"
        row = job(title, description="<script>bad()</script><p>Public &amp; useful</p>")
        self.assertEqual(row["title"], title)
        self.assertEqual(row["description_snippet"], "Public & useful")

    def test_conservative_duplicates(self):
        first = job(published="2026-12-08")
        second = job(url="https://jobs.example.org/posting/13", published="2026-12-08")
        self.assertFalse(duplicate(first, second))
        self.assertTrue(duplicate(first, dict(second, source_id="second-board")))
        self.assertFalse(duplicate(first, dict(second, source_id="second-board", location="Rabat")))

    def test_archive_rules(self):
        existing = job()
        active, archive = update_history([existing], [], [], set(), NOW, 3)
        self.assertEqual(len(active), 1)
        self.assertEqual(archive, [])
        for _ in range(3):
            active, archive = update_history(active, archive, [], {SOURCE["id"]}, NOW, 3)
        self.assertEqual(active, [])
        self.assertEqual(archive[0]["archive_reason"], "repeated_absence")
        active, archive = update_history([], [], [job(deadline="2026-12-08")], set(), NOW, 3)
        self.assertEqual(archive[0]["archive_reason"], "deadline")


class CollectorTests(unittest.TestCase):
    def test_robots_unavailable_and_disallowed(self):
        source = next(s for s in SOURCES if s["id"] == "jobicy")
        with Client(source, SETTINGS) as client:
            response = MagicMock(status_code=401, text="", is_redirect=False)
            with patch.object(client, "request", return_value=response):
                client.allowed(source["collection_url"])
            client.robots.clear()
            response.status_code = 200
            response.text = "User-agent: *\nDisallow: /api/"
            with patch.object(client, "request", return_value=response):
                with self.assertRaisesRegex(RuntimeError, "disallowed"):
                    client.allowed(source["collection_url"])

    def test_jobicy_cursor_and_fields(self):
        source = next(s for s in SOURCES if s["id"] == "jobicy")
        source = dict(source, pagination={"max_pages": 2, "page_size": 1})
        client = MagicMock()
        first = MagicMock()
        first.json.return_value = {"jobs": [{"id": 1, "jobTitle": "LLM Engineer", "url": "https://jobicy.com/jobs/1",
                                             "companyName": "Lab", "jobGeo": "Anywhere"}], "nextCursor": "abc"}
        second = MagicMock()
        second.json.return_value = {"jobs": [], "nextCursor": None}
        client.get.side_effect = [first, second]
        rows, complete = collect_api(client, source)
        self.assertEqual(rows[0]["title"], "LLM Engineer")
        self.assertEqual(rows[0]["eligibility"], "worldwide")
        self.assertIn("cursor=abc", client.get.call_args.args[0])
        self.assertFalse(complete)

    def test_json_api(self):
        response = MagicMock()
        response.json.return_value = {"jobs": [{"id": 3, "title": "ML Engineer",
                                                 "absolute_url": "https://jobs.example.org/3"}]}
        client = MagicMock()
        client.get.return_value = response
        result, full = collect_api(client, SOURCE)
        self.assertEqual(result[0]["title"], "ML Engineer")
        self.assertTrue(full)

    @unittest.skipUnless(find_spec("feedparser"), "feedparser is needed for RSS parsing")
    def test_rss(self):
        client = MagicMock()
        client.get.return_value.content = b"""<rss version="2.0"><channel><title>Example</title>
        <item><title>AI Engineer</title><link>https://example.org/1</link></item></channel></rss>"""
        jobs, full = collect_feed(client, SOURCE)
        self.assertFalse(full)
        self.assertEqual(jobs[0]["url"], "https://example.org/1")

    @unittest.skipUnless(find_spec("feedparser"), "feedparser is needed for RSS parsing")
    def test_radarak_feed_keeps_direct_jobs_and_original_title(self):
        source = next(s for s in SOURCES if s["id"] == "radarak-morocco")
        client = MagicMock()
        client.get.return_value.content = b"""<rss version="2.0"><channel><title>Jobs</title>
        <item><title>AI Engineer &#8212; Example Lab</title><link>https://radarak.online/job/ai-engineer/</link>
        <description>Example Lab &#183; Casablanca, Morocco. Skills: AI</description></item>
        <item><title>Other</title><link>https://radarak.online/#job=123</link></item></channel></rss>"""
        jobs, _ = collect_feed(client, source)
        self.assertEqual(len(jobs), 1)
        self.assertEqual(jobs[0]["title"], "AI Engineer")
        self.assertIn("Morocco", jobs[0]["location"])

    @unittest.skipUnless(find_spec("bs4"), "BeautifulSoup is needed for HTML parsing")
    def test_jsonld_and_css_cards(self):
        html = """<script type="application/ld+json">{"@graph":[{"@type":"JobPosting",
        "title":"Machine Learning Engineer","url":"/jobs/1","hiringOrganization":{"name":"Example"}}]}</script>"""
        rows, _ = parse_html(html, "https://example.org/search", {})
        self.assertEqual(rows[0]["url"], "https://example.org/jobs/1")
        self.assertEqual(rows[0]["organization"], "Example")
        rows, next_url = parse_html('<p class="job"><a href="/jobs/2">AI Engineer</a></p><a rel="next" href="?page=2">Next</a>',
                                    "https://example.org/search", {"card": ".job"})
        self.assertEqual(rows[0]["title"], "AI Engineer")
        self.assertTrue(next_url.endswith("?page=2"))

    def test_failure_keeps_published_jobs(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(main, "DATA", Path(directory)):
            path = Path(directory) / "jobs.json"
            main.atomic_write(path, [job()])
            before = path.read_bytes()
            with patch.object(main, "collect", side_effect=RuntimeError("source unavailable")):
                self.assertFalse(main.run([SOURCE], SETTINGS, COUNTRIES, KEYWORDS, None))
            self.assertEqual(before, path.read_bytes())
            self.assertEqual(main.read(Path(directory) / "sources.json")[0]["status"], "error")

    def test_validates_data(self):
        main.validate([job()], [])
        with self.assertRaises(ValueError):
            main.validate([{"id": "bad"}], [])
        with self.assertRaises(ValueError):
            main.validate([job(), job()], [])


if __name__ == "__main__":
    unittest.main()
