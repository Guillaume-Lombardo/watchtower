import datetime as dt
import sys
import tempfile
import unittest
from dataclasses import FrozenInstanceError
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import watchtower as wt  # noqa: E402

D = dt.date


class BudgetTests(unittest.TestCase):
    def test_call_limits_and_minimum_remaining(self):
        clock = mock.Mock(return_value=100.0)
        budget = wt.Budget.scheduled(clock)
        self.assertEqual(budget.timeout(9000), 6000)
        self.assertEqual(budget.timeout(300), 300)
        clock.return_value = 5980.0
        self.assertEqual(budget.timeout(300), 120)
        clock.return_value += 0.1
        with mock.patch.object(wt.subprocess, "run") as run:
            with self.assertRaisesRegex(wt.PipelineError, "épuisé"):
                wt.provider_levels(budget)
            with self.assertRaisesRegex(wt.PipelineError, "épuisé"):
                wt.check_urls({"https://example.org"}, budget=budget)
            run.assert_not_called()
        self.assertEqual(wt.Budget().timeout(9000), 9000)

    def test_retry_uses_the_time_left_after_the_first_attempt(self):
        clock = mock.Mock(return_value=0.0)
        budget = wt.Budget.scheduled(clock)
        timeouts = []

        def run(*args, timeout):
            timeouts.append(timeout)
            if len(timeouts) == 1:
                clock.return_value = 5750.0
                raise wt.PipelineError("panne")
            return '{"items":[]}'

        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(wt.RUNNERS, {"codex": run}), \
                mock.patch.object(wt.routing, "which", return_value="codex"), \
                mock.patch.object(wt, "provider_levels", return_value={}):
            wt.research.research_all("p", wt.SCHEMAS / "research.schema.json", Path(tmp), "t", ["codex"],
                                     clients=wt.clients(), log=wt.log, budget=budget)
        self.assertEqual(timeouts, [3600, 250])


class EditionTests(unittest.TestCase):
    def test_runs_isolate_state_and_snapshot_generated_files(self):
        with tempfile.TemporaryDirectory() as work:
            ed = wt.edition("weekly", D(2026, 11, 23), Path(work))
            with self.assertRaises(FrozenInstanceError):
                setattr(ed, "published", D(2026, 11, 30))
            first, retry = wt.RunContext(ed), wt.RunContext(ed)
            first.pages["url"] = {"verdict": "dead", "page_date": None}
            first.save_raw("claims.json", {})
            result = first.finish("Texte")
            first.files.clear()
            self.assertEqual(result.edition, ed)
            self.assertEqual(result.files, wt.publisher().inventory(ed))
            self.assertEqual(len(result.files), 2)
            self.assertEqual((retry.pages, retry.files), ({}, {}))
            self.assertIsNot(first.steps, retry.steps)

    def test_weekly_period_is_previous_monday_to_sunday(self):
        ed = wt.edition("weekly", D(2026, 11, 23))
        self.assertEqual((ed.start, ed.end), (D(2026, 11, 16), D(2026, 11, 22)))
        self.assertTrue(str(ed.path).endswith("weekly/2026-11-23_ai-weekly.md"))

    def test_monthly_period_is_previous_month(self):
        ed = wt.edition("monthly", D(2027, 3, 1))
        self.assertEqual((ed.start, ed.end), (D(2027, 2, 1), D(2027, 2, 28)))
        self.assertTrue(str(ed.path).endswith("monthly/2027-03-01_ai-monthly.md"))

    def test_yearly_period(self):
        ed = wt.edition("yearly", D(2026, 12, 20))
        self.assertEqual((ed.start, ed.end), (D(2026, 1, 1), D(2026, 12, 19)))
        self.assertTrue(str(ed.path).endswith("yearly/2026-12-20_ai-yearly.md"))

    def test_default_year_without_an_archive_and_invalid_previous_end(self):
        with mock.patch.object(wt, "previous_year", return_value=None) as previous:
            ed = wt.default_edition("yearly", D(2028, 12, 19))
            self.assertEqual((ed.published, ed.start), (D(2027, 12, 20), D(2026, 12, 20)))
            previous.assert_called_once_with(D(2027, 12, 19))
            previous.return_value = ("2027-12-20", dict(type="yearly", published="2027-12-20", period_end="2027-12-20"))
            with self.assertRaisesRegex(wt.PipelineError, "précédente invalide"):
                wt.default_edition("yearly", D(2028, 12, 20))

    def test_wrong_publication_day_is_refused(self):
        with self.assertRaises(wt.PipelineError):
            wt.edition("weekly", D(2026, 11, 24))
        with self.assertRaises(wt.PipelineError):
            wt.edition("monthly", D(2026, 12, 2))


class DueTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.patch = mock.patch.object(wt, "ROOT", self.root)
        self.patch.start()

    def tearDown(self):
        self.patch.stop()
        self.tmp.cleanup()

    def kinds(self, day):
        return [(e.kind, e.published) for e in wt.due_editions(day)]

    def test_nothing_before_first_edition(self):
        self.assertEqual(self.kinds(D(2026, 11, 17)), [])

    def test_monday_weekly_and_catch_up_during_the_week(self):
        self.assertEqual(self.kinds(D(2026, 11, 23)), [("weekly", D(2026, 11, 23))])
        self.assertEqual(self.kinds(D(2026, 11, 26)), [("weekly", D(2026, 11, 23))])

    def test_nothing_when_weekly_exists(self):
        path = wt.edition("weekly", D(2026, 11, 23)).path
        path.parent.mkdir(parents=True)
        path.write_text("x")
        self.assertEqual(self.kinds(D(2026, 11, 24)), [])

    def test_weekly_before_monthly_on_a_monday_first(self):
        # Le 1er mars 2027 est un lundi.
        self.assertEqual(self.kinds(D(2027, 3, 1)),
                         [("weekly", D(2027, 3, 1)), ("monthly", D(2027, 3, 1))])

    def test_monthly_catch_up_stops_after_the_7th(self):
        self.assertIn(("monthly", D(2026, 12, 1)), self.kinds(D(2026, 12, 7)))
        self.assertNotIn(("monthly", D(2026, 12, 1)), self.kinds(D(2026, 12, 8)))

    def test_yearly_from_december_20(self):
        self.assertNotIn("yearly", [k for k, _ in self.kinds(D(2026, 12, 19))])
        self.assertIn(("yearly", D(2026, 12, 20)), self.kinds(D(2026, 12, 20)))
        self.assertIn(("yearly", D(2026, 12, 20)), self.kinds(D(2026, 12, 31)))


def trend_url(day, n=0):
    """Page tendance X dont l'identifiant encode midi (heure de Paris) du jour donné."""
    ms = int(dt.datetime(day.year, day.month, day.day, 12, tzinfo=wt.TZ).timestamp() * 1000)
    return f"https://x.com/i/trending/{((ms - wt.X_EPOCH_MS) << 22) + n}"


