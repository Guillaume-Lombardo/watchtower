"""Rejeu sur origine Git temporaire. Aucun accès aux données privées du checkout."""
import datetime as dt
import io
import json
from unittest import mock

import test_publish
from test_pipeline import fake_runner, wt

facts = wt.fact_memory
D = dt.date.fromisoformat


class MemoryTests(test_publish.PublishCase):
    def setUp(self):
        super().setUp()
        self.log = self.enterContext(mock.patch.object(wt, "log"))
        self.enterContext(mock.patch.object(wt, "today_paris", return_value=self.ed.published))
        self.enterContext(mock.patch.object(facts, "today_paris", return_value=D("2026-12-22")))
        self.events = self.ed.raw_dir / "events.json"
        self.audit = self.ed.raw_dir / "claims.json"

    def publish(self, ed=None):
        wt.produce(ed or self.ed, ["claude"], push=True, force=False)

    def update(self):
        self.git("add", "-A")
        self.git("commit", "-qm", "archive")
        self.git("push", "-q", "origin", "HEAD:main")

    def rows(self, eid=None, through=None):
        return facts.timeline(wt.RUNS, self.git, eid, through=through)

    def test_auto_refresh_git_only_idempotent_and_cutoff(self):
        with mock.patch("sys.stdout", new_callable=io.StringIO):
            self.assertEqual(wt.main(self.due), 0)
        with wt.source_archive._database(wt.RUNS) as db:
            total, = db.execute("SELECT COUNT(*) FROM entries WHERE category='published'").fetchone()
            self.assertEqual(total, 8)
        before = self.rows()
        self.assertEqual(len(before), 18)
        self.ed.path.write_text("brouillon")
        self.audit.unlink()
        self.events.write_text("invalide")
        self.git("add", "-A")
        self.git("commit", "-qm", "local")
        self.assertEqual(self.rows(), before)
        self.assertFalse(self.rows(through=D("2026-11-22")))
        with mock.patch.object(facts, "today_paris", return_value=D("2026-11-22")):
            self.assertFalse(self.rows(through=D("2027-01-01")))
        self.assertFalse(self.git("ls-tree", "origin/main", "--", "runs"))
        self.assertTrue(all(row["path"] == self.rel for row in before))

    def test_legacy_orphan_and_deleted_coverage(self):
        self.publish()
        report = json.loads(self.events.read_text())
        event = next(e for e in report["events"] if e.get("coverage"))
        eid = event["event_id"]
        del event["coverage"]
        self.events.write_text(json.dumps(report))
        self.update()
        self.assertEqual([r["category"] for r in self.rows(eid)], ["lead", "unconfirmed"])
        self.events.unlink()
        self.audit.unlink()
        self.update()
        lead, = self.rows(eid)
        self.assertTrue(lead["legacy"])
        self.assertIsNone(lead["item_id"])
        self.assertEqual(lead["providers"], ["claude"])
        self.ed.path.unlink()
        self.update()
        self.assertEqual(self.rows(), [])

    def test_corrections_belong_to_edition_and_respect_cutoff(self):
        self.publish()
        with self.ed.path.open("a") as out:
            out.write("\n## Correction du 30/11/2026\n\nRectification.\n## Correction du 01/01/2027\n")
        report = json.loads(self.events.read_text())
        del next(e for e in report["events"] if e.get("coverage"))["coverage"]
        self.events.write_text(json.dumps(report))
        self.update()
        for row in self.rows():
            if row["category"] in ("published", "unconfirmed"):
                self.assertEqual(row["corrections"], ["2026-11-30"])
        self.assertFalse(any(r.get("corrections") for r in self.rows(through=self.ed.published)))

    def test_version_needs_exact_origin_hash_date_and_content(self):
        self.publish()
        fact = next(r for r in self.rows() if r["category"] == "published")
        proof, = fact["proofs"]
        self.assertTrue(proof["version"])
        self.assertNotIn("excerpt", proof)
        with wt.source_archive._database(wt.RUNS, write=True) as db:
            db.execute("UPDATE observations SET origin='rss'")
        eid = fact["event_id"]
        self.assertIsNone(self.rows(eid)[1]["proofs"][0]["version"])
        with wt.source_archive._database(wt.RUNS, write=True) as db:
            db.execute("UPDATE observations SET origin='weekly/2026-11-23', day='2026-11-24'")
        self.assertIsNone(self.rows(eid, self.ed.published)[1]["proofs"][0]["version"])
        self.assertTrue(self.rows(eid)[1]["proofs"][0]["version"])
        with wt.source_archive._database(wt.RUNS, write=True) as db:
            db.execute("UPDATE versions SET excerpt='texte privé altéré'")
        self.assertIsNone(self.rows(eid)[1]["proofs"][0]["version"])
        wt.source_archive.daily(wt.RUNS, D("2028-01-01"), wt.feeds.Snapshot(), None, None)
        self.assertEqual(self.rows(eid)[1]["category"], "published")
        self.assertIsNone(self.rows(eid)[1]["proofs"][0]["version"])
        audit = json.loads(self.audit.read_text())
        del audit["sources"][proof["ref"]]
        self.audit.write_text(json.dumps(audit))
        self.update()
        self.assertEqual(self.rows(eid)[1]["category"], "unconfirmed")

    def test_watch_rejection_and_changed_render(self):
        def runner(prompt, workdir, label, schema, search, *, timeout=None):
            data = json.loads(fake_runner("claude")(prompt, workdir, label, schema, search))
            if label == "research":
                data["items"][0].update(kind="annonce", follow_up="Ouverture", due_date="2027-01-15")
            if label == "synthesis":
                data["claims"][0].update(kind="annonce", section=wt.weekly.WATCH)
                data["claims"].append({})
            if label == "verification-1":
                data["decisions"][1]["verdict"] = "contredit"
            return json.dumps(data)

        with mock.patch.dict(wt.RUNNERS, {"claude": runner}):
            self.publish()
        rows = self.rows()
        rejected = [r for r in rows if r["category"] == "rejected"]
        self.assertEqual([r["id"] for r in rejected], ["A2", "A9"])
        self.assertNotIn("text", rejected[0])
        self.assertIsNone(rejected[1]["event_id"])
        watch, = [r for r in rows if r.get("watch")]
        self.assertEqual(watch["watch"]["due_date"], "2027-01-15")
        self.assertEqual(watch["kind"], "annonce")
        self.ed.path.write_text(self.ed.path.read_text().replace(watch["text"], "Autre texte."))
        self.update()
        lead, missing = self.rows(watch["event_id"])
        self.assertEqual(missing["category"], "unconfirmed")
        self.assertNotIn("watch", missing)

    def test_rejected_update_does_not_replace_watch(self):
        eid = None

        def runner(prompt, workdir, label, schema, search, *, timeout=None):
            data = json.loads(fake_runner("claude")(prompt, workdir, label, schema, search))
            if label == "research":
                item = data["items"][0]
                item["title"] = "Ouverture du Projet Atlas"
                if not eid:
                    item.update(kind="annonce", follow_up="Ouverture", due_date="2027-01-15")
                else:
                    item.update(prior_event_id=eid, development="Essai public")
                    data["rechecks"] = [dict(event_id=eid, query="Ouverture")]
            if label == "synthesis" and not eid:
                data["claims"][0].update(kind="annonce", section=wt.weekly.WATCH)
            if label == "verification-1" and eid:
                data["decisions"][0]["verdict"] = "insuffisant"
            return json.dumps(data)

        with mock.patch.dict(wt.RUNNERS, {"claude": runner}):
            self.publish()
            eid = next(r["event_id"] for r in self.rows() if r.get("watch"))
            self.publish(wt.Edition("weekly", D("2026-11-30")))
        _, watch, update, rejected = self.rows(eid)
        self.assertIn("watch", watch)
        self.assertEqual(update["status"], "update")
        self.assertEqual(rejected["category"], "rejected")

    def test_three_horizons_reuse_occurrence_and_scope_impact(self):
        self.publish()
        self.publish(wt.Edition("monthly", D("2026-12-01")))
        self.publish(wt.Edition("yearly", D("2026-12-20")))
        rows = self.rows()
        self.assertNotIn("unconfirmed", {r["category"] for r in rows})
        published = [r for r in rows if r["category"] == "published"]
        self.assertEqual({r["edition"] for r in published}, set(facts.KINDS))
        monthly = next(r for r in published if r["edition"] == "monthly" and "/weekly/" in r["group"])
        history = self.rows(monthly["event_id"])
        self.assertEqual(history[-1], monthly)
        self.assertEqual(history[0]["edition"], "weekly")
        self.assertEqual(history[0]["group"], monthly["group"])
        self.assertTrue(monthly["proofs"][0]["version"])
        _, impact = self.rows("yearly/2026-12-20/I1")
        self.assertEqual(impact["kind"], "impact")
        self.assertEqual(len(impact["proofs"]), 2)
        self.assertFalse(self.rows(impact["event_id"], D("2026-12-19")))

    def test_migration_and_rollback(self):
        self.publish()
        with wt.source_archive._database(wt.RUNS, write=True) as db:
            db.execute("DROP TABLE entries")
            db.execute("PRAGMA user_version=1")
        rows = self.rows()
        self.assertTrue(any(r.get("proofs") and r["proofs"][0]["version"] for r in rows))
        with wt.source_archive._database(wt.RUNS, write=True) as db:
            db.execute("""CREATE TRIGGER broken BEFORE INSERT ON entries
                          BEGIN SELECT RAISE(ABORT, 'erreur'); END""")
        with mock.patch("sys.stdout", new_callable=io.StringIO):
            self.assertEqual(wt.main(self.due), 0)
        self.log.assert_any_call("Alerte archive des sources (IntegrityError).")
        with wt.source_archive._database(wt.RUNS) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM entries").fetchone()[0], len(rows))
