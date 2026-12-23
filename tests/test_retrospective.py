"""Bilans sur origine temporaire et sélection après contrôle, sans fournisseur externe."""
import datetime as dt
import json
import unittest
from unittest import mock

import test_publish
from test_pipeline import REAL_ROOT, fake_runner, wt

D = dt.date.fromisoformat
reports = wt.retrospective


class CompositionTests(unittest.TestCase):
    def setUp(self):
        self.pool, self.draft, self.audit = {}, [], []

    def add(self, group, day, section, kind="fait", verdict="appuyé", role="primaire"):
        n = len(self.draft) + 1
        ref = f"P{n}"
        self.pool[ref] = dict(group=group, date=day, host="news.example", url=f"https://news.example/{n}")
        self.draft.append(dict(id=f"A{n}", group=group, refs=[ref], section=section,
                               text=f"Phrase vérifiée {n}.", kind=kind))
        self.audit.append(dict(id=f"A{n}", verdict=verdict, roles={ref: role}))

    def test_month_after_rejections_dates_and_promises(self):
        self.add("E2", "2026-11-10", "Fil 1")
        self.add("E3", "2026-11-15", "Fil 2")
        self.add("E1", "2026-11-01", "Fil 1", "annonce")
        self.add("E4", "2026-11-18", "Fil 2", verdict="contredit")
        self.add("E5", "2026-11-20", reports.WATCH, "annonce", role="reprise")
        self.add("E6", "2026-11-21", reports.WATCH, "annonce")
        self.add("E7", "2026-11-20", "Fil 3")
        self.add("E8", "2026-11-20", "Fil 3")
        body, summary = wt.claims.render_verified("monthly", self.draft, self.audit, self.pool)
        self.assertIn("6/8", summary)
        self.assertEqual([r.get("position") for r in self.audit], [2, 3, 1, None, None, 6, 4, 5])
        self.assertIn("01/11/2026)\n  - **Fait**", body)
        self.assertEqual(body.count("  - **"), 1)
        self.assertIn("## Engagements à suivre", body)
        self.assertNotIn("Fil ", body)

    def test_year_only_pairs_earlier_expectation_with_same_surviving_topic(self):
        self.add("I1", "2026-08-01", reports.IMPACT, "impact")
        self.add("I2", "2026-01-01", reports.PERCEPTION, "perception")
        self.add("I1", "2026-02-01", reports.PERCEPTION, "perception")
        self.add("I2", "2026-07-01", reports.IMPACT, "impact", "corroboration_absente")
        self.add("I3", "2026-09-10", reports.PERCEPTION, "perception")
        self.add("I3", "2026-09-09", reports.IMPACT, "impact")
        for group in ("E1", "E2", "E3"):
            self.add(group, "2026-11-01", reports.YEAR)
        body, summary = wt.claims.render_verified("yearly", self.draft, self.audit, self.pool)
        self.assertIn("6/9", summary)
        self.assertEqual([r.get("position") for r in self.audit], [2, None, 1, None, None, 3, 4, 5, 6])
        self.assertIn("01/02/2026)\n  - **Impact**", body)
        self.assertNotIn("## Perceptions initiales", body)
        self.assertIn("## Impact constaté", body)

    def test_legacy_section_only_allowed_for_replay(self):
        self.add("E1", "2026-11-01", "À surveiller le mois prochain", "annonce")
        self.pool["P1"].update(role="annonce", state="lisible")
        row, = self.draft
        del row["id"]
        wt.claims.parse_claim(row, "monthly", self.pool, wt.EMOJI, None)
        with self.assertRaisesRegex(ValueError, "ancienne rubrique"):
            wt.claims.parse_draft({"claims": [row]}, "monthly", self.pool, wt.EMOJI)

    def test_verifier_sees_whole_thread_or_fails_closed(self):
        for i in range(7):
            self.add(f"E{i}", "2026-11-01", reports.BRIEF)
        for group in ("E7", "E8"):
            self.add(group, "2026-11-02", "Fil 1")
        self.assertEqual([len(b) for b in wt.claims.batches(self.draft, self.pool)], [7, 2])
        for i in range(59):
            self.pool[f"extra{i}"] = dict(group="E8")
        with self.assertRaises(ValueError):
            list(wt.claims.batches(self.draft, self.pool))


