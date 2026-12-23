"""Rejeu des éditions publiées, sans réseau ni dépendance envers le checkout Git."""
import datetime as dt
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import watchtower as wt  # noqa: E402
from test_pipeline import fake_item  # noqa: E402

D = dt.date.fromisoformat


def weekly(day, name="validated"):
    return json.loads((ROOT / "raw" / "weekly" / day / f"research.{name}.json").read_text())


def validate(results, start="2026-12-07", end="2026-12-13"):
    def read(urls):
        return {u: {"verdict": "ok", "page_date": None} for u in urls}

    return wt.links.validate_items(results, D(start), D(end), read=read)[0]


def history(date, kind="weekly"):
    with mock.patch.object(wt.Repository, "archive_paths", side_effect=ROOT.glob), \
            mock.patch.object(wt.Repository, "archive_text", side_effect=Path.read_text), \
            mock.patch.object(wt.fact_memory, "context", return_value=[]):
        return wt.rebuild(wt.RunContext(wt.edition(kind, D(date)), wt.compose()))


def record_for(registry, date, item_id):
    return next(e for events in registry.history.values() for e in events
                if e["published"] == date and any(i["id"] == item_id for i in e["items"]))


class ArchiveTests(unittest.TestCase):
    def test_december_duplicates_and_replay(self):
        registry = history("2026-12-28")
        self.assertEqual(registry.history, history("2026-12-28").history)
        for first, second in (("S14", "S28"), ("S13", "S16")):
            event = record_for(registry, "2026-12-21", first)
            self.assertEqual(event, record_for(registry, "2026-12-21", second))
            self.assertEqual(len(event["items"]), 2)
            self.assertEqual({v["provider"] for i in event["items"] for v in i["observations"]},
                             {"codex", "claude"})
        self.assertEqual(record_for(registry, "2026-12-21", "S14")["primary_source_count"], 1)
        self.assertEqual(record_for(registry, "2026-12-21", "S13")["primary_source_count"], 2)
        self.assertEqual(event["independence"], "unknown")

    def test_offer_dates_and_provenance_are_order_independent(self):
        results = {p: {"items": [i for i in weekly("2026-12-14", p)["items"] if "pcguide.com" in i["url"]]}
                   for p in wt.PROVIDERS}
        kept = validate(results)
        self.assertEqual(kept, validate(dict(reversed(results.items()))))
        self.assertEqual(len(kept), 1)
        event = record_for(history("2026-12-21"), "2026-12-14", "S5")
        for item in (kept[0], event):
            self.assertEqual(item["conflicts"], {"date": ["2026-12-07", "2026-12-08"]})
        for item in (kept[0], event["items"][0]):
            self.assertEqual({v["provider"]: v["date"] for v in item["observations"]},
                             {"claude": "2026-12-07", "codex": "2026-12-08"})
            self.assertEqual(len({v["url"] for v in item["observations"]}), 1)

    def test_ergo_unattached_trend_is_an_echo(self):
        registry = history("2026-12-14")
        event = record_for(registry, "2026-12-07", "S5")
        self.assertEqual(event, record_for(registry, "2026-12-07", "S18"))
        report = registry.record("weekly", "2026-12-14", [], weekly("2026-12-14")["trends_uncovered"])
        self.assertIn({"event_id": event["event_id"], "date": "2026-12-07",
                       "url": "https://x.com/i/trending/2130031385926631754"}, report["echoes"])
        self.assertEqual(report["events"], [])

    def test_echo_removed_from_weekly_prompt_and_allowed_urls(self):
        day = "2026-12-14"
        data = weekly(day)
        wt.memory.restore(data["kept"], {p: weekly(day, p)["items"] for p in wt.PROVIDERS})
        step = data["kept"], {**data["stats"], "date_checks": {}}, [], data["trends_uncovered"]
        with tempfile.TemporaryDirectory() as work, mock.patch.object(wt.pipeline, "rebuild", return_value=history(day)), \
                mock.patch.object(wt.research.Research, "step", return_value=step), \
                mock.patch.object(wt.Repository, "git", return_value=""), \
                mock.patch.object(wt.pipeline, "synthesize", return_value=("texte", "claude", {})) as synth:
            ed = wt.edition("weekly", D(day), Path(work))
            wt.pipeline.build_weekly(wt.RunContext(ed, wt.compose()), ["claude"], [])
            _, events, topics = synth.call_args.args
            allowed = {r["url"] for r in wt.claims.candidates(ed, events, topics)}
            echo = "https://x.com/i/trending/2130031385926631754"
            self.assertNotIn(echo, allowed)
            self.assertIn(echo, (ed.raw_dir / "events.json").read_text())

    def test_glm_and_follow_up(self):
        registry = history("2026-12-28")
        launch = record_for(registry, "2026-11-30", "S14")
        self.assertEqual(launch, record_for(registry, "2026-11-30", "S50"))
        update = record_for(registry, "2026-12-07", "S22")
        self.assertEqual(update["event_id"], launch["event_id"])
        self.assertEqual(update["status"], "update")
        self.assertIn("Plotly", update["items"][0]["summary"])
        integration = record_for(registry, "2026-12-21", "S47")
        self.assertNotEqual(update["event_id"], integration["event_id"])
        repeat = registry.record("weekly", "2026-12-28", update["items"], [])
        self.assertEqual(repeat["events"][0]["status"], "repeat")

    def test_no_future_for_yearly_or_replayed_weekly(self):
        registry = history("2026-12-20", "yearly")
        self.assertEqual(registry.history, history("2026-12-21").history)
        self.assertFalse(any(e["published"] > "2026-12-19" for h in registry.history.values() for e in h))
        self.assertFalse(any(r["date"] > "2026-11-30"
                             for r in registry.timeline(D("2026-11-01"), D("2026-11-30"))))
        with mock.patch.object(wt.Repository, "archive_paths", side_effect=ROOT.glob), \
                mock.patch.object(wt.Repository, "archive_text", side_effect=Path.read_text):
            self.assertFalse(wt.pipeline.editions_overlapping(wt.publisher().repo, "weekly", D("2026-12-14"), D("2026-12-19")))
            self.assertFalse(wt.pipeline.archived_trends(wt.publisher().repo, D("2026-12-14"), D("2026-12-19")))


