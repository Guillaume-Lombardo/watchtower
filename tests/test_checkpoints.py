"""Reprise après panne sur dépôt Git et origine temporaires, sans réseau."""
import datetime as dt
import json
from collections import Counter
from unittest import mock

import test_publish
from test_pipeline import fake_pages, fake_runner, wt


class ResumeTests(test_publish.PublishCase):
    def setUp(self):
        super().setUp()
        self.calls = Counter()
        self.fail_label = None
        self.change = lambda label, data: data
        self.enterContext(mock.patch.object(wt, "log"))
        self.enterContext(mock.patch.dict(wt.RUNNERS, {"claude": self.run_provider}))

    def run_provider(self, prompt, workdir, label, schema, search, *, timeout=None):
        self.calls[label] += 1
        if label == self.fail_label:
            raise wt.PipelineError("panne")
        data = json.loads(fake_runner("claude")(prompt, workdir, label, schema, search))
        if label == "synthesis":
            # Une neuvième proposition force un deuxième lot.
            data["claims"].append(data["claims"][0].copy())
        return json.dumps(self.change(label, data))

    def build(self, ed=None, push=False, snapshot=None):
        return wt.produce(ed or self.ed, ["claude"], push=push, force=False, snapshot=snapshot)

    def interrupt(self, label, **kwargs):
        self.fail_label = label
        with self.assertRaisesRegex(wt.PipelineError, label):
            self.build(**kwargs)
        self.fail_label = None

    def test_resume_second_batch_rechecks_pages_and_installs_only_fresh_files(self):
        self.interrupt("verification-2", push=True)
        self.assertFalse(self.ed.path.exists())
        self.assertIsNone(self.publisher.attested(self.ed))
        residue = next(wt.RUNS.glob("weekly-*/raw/weekly/*/research.claude.json"))
        residue.write_text("altéré")
        with mock.patch.object(wt, "check_urls", wraps=fake_pages) as pages, \
                mock.patch.object(wt.claims, "decisions", wraps=wt.claims.decisions) as checks:
            self.build(push=True)
        self.assertEqual(self.calls, {"research.trends": 1, "research": 1, "synthesis": 1,
                                      "verification-1": 1, "verification-2": 2})
        self.assertEqual((pages.call_count, checks.call_count), (1, 2))
        self.assertIn("items", json.loads((self.ed.raw_dir / residue.name).read_text()))
        self.assertTrue(self.publisher.attested(self.ed))
        self.assertFalse(list(wt.RUNS.glob("resume-*")))
        self.assertFalse(self.git("ls-tree", "origin/main", "--", "runs"))

    def test_month_and_year_resume_after_writer_outage(self):
        for kind, day, label in (("monthly", 1, "gap1"), ("yearly", 20, "impact")):
            ed = wt.edition(kind, dt.date(2026, 12, day))
            self.interrupt("synthesis", ed=ed)
            self.assertTrue(self.build(ed).is_file())
            self.assertEqual(self.calls[label], 1)
        self.assertEqual(self.calls["synthesis"], 4)

    def test_resumes_only_in_same_edition_and_mode(self):
        self.interrupt("synthesis")
        self.interrupt("synthesis", ed=wt.edition("weekly", dt.date(2026, 11, 30)))
        self.interrupt("synthesis", push=True)
        self.assertEqual(self.calls["research"], 3)
        self.build()
        self.build(push=True)
        self.assertEqual(self.calls["research"], 3)

    def test_freshness_and_context(self):
        self.assertTrue({"watchtower.py", "pipeline.py", "links.py"} <= wt.pipeline.LOADED_CODE.keys())
        self.interrupt("synthesis")
        for changed in (mock.patch.object(wt.pipeline, "CLAUDE_MODEL", "autre"),
                        mock.patch.object(wt.pipeline, "LOADED_CODE", {}),
                        mock.patch.object(wt.checkpoints, "VERSION", 2),
                        mock.patch.object(wt, "today_paris", return_value=dt.date(2026, 1, 1))):
            before = self.calls["research"]
            with changed:
                self.interrupt("synthesis")
            self.assertEqual(self.calls["research"], before + 1)
            self.interrupt("synthesis")
            self.assertEqual(self.calls["research"], before + 2)
        for file in (wt.PROMPTS / "style.md", wt.SCHEMAS / "verification.schema.json"):
            file.write_text(file.read_text() + "\n")
            before = self.calls["research"]
            self.interrupt("synthesis")
            self.assertEqual(self.calls["research"], before + 1)
        now = wt.time.time()
        before = self.calls["research"]
        for delta in (-10, wt.checkpoints.MAX_AGE + 1):
            with mock.patch.object(wt.checkpoints.time, "time", return_value=now + delta):
                self.interrupt("synthesis")
        self.assertEqual(self.calls["research"], before + 2)

    def test_role_change_invalidates_identical_prompts_and_verdicts(self):
        with mock.patch.dict(wt.RUNNERS, {"codex": self.run_provider}):
            self.fail_label = "verification-2"
            for writer, verifier in (("claude", "claude"), ("codex", "claude"), ("codex", "codex")):
                with self.assertRaisesRegex(wt.PipelineError, self.fail_label):
                    wt.produce(self.ed, list(wt.PROVIDERS), push=False, force=False,
                               researchers=["claude"], roles=wt.routing.Roles(writer, verifier))
        self.assertEqual(self.calls["synthesis"], 3)
        self.assertEqual(self.calls["verification-1"], 3)

    def test_new_archive_and_provider_budget(self):
        self.interrupt("synthesis")
        with mock.patch.object(wt, "provider_levels", return_value={"claude": "red"}):
            with self.assertRaisesRegex(wt.PipelineError, "red"):
                self.build()
        self.git("commit", "--allow-empty", "-m", "base")
        self.git("push", "origin", "HEAD:main")
        self.interrupt("synthesis")
        self.assertEqual(self.calls["research"], 1)
        self.build(wt.edition("weekly", dt.date(2026, 11, 16)), push=True)
        self.interrupt("synthesis")
        self.assertEqual(self.calls["research"], 3)

    def test_only_selected_feed_entries_change_search(self):
        self.interrupt("synthesis")
        row = dict(date="2026-11-24", seen="2026-11-24", title="Piste", url="https://news.example/article")
        snapshot = wt.feeds.Snapshot({"Ex": [row]}, ["alerte"])
        self.interrupt("synthesis", snapshot=snapshot)
        self.assertEqual(self.calls["research"], 1)
        row.update(date="2026-11-16", seen="2026-11-17")
        self.build(snapshot=snapshot)
        self.assertEqual(self.calls["research"], 2)

    def test_retry_only_missing_provider(self):
        with mock.patch.dict(wt.RUNNERS, {"codex": mock.Mock(side_effect=wt.PipelineError("panne"))}):
            self.fail_label = "synthesis"
            with self.assertRaisesRegex(wt.PipelineError, "synthesis"):
                wt.produce(self.ed, ["codex", "claude"], push=False, force=False)
        self.fail_label = None
        retry = mock.Mock(wraps=fake_runner("codex"))
        with mock.patch.dict(wt.RUNNERS, {"codex": retry}):
            wt.produce(self.ed, ["codex", "claude"], push=False, force=False)
            self.assertEqual(retry.call_count, 1)
            self.assertEqual(retry.call_args.args[2], "research")
        self.assertEqual((self.calls["research.trends"], self.calls["research"]), (1, 1))

    def test_empty_trend_snapshot_after_outage(self):
        self.fail_label = "research.trends"
        self.change = lambda label, data: {} if label == "synthesis" else data
        with self.assertRaises(wt.PipelineError):
            self.build()
        self.fail_label = None
        self.change = lambda label, data: data
        self.assertIn("échec du relevé", self.build().read_text())
        self.assertEqual((self.calls["research.trends"], self.calls["research"]), (1, 1))

    def test_insufficient_search_is_retried(self):
        def insufficient(label, data):
            if label == "research":
                for item in data["items"][4:]:
                    item["kind"] = "rumeur"
            return data

        self.change = insufficient
        with self.assertRaisesRegex(wt.PipelineError, "cinq groupes"):
            self.build()
        self.change = lambda label, data: data
        self.build()
        self.assertEqual(self.calls["research"], 2)

    def test_network_outage_during_retry_keeps_validated_calls(self):
        self.interrupt("verification-2")
        with mock.patch.object(wt, "check_urls", lambda urls, *, budget: {
                u: dict(url=u, status=None, verdict="unverifiable", page_date=None) for u in urls}):
            with self.assertRaisesRegex(wt.PipelineError, "cinq groupes"):
                self.build()
        self.build()
        self.assertEqual(self.calls, {"research.trends": 1, "research": 1, "synthesis": 1,
                                      "verification-1": 1, "verification-2": 2})

    def test_retry_impact_when_pages_disappeared(self):
        ed = wt.edition("yearly", dt.date(2026, 12, 20))
        self.interrupt("synthesis", ed=ed)

        def removed(urls, *, budget=None):
            return {u: dict(page, verdict="dead", status=404) if "claude0" not in u else page
                    for u, page in fake_pages(urls).items()}

        with mock.patch.object(wt, "check_urls", removed), self.assertRaisesRegex(wt.PipelineError, "1 sujets"):
            self.build(ed)
        self.build(ed)
        self.assertEqual(self.calls["impact"], 2)

    def test_failed_trend_scan_retried_with_insufficient_research(self):
        self.fail_label = "research.trends"
        self.change = lambda label, data: {"items": []} if label == "research" else data
        with self.assertRaisesRegex(wt.PipelineError, "0 événements"):
            self.build()
        self.fail_label = None
        self.change = lambda label, data: data
        self.build()
        self.assertEqual(self.calls["research.trends"], 2)

    def test_install_failure_before_attestation(self):
        with mock.patch.object(wt.Publisher, "install", side_effect=OSError), self.assertRaises(OSError):
            self.build(push=True)
        before = self.calls.copy()
        self.build(push=True)
        self.assertEqual(self.calls, before)
        self.assertTrue(self.publisher.attested(self.ed))

    def test_changed_page_invalidates_draft_and_affected_verification(self):
        self.interrupt("verification-2")

        def changed(urls, *, budget=None):
            pages = fake_pages(urls)
            for page in pages.values():
                page["excerpt"] = page["excerpt"].replace("publie", "diffuse")
            return pages

        with mock.patch.object(wt, "check_urls", changed):
            self.build()
        self.assertEqual(self.calls["research"], 1)
        self.assertEqual(self.calls["synthesis"], 2)
        self.assertEqual(self.calls["verification-1"], 2)

    def test_corrupt_forged_or_linked_files_are_not_replayed(self):
        target = self.root / "target"
        for issue in ("truncated", "forged", "symlink", "directory", "receipt"):
            with self.subTest(issue=issue):
                self.interrupt("verification-2")
                receipt, = (self.root / ".git").glob("resume-*")
                path, = wt.RUNS.glob(f"resume-*-{receipt.read_text()[0]}.json")
                self.assertEqual(path.stat().st_mode & 0o777, 0o600)
                if issue == "truncated":
                    path.write_text("{")
                elif issue == "forged":
                    path.write_text(path.read_text().replace("appuy", "autre"))
                elif issue == "symlink":
                    path.replace(target)
                    path.symlink_to(target)
                elif issue == "directory":
                    path.unlink()
                    path.mkdir()
                    (path / "residue").write_text("reste")
                else:
                    receipt.unlink()
                before = self.calls.copy()
                self.build()
                self.assertEqual(self.calls - before, dict.fromkeys(self.calls, 1))
        self.assertTrue(target.is_file())
        self.assertEqual(next(wt.RUNS.glob("quarantine-*/*/residue")).read_text(), "reste")

    def test_interruption_before_atomic_receipt_keeps_last_generation(self):
        def write(path, text):
            if path.parent == self.root / ".git" and self.calls["synthesis"]:
                raise OSError("interruption")
            original(path, text)

        original = wt.write_atomic
        with mock.patch.object(wt.pipeline, "write_atomic", write), self.assertRaises(OSError):
            self.build()
        self.build()
        self.assertEqual((self.calls["research"], self.calls["synthesis"]), (1, 2))

    def test_reject_bad_row_locally_preserve_ids_and_threshold(self):
        deep = []
        for _ in range(600):
            deep = [deep]
        for malformed in (None, {"text": "[contenu à écarter]"}, {"refs": [{}]}, {"kind": deep}):
            def change(label, data):
                if label == "synthesis":
                    row = data["claims"][1]
                    data["claims"][1] = None if malformed is None else dict(row, **malformed)
                return data

            self.change = change
            output = self.build()
            audit = json.loads(next(output.parents[1].glob("raw/*/*/claims.json")).read_text())
            self.assertEqual([r["id"] for r in audit["rejected"]], ["A2"])
            self.assertEqual([r["id"] for r in audit["decisions"]], ["A1", *[f"A{i}" for i in range(3, 10)]])
            self.assertNotIn("contenu à écarter", str(audit) + output.read_text())

        self.change = lambda label, data: {"claims": data["claims"][:4] + [None]} if label == "synthesis" else data
        with self.assertRaisesRegex(wt.PipelineError, "4 groupe"):
            self.build()
        self.change = lambda label, data: data
        self.assertTrue(self.build().exists())

    def test_bad_envelope_or_incomplete_verdict_never_cached(self):
        for label, bad in (("synthesis", {"claims": [None], "extra": 0}),
                           ("synthesis", {"claims": [None] * 33}),
                           ("verification-2", {"decisions": [dict(id="A9", verdict="insuffisant",
                                                                  sensitive=False, proofs=[{}])]}),
                           ("verification-2", {"decisions": []})):
            self.change = lambda step, data: bad if step == label else data
            with self.assertRaises(wt.PipelineError):
                self.build()
        self.change = lambda step, data: data
        self.build()
        self.assertEqual(self.calls, {"research.trends": 1, "research": 1, "synthesis": 3,
                                      "verification-1": 1, "verification-2": 3})