class HelperTests(unittest.TestCase):
    def test_normalize_url(self):
        self.assertEqual(wt.normalize_url("http://www.Example.com/a/?utm_source=x&id=2#top"),
                         "https://example.com/a?id=2")

    def test_normalize_url_drops_x_share_params(self):
        self.assertEqual(wt.normalize_url("https://twitter.com/a/status/123456789?s=20&t=abc"),
                         wt.normalize_url("https://x.com/a/status/123456789"))

    def test_uncovered_ranges(self):
        covered = [(D(2026, 11, 2), D(2026, 11, 8)), (D(2026, 11, 9), D(2026, 11, 15))]
        self.assertEqual(wt.uncovered_ranges(D(2026, 11, 1), D(2026, 11, 30), covered),
                         [(D(2026, 11, 1), D(2026, 11, 1)), (D(2026, 11, 16), D(2026, 11, 30))])

    def test_parse_day_formats(self):
        self.assertEqual(wt.parse_day("2026-11-16T08:00:00Z"), D(2026, 11, 16))
        self.assertEqual(wt.parse_day("16/11/2026"), D(2026, 11, 16))
        self.assertIsNone(wt.parse_day("hier"))

    def test_extract_page_date(self):
        html = '<meta content="2026-11-12T10:00:00+00:00" property="article:published_time">'
        self.assertEqual(wt.extract_page_date(html), D(2026, 11, 12))
        self.assertEqual(wt.extract_page_date('{"datePublished": "2026-11-13"}'), D(2026, 11, 13))

    def test_parse_day_converts_offsets_to_paris(self):
        self.assertEqual(wt.parse_day("2026-11-15T23:30:00-08:00"), D(2026, 11, 16))

    def test_extract_page_date_prefers_publication_meta(self):
        html = ('<meta name="date" content="2026-11-30"> '
                '<meta property="article:published_time" content="2026-11-12T10:00:00+00:00">')
        self.assertEqual(wt.extract_page_date(html), D(2026, 11, 12))
        self.assertEqual(wt.extract_page_date('<meta name="date" content="2026-11-30"> '
                                              '<meta name="DC.date.issued" content="2026-11-12">'), D(2026, 11, 12))

    def test_source_follows_the_kept_link(self):
        item = {"title": "T", "summary": "S", "category": "modeles", "kind": "fait", "date": "2026-11-10",
                "source": "Reuters", "url": "https://reuters.example/dead",
                "other_urls": ["https://www.tc.example/a"], "importance": 4}
        checks = {"https://reuters.example/dead": {"verdict": "dead", "reason": "HTTP 404", "page_date": None},
                  "https://www.tc.example/a": {"verdict": "ok", "page_date": "2026-11-10"}}
        with mock.patch.object(wt, "check_urls", lambda urls, *, budget: {u: checks[u] for u in urls}):
            kept, _, _ = wt.validate_items({"codex": {"items": [item]}}, D(2026, 11, 9), D(2026, 11, 15))
        self.assertEqual((kept[0]["url"], kept[0]["source"]), ("https://www.tc.example/a", "tc.example"))

    def test_impact_topic_needs_valid_impact_evidence(self):
        ev = {"claim": "c", "url": "https://p.example/1", "source": "P", "date": "2026-03-01", "role": "perception"}
        topic = {"topic": "T", "evidence": [ev, {**ev, "url": "https://i.example/dead", "role": "impact"}]}
        checks = {"https://p.example/1": {"verdict": "ok", "page_date": "2026-03-01"},
                  "https://i.example/dead": {"verdict": "dead", "page_date": None}}
        with mock.patch.object(wt, "check_urls", lambda urls, *, budget: {u: checks[u] for u in urls}):
            kept, rejected, _ = wt.validate_impact({"codex": {"topics": [topic, None]}},
                                                   D(2026, 1, 1), D(2026, 12, 19))
        self.assertEqual((len(kept), len(rejected)), (0, 1))
        undated = {**ev, "role": "impact", "date": ""}
        with mock.patch.object(wt, "check_urls", lambda urls, *, budget: {u: checks[u] for u in urls}):
            kept, _, _ = wt.validate_impact({"codex": {"topics": [{"topic": "T", "evidence": [undated]}]}},
                                            D(2026, 1, 1), D(2026, 12, 19))
        self.assertEqual(kept, [])

    def test_validate_items_merges_and_rejects(self):
        start, end = D(2026, 11, 9), D(2026, 11, 15)
        item = {"title": "T", "summary": "S", "category": "modeles", "kind": "fait", "date": "2026-11-10",
                "source": "X", "url": "https://ok.example/a", "other_urls": [], "importance": 4}
        results = {
            "codex": {"items": [item, {**item, "url": "https://dead.example/b"}]},
            "claude": {"items": [{**item, "url": "https://www.ok.example/a/"},
                                 {**item, "url": "https://ok.example/old", "date": "2026-10-01"},
                                 {**item, "url": "https://ok.example/a", "date": "hier"}]},
        }
        checks = {
            "https://ok.example/a": {"verdict": "ok", "page_date": "2026-11-10"},
            "https://www.ok.example/a/": {"verdict": "ok", "page_date": "2026-11-10"},
            "https://dead.example/b": {"verdict": "dead", "reason": "HTTP 404", "page_date": None},
            "https://ok.example/old": {"verdict": "ok", "page_date": "2026-10-01"},
        }
        with mock.patch.object(wt, "check_urls", lambda urls, *, budget: {u: checks[u] for u in urls}):
            kept, rejected, stats = wt.validate_items(results, start, end)
        self.assertEqual(len(kept), 1)
        self.assertEqual(sorted(kept[0]["found_by"]), ["claude", "codex"])
        self.assertEqual(stats["both"], 1)
        self.assertEqual(len(rejected), 3)

    def test_x_post_date_comes_from_the_post_id(self):
        self.assertEqual(wt.x_post_date("https://x.com/elonmusk/status/1585341984679469056"), D(2022, 10, 26))
        self.assertEqual(wt.x_post_date("https://twitter.com/a/status/1585341984679469056?s=20"), D(2022, 10, 26))
        self.assertEqual(wt.x_post_date("https://x.com/i/trending/2122753845734547691"), D(2026, 11, 17))
        self.assertIsNone(wt.x_post_date("https://x.com/OpenAI"))
        self.assertIsNone(wt.x_post_date("https://news.example/a/status/1585341984679469056"))

    def test_x_links_other_than_posts_are_refused_without_fetching(self):
        with mock.patch.object(wt.sources, "read_page", side_effect=AssertionError("pas de requête")):
            for url in ("https://x.com/OpenAI", "https://x.com/search?q=gpt", "https://x.com/explore/tabs/trending",
                        "https://x.com/i/trending",
                        "https://t.co/abc123"):
                with self.subTest(url=url):
                    self.assertEqual(wt.check_url(url)["verdict"], "dead")

    def test_x_post_keeps_the_date_of_its_id(self):
        body = '<meta property="article:published_time" content="2026-11-20">'
        with mock.patch.object(wt.sources, "read_page", return_value=(200, body)):
            res = wt.check_url("https://x.com/elonmusk/status/1585341984679469056")
        self.assertEqual((res["verdict"], res["page_date"]), ("ok", "2022-10-26"))

    def test_x_buzz_is_merged_and_counted(self):
        start, end = D(2026, 11, 9), D(2026, 11, 15)
        item = {"title": "T", "summary": "S", "category": "modeles", "kind": "fait", "date": "2026-11-10",
                "source": "Ex", "url": "https://ok.example/a", "other_urls": ["https://x.com/lab/status/1"],
                "importance": 4, "x_buzz": "moyen", "x_buzz_notes": "Court."}
        results = {"codex": {"items": [item]},
                   "claude": {"items": [{**item, "x_buzz": "fort", "x_buzz_notes": "Plus long, avec détail."},
                                        {**item, "url": "https://ok.example/b", "x_buzz": "énorme"}]}}
        checks = {"https://ok.example/a": {"verdict": "ok", "page_date": "2026-11-10"},
                  "https://ok.example/b": {"verdict": "ok", "page_date": "2026-11-10"},
                  "https://x.com/lab/status/1": {"verdict": "ok", "page_date": "2026-11-10"}}
        with mock.patch.object(wt, "check_urls", lambda urls, *, budget: {u: checks[u] for u in urls}):
            kept, _, stats = wt.validate_items(results, start, end)
        by_url = {e["url"]: e for e in kept}
        self.assertEqual((by_url["https://ok.example/a"]["x_buzz"], by_url["https://ok.example/a"]["x_buzz_notes"]),
                         ("fort", "Plus long, avec détail."))
        self.assertEqual(by_url["https://ok.example/b"]["x_buzz"], "inconnu")
        self.assertEqual((stats["x_buzz"], stats["x_posts"]), (1, 2))

    def test_x_trending_page_never_becomes_the_main_source(self):
        start, end = D(2026, 11, 16), D(2026, 11, 22)
        trend = "https://x.com/i/trending/2122753845734547691"
        item = {"title": "T", "summary": "S", "category": "modeles", "kind": "fait", "date": "2026-11-17",
                "source": "OpenAI", "url": trend, "other_urls": ["https://ok.example/a"], "importance": 4}
        checks = {trend: {"verdict": "ok", "page_date": "2026-11-17",
                          "x_trend": {"title": "OpenAI Launches GPT-6.2", "description": "New models."}},
                  "https://ok.example/a": {"verdict": "ok", "page_date": "2026-11-17"},
                  "https://dead.example/b": {"verdict": "dead", "reason": "HTTP 404", "page_date": None}}
        results = {"codex": {"items": [item, {**item, "url": "https://dead.example/b", "other_urls": [trend]}]}}
        with mock.patch.object(wt, "check_urls", lambda urls, *, budget: {u: checks[u] for u in urls}):
            kept, rejected, _ = wt.validate_items(results, start, end)
        self.assertEqual([(e["url"], e["other_urls"], e["source"]) for e in kept],
                         [("https://ok.example/a", [trend], "ok.example")])
        self.assertEqual([r["reason"] for r in rejected], ["seule source : une page tendance X"])
        self.assertEqual(kept[0]["x_trends"], [{"url": trend, "title": "OpenAI Launches GPT-6.2",
                                                "description": "New models."}])

    def test_x_trends_without_ai_are_filtered(self):
        start, end = D(2026, 11, 16), D(2026, 11, 22)
        ai = "https://x.com/i/trending/2122753845734547691"
        off = "https://x.com/i/trending/2122753845734547692"
        blocked = "https://x.com/i/trending/2122753845734547693"
        item = {"title": "T", "summary": "S", "category": "modeles", "kind": "fait", "date": "2026-11-17",
                "source": "Ex", "url": "https://ok.example/a", "other_urls": [ai, off, blocked], "importance": 4}
        checks = {"https://ok.example/a": {"verdict": "ok", "page_date": "2026-11-17"},
                  ai: {"verdict": "ok", "page_date": "2026-11-17",
                       "x_trend": {"title": "Nvidia beats estimates", "description": "Data center sales."}},
                  off: {"verdict": "ok", "page_date": "2026-11-17",
                        "x_trend": {"title": "Real Madrid wins", "description": "Mbappé scores twice."}},
                  blocked: {"verdict": "unverifiable", "page_date": "2026-11-17", "reason": "HTTP 429"}}
        results = {"codex": {"items": [item, {**item, "url": off, "other_urls": []}]}}
        with mock.patch.object(wt, "check_urls", lambda urls, *, budget: {u: checks[u] for u in urls}):
            kept, rejected, stats = wt.validate_items(results, start, end)
        self.assertEqual(kept[0]["other_urls"], [ai])
        self.assertEqual([t["title"] for t in kept[0]["x_trends"]], ["Nvidia beats estimates"])
        self.assertEqual([r["reason"] for r in rejected], ["page tendance X sans rapport avec l'IA"])
        self.assertEqual((stats["x_trends"], stats["x_trends_off_topic"], stats["x_trends_unavailable"]), (1, 1, 1))

    def test_is_ai_related(self):
        for text in ("OpenAI Launches GPT-6.2 Astra", "Anthropic IPO", "Les GPU de Nvidia", "Une IA générative",
                     "AI agents take over", "Claude et Gemini se répondent", "Qwen4-Max released",
                     "Nvidia earnings", "Grok 4 launches", "Codex CLI gets a new release", "Claude Opus 5.5",
                     "la puce AI5 de Tesla", "les bots Grok de SpaceXAI"):
            with self.subTest(text=text):
                self.assertTrue(wt.is_ai_related(text))
        for text in ("J'ai vu le match", "Real Madrid wins", "Election results", "Taylor Swift tour", "ai",
                     "Runway closed at Heathrow", "Hommage à Claude François", "Mistral : rafales à 120 km/h",
                     "Horoscope Gemini", "Free agents signing day",
                     "Airport agents inspect runway damage", "Runway 27 closed at Heathrow"):
            with self.subTest(text=text):
                self.assertFalse(wt.is_ai_related(text))

    def test_x_trend_page_text_is_read(self):
        body = ('<title>OpenAI Launches GPT-6.2 / X</title>'
                '<meta property="og:title" content="OpenAI Launches GPT-6.2 &amp; Sol"/>'
                '<meta name="description" content="Short."/>'
                '<meta property="og:description" content="Critics like developer Theo call it verbose; OpenAI&#x27;s team replies."/>')

        with mock.patch.object(wt.sources, "read_page", return_value=(200, body)):
            res = wt.check_url("https://x.com/i/trending/2122753845734547691")
        self.assertEqual(res["x_trend"], {"title": "OpenAI Launches GPT-6.2 & Sol",
                                          "description": "Critics like developer Theo call it verbose; OpenAI's team replies."})
        self.assertEqual(res["page_date"], "2026-11-17")

    def test_validate_trends(self):
        start, end = D(2026, 11, 16), D(2026, 11, 22)
        ai, off, old = (trend_url(D(2026, 11, 17)), trend_url(D(2026, 11, 18), 1), trend_url(D(2026, 10, 1)))
        dead = trend_url(D(2026, 11, 19), 2)
        results = {"codex": {"trends": [{"url": ai, "subject": "GPT"}, {"url": off, "subject": "Foot"},
                                        {"url": "https://x.com/OpenAI/status/2122750126297161811", "subject": "p"},
                                        {"url": old, "subject": "vieux"}, None]},
                   "claude": {"trends": [{"url": ai + "?s=20", "subject": "GPT bis"}, {"url": dead, "subject": "?"}]}}
        text = {"title": "OpenAI lance GPT-6.2", "description": "Retours mitigés."}
        checks = {ai: {"verdict": "ok", "x_trend": text}, off: {"verdict": "ok", "x_trend": {"title": "Le PSG gagne"}},
                  old: {"verdict": "ok", "x_trend": text}, dead: {"verdict": "dead", "reason": "HTTP 404"}}
        with mock.patch.object(wt, "check_urls", lambda urls, *, budget: {u: checks[u] for u in urls}):
            kept, rejected, stats = wt.validate_trends(results, start, end)
        self.assertEqual([(t["id"], t["url"], t["date"], t["title"], t["found_by"]) for t in kept],
                         [("T1", ai, "2026-11-17", "OpenAI lance GPT-6.2", ["codex", "claude"])])
        self.assertEqual(sorted(r["reason"] for r in rejected),
                         ["page tendance X indisponible", "page tendance X sans rapport avec l'IA",
                          "pas une page tendance X", "tendance hors période ou non datée"])
        self.assertEqual(stats["per_provider"], {"codex": 5, "claude": 2})

    def test_validate_trends_survives_malformed_urls_and_keeps_to_the_period(self):
        start, end = D(2026, 11, 16), D(2026, 11, 22)
        monday = trend_url(D(2026, 11, 23))
        results = {"codex": {"trends": [{"url": "https://[x.com/i/trending/1", "subject": "?"},
                                        {"url": monday, "subject": "IA"}]}}
        checks = {monday: {"verdict": "ok", "x_trend": {"title": "OpenAI", "description": ""}}}
        with mock.patch.object(wt, "check_urls", lambda urls, *, budget: {u: checks[u] for u in urls}):
            kept, rejected, _ = wt.validate_trends(results, start, end)
        self.assertEqual(kept, [])
        self.assertEqual(sorted(r["reason"] for r in rejected),
                         ["pas une page tendance X", "tendance hors période ou non datée"])

    @mock.patch.object(wt.routing, "which", lambda name: name)
    @mock.patch.object(wt, "provider_levels", lambda budget: {})
    def test_trends_scan_is_tried_once(self):
        calls = []

        def failing(prompt, workdir, label, schema, search, *, timeout=None):
            calls.append(schema.name)
            raise wt.PipelineError("délai")
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.dict(wt.RUNNERS, {"codex": failing}):
            with self.assertRaises(wt.PipelineError):
                wt.research.research_all("p", wt.SCHEMAS / "trends.schema.json", Path(tmp), "t", ["codex"],
                                         clients=wt.clients(), log=wt.log, budget=wt.Budget())
        self.assertEqual(calls, ["trends.schema.json"])
        self.assertEqual(wt.research.step_timeout(wt.SCHEMAS / "trends.schema.json", True), 15 * 60)

    def test_buzz_without_its_x_links_is_dropped(self):
        start, end = D(2026, 11, 9), D(2026, 11, 15)
        item = {"title": "T", "summary": "S", "category": "modeles", "kind": "fait", "date": "2026-11-10",
                "source": "Ex", "url": "https://ok.example/a", "other_urls": ["https://x.com/a/status/1"],
                "importance": 4, "x_buzz": "fort", "x_buzz_notes": "Untel critique le modèle."}
        tco = {**item, "url": "https://ok.example/b", "other_urls": ["https://t.co/abc"]}
        checks = {"https://ok.example/a": {"verdict": "ok", "page_date": "2026-11-10"},
                  "https://ok.example/b": {"verdict": "ok", "page_date": "2026-11-10"},
                  "https://t.co/abc": {"verdict": "dead", "reason": "lien raccourci", "page_date": None},
                  "https://x.com/a/status/1": {"verdict": "dead", "reason": "HTTP 404", "page_date": None}}
        with mock.patch.object(wt, "check_urls", lambda urls, *, budget: {u: checks[u] for u in urls}):
            kept, _, _ = wt.validate_items({"codex": {"items": [item, tco]}}, start, end)
        self.assertEqual([(e["x_buzz"], e["x_buzz_notes"]) for e in kept], [("inconnu", "")] * 2)

    def test_trend_page_is_never_impact_evidence(self):
        trend = trend_url(D(2026, 3, 2))
        ev = {"claim": "c", "url": trend, "source": "X", "date": "2026-03-02", "role": "impact"}
        checks = {trend: {"verdict": "ok", "page_date": "2026-03-02"}}
        with mock.patch.object(wt, "check_urls", lambda urls, *, budget: {u: checks[u] for u in urls}):
            kept, _, _ = wt.validate_impact({"codex": {"topics": [{"topic": "T", "evidence": [ev]}]}},
                                            D(2026, 1, 1), D(2026, 12, 19))
            self.assertEqual(kept, [])
            kept, _, _ = wt.validate_impact(
                {"codex": {"topics": [{"topic": "T", "evidence": [{**ev, "role": "perception"},
                                                                  {**ev, "url": trend, "role": "impact"}]}]}},
                D(2026, 1, 1), D(2026, 12, 19))
            self.assertEqual(kept, [])

    def test_yearly_perception_trend_must_be_about_ai(self):
        trend = trend_url(D(2026, 3, 2))
        perception = {"claim": "c", "url": trend, "source": "X", "date": "2026-03-02", "role": "perception"}
        impact = {"claim": "c", "url": "https://i.example/1", "source": "I", "date": "2026-11-01", "role": "impact"}
        topics = {"codex": {"topics": [{"topic": "T", "evidence": [perception, impact]}]}}
        for x_trend, archived, expected in (({"title": "Le PSG gagne"}, {}, 1),
                                            ({"title": "OpenAI lance Sora"}, {}, 2),
                                            ({}, {wt.normalize_url(trend): "2026-03-02"}, 2),
                                            ({}, {wt.normalize_url(trend): "2025-03-02"}, 1)):
            checks = {trend: {"verdict": "ok" if x_trend else "unverifiable", "page_date": "2026-03-02",
                              "x_trend": x_trend},
                      "https://i.example/1": {"verdict": "ok", "page_date": "2026-11-01"}}
            with self.subTest(x_trend=x_trend), \
                    mock.patch.object(wt, "check_urls", lambda urls, *, budget: {u: checks[u] for u in urls}):
                kept, _, _ = wt.validate_impact(topics, D(2026, 1, 1), D(2026, 12, 19), archived or None)
                self.assertEqual(len(kept[0]["evidence"]), expected)

    def test_render_refuses_missing_variable(self):
        with self.assertRaises(wt.PipelineError):
            wt.render("synthesis-weekly.md")

    def test_synthesis_prompts_include_style(self):
        style = (wt.PROMPTS / "style.md").read_text(encoding="utf-8").strip()
        for name in ("synthesis-weekly.md", "synthesis-monthly.md", "synthesis-yearly.md"):
            with self.subTest(name=name):
                self.assertIn("{{style}}", (wt.PROMPTS / name).read_text(encoding="utf-8"))
        text = wt.render("synthesis-weekly.md", period="p", published="d", items_json="[]", trends_json="[]")
        self.assertIn(style, text)
        self.assertNotIn("{{style}}", text)

    def test_normalize_typography_keeps_urls(self):
        md = ("- **Titre** \u2014 l\u2019annonce, 2026\u20132027 \u2014 suite.\u00a0\u2014 fin "
              "([A](https://a.example/l\u2019x\u2014y))")
        self.assertEqual(wt.normalize_typography(md),
                         "- **Titre** : l'annonce, 2026-2027 - suite. - fin ([A](https://a.example/l\u2019x\u2014y))")

    def test_three_trend_reasons_in_every_validation(self):
        day = D(2026, 11, 17)
        empty, off, unavailable = [trend_url(day, n) for n in range(3)]
        checks = {empty: {"verdict": "ok", "x_trend": {"description": " "}},
                  off: {"verdict": "ok", "x_trend": {"title": "Football"}},
                  unavailable: {"verdict": "dead", "reason": "HTTP 404"}}
        checks = {u: {**v, "page_date": day.isoformat()} for u, v in checks.items()}
        entries = [{"url": u, "date": day.isoformat(), "role": "perception"} for u in checks]
        with mock.patch.object(wt, "check_urls", return_value=checks):
            for validator, data in ((wt.validate_trends, {"trends": entries}), (wt.validate_items, {"items": entries}),
                                    (wt.validate_impact, {"topics": [{"evidence": entries}]})):
                with self.subTest(validator=validator):
                    kept, rejected, stats = validator({"codex": data}, day, day)
                    self.assertFalse(kept)
                    for key in ("no_metadata", "off_topic", "unavailable"):
                        self.assertEqual(stats["x_trends_" + key], 1)
                    if validator == wt.validate_impact:
                        self.assertEqual(stats["x_trend_failures"][empty], "no_metadata")
                    else:
                        self.assertEqual(len({r["reason"] for r in rejected}), 3)

    def test_link_date_states_and_real_rejection_reasons(self):
        day = D(2026, 11, 17)
        checks = {f"https://news.example/{i}": {"verdict": verdict, "page_date": date}
                  for i, (verdict, date) in enumerate([("ok", "2026-11-17"), ("ok", None),
                                                      ("unverifiable", None), ("ok", "2026-11-16")])}
        entries = [{"url": u, "date": day.isoformat(), "role": "impact"} for u in checks]
        with mock.patch.object(wt, "check_urls", return_value=checks):
            items = entries + [{**entries[0], "date": "hier"}]
            kept, _, stats = wt.validate_items({"codex": {"items": items}}, day, day)
            topics, _, impact = wt.validate_impact({"codex": {"topics": [{"evidence": entries}]}}, day, day)
        states = ["in_period", "undated", "unread", "margin"]
        self.assertEqual([e["date_check"] for e in kept], states)
        self.assertEqual([e["date_check"] for e in topics[0]["evidence"]], states)
        for data in (stats, impact):
            self.assertEqual(data["date_checks"], dict.fromkeys(states, 1))
        run = wt.RunContext(wt.edition("weekly", D(2026, 11, 23)), roles=wt.routing.Roles("codex", "codex"))
        method = wt.method_section(run, {"Recherche": stats}, [])
        for text in ("HTTP 200 datée(s) dans la période", "réponse(s) sans date", "non lue(s)", "date annoncée illisible"):
            self.assertIn(text, method)


if __name__ == "__main__":
    unittest.main()