class GitTests(test_publish.PublishCase):
    def setUp(self):
        super().setUp()
        self.enterContext(mock.patch.object(wt, "log"))
        self.enterContext(mock.patch.object(wt, "today_paris", return_value=D("2026-12-22")))
        self.month = wt.edition("monthly", D("2026-12-01"))
        self.year = wt.edition("yearly", D("2026-12-20"))

    def publish(self, ed):
        wt.produce(ed, ["claude"], push=True, force=False)

    def test_context_does_not_read_local_or_write_index_or_reuse_corrected_text(self):
        self.publish(self.ed)
        with mock.patch.object(wt.fact_memory.private_store, "database", side_effect=AssertionError):
            original = wt.fact_memory.context(self.git, self.month, self.month.published)
            self.assertEqual(len(original), 8)
            self.assertEqual(set(original[0]), {"event_id", "published", "edition", "kind", "text", "watch"})
            with self.ed.path.open("a") as out:
                out.write("\n## Correction du 30/11/2026\n\nUne erreur.\n")
            self.assertEqual(wt.fact_memory.context(self.git, self.month, self.month.published), original)
            self.git("add", self.rel)
            self.git("commit", "-qm", "rectification")
            self.git("push", "-q", "origin", "HEAD:main")
            self.assertEqual(wt.fact_memory.context(self.git, self.month, D("2026-11-29")), original)
            self.assertEqual(wt.fact_memory.context(self.git, self.month, self.month.published), [])

    def test_watch_guides_only_subsequent_gap_and_never_becomes_a_proof(self):
        runner = fake_runner("claude")
        promise = "Le projet Atlas annonce sa prochaine ouverture."
        seen = {}

        def run(prompt, workdir, label, schema, search, *, timeout=None):
            data = json.loads(runner(prompt, workdir, label, schema, search))
            if label == "research":
                data["items"][0].update(kind="annonce", follow_up="Ouverture", due_date="2026-11-29")
            if label == "synthesis" and "ai-monthly" not in prompt:
                data["claims"][0].update(section=wt.weekly.WATCH, kind="annonce", text=promise)
            if workdir.name.startswith("monthly"):
                seen[label] = prompt
            return json.dumps(data)

        with mock.patch.dict(wt.RUNNERS, {"claude": run}):
            self.publish(self.ed)
            path = wt.produce(self.month, ["claude"], push=False, force=True)
        self.assertNotIn(promise, seen["gap1"])
        self.assertIn(promise, seen["gap2"])
        self.assertIn(promise, seen["synthesis"])
        self.assertNotIn(promise, seen["verification-1"])
        assert path is not None
        self.assertNotIn(promise, path.read_text())

    def test_grouped_reports_round_trip_through_git(self):
        runner = fake_runner("claude")

        def run(prompt, workdir, label, schema, search, *, timeout=None):
            data = json.loads(runner(prompt, workdir, label, schema, search))
            if label == "impact":
                data["topics"][0]["evidence"].append(dict(url="https://news.example/2026-02-01/attente",
                                                          role="perception", date="2026-02-01"))
            if label == "synthesis":
                pages = json.loads(prompt.split("\nDonnées\n")[-1])
                if "ai-monthly" in prompt:
                    first = data["claims"][0]
                    first.update(section="Fil 1")
                    ref, other = next((r, p) for r, p in pages.items()
                                      if p["date"] != pages[first["refs"][0]]["date"])
                    data["claims"].insert(1, dict(first, text="Autre étape documentée.", refs=[ref],
                                                  group=other["group"]))
                else:
                    ref, page = next((r, p) for r, p in pages.items() if p["role"] == "perception")
                    data["claims"].append(dict(kind="perception", section=reports.PERCEPTION,
                                               text=page["excerpt"], group=page["group"], refs=[ref]))
            return json.dumps(data)

        self.enterContext(mock.patch.object(wt.fact_memory, "today_paris", return_value=D("2026-12-22")))
        self.enterContext(mock.patch.dict(wt.MODEL_NAMES, {"claude": "test"}))
        reference = REAL_ROOT / "tests/fixtures/reference"
        editions = (self.ed, self.month, self.year)
        expected_memory = []
        for ed in editions:
            if ed == self.month:
                self.enterContext(mock.patch.dict(wt.RUNNERS, {"claude": run}))
            revision = self.git("rev-parse", "--short", "HEAD")
            self.publish(ed)
            folder = reference / ed.kind
            with self.subTest(edition=ed.kind, file="edition.md"):
                expected = (folder / "edition.md").read_text(encoding="utf-8")
                self.assertEqual(ed.path.read_text(encoding="utf-8"), expected.replace("{revision}", revision))
            for name in ("claims.json", "events.json"):
                with self.subTest(edition=ed.kind, file=name):
                    actual = json.loads((ed.raw_dir / name).read_bytes())
                    if name == "claims.json":
                        self.assertEqual(actual["version"], 2)
                        actual["version"] = 1
                        del actual["publication_sha256"]
                        for decision in actual["decisions"]:
                            if decision["published_section"]:
                                self.assertEqual(wt.claims.digest(decision.pop("text")), decision["text_sha256"])
                                decision.pop("continued", None)
                    self.assertEqual(actual, json.loads((folder / name).read_bytes()))
            expected_memory.extend(json.loads((folder / "memory.json").read_bytes()))

        with mock.patch.object(wt.publication_audit, "legacy_lines", side_effect=AssertionError):
            rows = wt.fact_memory.timeline(wt.RUNS, self.git)
        commit = self.git("rev-parse", "origin/main")
        self.assertEqual(rows, [dict(row, commit=commit) for row in expected_memory])
        self.assertNotIn("unconfirmed", {r["category"] for r in rows})
        for section in (reports.CHANGES, reports.PAIRS):
            pair = [r for r in rows if r.get("section") == section]
            self.assertEqual([r["position"] for r in pair], [1, 2])
            self.assertTrue(all(p["version"] for r in pair for p in r["proofs"]))
        self.assertFalse(any(r["edition"] == "yearly" for r in
                             wt.fact_memory.context(self.git, self.year, self.year.published)))

        # Remplacer successivement chaque audit par sa référence v1, sans changer les autres blobs.
        for ed in editions:
            with self.subTest(legacy=ed.kind):
                path = ed.raw_dir / "claims.json"
                path.write_bytes((reference / ed.kind / "claims.json").read_bytes())
                self.git("commit", "-qam", "archive v1")
                self.git("push", "-q", "origin", "HEAD:main")
                commit = self.git("rev-parse", "origin/main")
                self.assertEqual(wt.fact_memory.timeline(wt.RUNS, self.git),
                                 [dict(row, commit=commit) for row in expected_memory])

    def test_previous_year_without_audit_provides_only_uncorrected_leads(self):
        self.publish(self.year)
        (self.year.raw_dir / "claims.json").unlink()

        def update():
            self.git("add", "-A")
            self.git("commit", "-qm", "archive")
            self.git("push", "-q", "origin", "HEAD:main")

        update()
        following = wt.edition("yearly", D("2027-12-20"))
        rows = wt.fact_memory.context(self.git, following, following.published)
        self.assertEqual(len(rows), 8)
        self.assertTrue(all(set(r) == {"lead", "edition", "published"} for r in rows))
        with self.year.path.open("a") as out:
            out.write("\n## Correction du 22/12/2027\n\nPoint à revoir.\n")
        update()
        self.assertEqual(wt.fact_memory.context(self.git, following, D("2027-12-22")), [])

    def test_open_promises_follow_into_next_month(self):
        def run(prompt, workdir, label, schema, search, *, timeout=None):
            data = json.loads(fake_runner("claude")(prompt, workdir, label, schema, search))
            if label == "research":
                data["items"][0].update(kind="annonce", follow_up="Ouverture", due_date="")
            if label == "synthesis":
                if "ai-monthly" in prompt:
                    data["claims"][1].update(section=reports.WATCH, kind="annonce")
                else:
                    data["claims"][0].update(section=wt.weekly.WATCH, kind="annonce")
            return json.dumps(data)

        with mock.patch.dict(wt.RUNNERS, {"claude": run}):
            self.publish(self.ed)
            self.publish(self.month)
        following = wt.edition("monthly", D("2027-01-01"))
        rows = wt.fact_memory.context(self.git, following, following.published)
        self.assertEqual({r["edition"] for r in rows if r["watch"]}, {"weekly", "monthly"})

    def test_monthly_commitment_returns_at_its_structured_deadline(self):
        def run(prompt, workdir, label, schema, search, *, timeout=None):
            data = json.loads(fake_runner("claude")(prompt, workdir, label, schema, search))
            if label == "gap1":
                for item in data["items"]:
                    item.update(follow_up="Ouverture", due_date="2027-03-15")
            if label == "synthesis":
                data["claims"][0].update(section=reports.WATCH, kind="annonce")
            return json.dumps(data)

        with mock.patch.dict(wt.RUNNERS, {"claude": run}):
            self.publish(self.month)
        following = wt.edition("monthly", D("2027-04-01"))
        row, = wt.fact_memory.context(self.git, following, following.published)
        self.assertEqual(row["watch"]["due_date"], "2027-03-15")

    def test_bad_year_does_not_prevent_weekly(self):
        with mock.patch.object(wt.pipeline, "previous_year", side_effect=wt.PipelineError("date invalide")):
            failures = []
            due = wt.compose().due_editions(D("2027-12-20"), failures=failures)
            self.assertEqual([ed.kind for ed in due], ["weekly"])
            self.assertEqual(failures, ["ai-yearly : date invalide"])

    def test_year_starts_after_last_published_end_even_after_missed_run(self):
        self.publish(self.year)
        self.year.path.write_text("brouillon local")
        for year in (2027, 2028):
            ed = wt.edition("yearly", dt.date(year, 12, 20))
            self.assertEqual((ed.start, ed.end), (D("2026-12-20"), dt.date(year, 12, 19)))
        self.assertEqual(wt.compose().due_editions(D("2027-12-20"))[-1].start, D("2026-12-20"))
        self.assertEqual(wt.edition("monthly", D("2028-03-01")).end, D("2028-02-29"))