class RegistryTests(unittest.TestCase):
    def test_shared_domain_product_trend_or_changelog_is_insufficient(self):
        items = [{**fake_item(n, D("2026-12-10")), "title": f"Amazon Ergo {title}",
                  "other_urls": ["https://x.com/i/trending/123456789", "https://news.example/changelog"]}
                 for n, title in enumerate(("sur Bedrock", "change de prix", "licence", "avis"))]
        for item in items[2:]:
            item["url"] = "https://news.example/changelog"
        kept = validate({"codex": {"items": items}})
        registry = wt.memory.Registry()
        report = registry.record("weekly", "2026-12-14", kept, [])
        self.assertEqual(len(report["events"]), 4)
        self.assertEqual(report, wt.memory.Registry().record("weekly", "2026-12-14", kept[::-1], []))

    def test_existing_event_precedes_new_alphabetical_source(self):
        for by_url in (True, False):
            with self.subTest(by_url=by_url):
                registry = wt.memory.Registry()
                intro = {**fake_item(1, D("2026-12-10")), "title": "Projet Atlas annoncé",
                         "url": "https://z.example/atlas"}
                items = validate({"a": {"items": [intro]}})
                first, = registry.record("weekly", "2026-12-14", items, [])["events"]
                registry.record("weekly", "2026-12-21", items, [])
                update = {**intro, "date": "2026-12-22", "development": "Ouvert à tous",
                          "other_urls": ["https://info.example/ouverture"]}
                if not by_url:
                    update.update(url="https://z.example/suite", prior_event_id=first["event_id"])
                other = {**update, "url": "https://a.example/atlas", "prior_event_id": ""}
                items = validate({"b": {"items": [other, update]}}, "2026-12-21", "2026-12-27")
                event, = registry.record("weekly", "2026-12-28", items, [])["events"]
                self.assertEqual((event["event_id"], event["status"], event["previous"]),
                                 (first["event_id"], "update", "2026-12-14"))

    def test_open_weights_versions_and_capitalization(self):
        launch = wt.memory.launch
        key = launch("Z.AI publie les poids de Llama 4")
        self.assertIsNotNone(key)
        self.assertEqual(key, launch("Z.ai dévoile Llama 4, en open weights"))
        self.assertNotEqual(key, launch("Z.ai dévoile Llama 5, en open weights"))

    def test_overdue_and_undated_leads_expire_without_losing_history(self):
        registry = wt.memory.Registry()
        items = [{**fake_item(n, D("2026-12-10")), "follow_up": "Vérifier",
                  "due_date": due} for n, due in enumerate(("", "2026-12-31", "2027-02-01"))]
        registry.record("weekly", "2026-12-14", validate({"a": {"items": items}}), [])
        lead, = registry.leads(D("2027-02-01"), D("2027-02-07"))
        self.assertTrue(lead["due"])
        self.assertEqual(len(registry.history), 3)

    def test_due_follow_up_and_durable_replay(self):
        item = {**fake_item(1, D("2026-12-10")), "title": "Arrivée de Projet Atlas",
                "follow_up": "Vérifier la disponibilité", "due_date": "2027-02-02", "kind": "annonce"}
        registry = wt.memory.Registry()
        report = registry.record("weekly", "2026-12-14", validate({"a": {"items": [item]}}), [])
        fresh = wt.memory.Registry()
        fresh.remember(json.loads(json.dumps(report))["events"])
        self.assertFalse(fresh.leads(D("2026-12-01"), D("2026-12-08")))
        lead, = fresh.leads(D("2027-02-01"), D("2027-02-07"))
        self.assertTrue(lead["due"])
        update = {**fake_item(2, D("2027-02-02")), "title": "Projet Atlas disponible",
                  "development": "Ouvert à tous", "prior_event_id": lead["event_id"]}
        items = validate({"b": {"items": [update]}}, "2027-02-01", "2027-02-07")
        event, = fresh.record("weekly", "2027-02-08", items, [])["events"]
        self.assertEqual((event["event_id"], event["status"]), (lead["event_id"], "update"))
        self.assertFalse(fresh.leads(D("2027-03-15"), D("2027-03-21")))
