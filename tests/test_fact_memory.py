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
        with facts.private_store.database(wt.RUNS) as db:
            total, = db.execute("SELECT COUNT(*) FROM entries WHERE category='published'").fetchone()
            self.assertEqual(total, 8)
        before = facts.timeline(wt.RUNS, wt.repository().git, through=self.ed.published)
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

    def test_publication_v2_checks_both_files_and_rebuilds_the_block(self):
        month = wt.edition("monthly", D("2026-12-01"))
        self.publish(month)
        path = month.raw_dir / "claims.json"
        original, markdown = path.read_text(), month.path.read_text()
        self.assertTrue(any(r["category"] == "published" for r in self.rows()))

        def reject(audit, text=markdown, *, reseal=False):
            if reseal:
                del audit["publication_sha256"]
                audit = wt.publication_audit.seal(audit, text)
            path.write_text(json.dumps(audit))
            month.path.write_text(text)
            self.update()
            rows = [r for r in self.rows() if r["category"] != "lead"]
            self.assertTrue(any(r["category"] == "unconfirmed" for r in rows))
            self.assertFalse(any("text" in r or "proofs" in r for r in rows))
            self.assertFalse(wt.fact_memory.context(self.git, wt.edition("yearly", D("2026-12-20")),
                                                    D("2026-12-20")))

        reject(json.loads(original), markdown.replace("## Méthode", "## Méthode modifiée"))
        reject(json.loads(original), markdown.rstrip())
        audit = json.loads(original)
        audit["excluded"]["signal_X"] = 99
        reject(audit)
        # Une empreinte recalculée ne dispense ni du contrôle des preuves ni de celui du rendu.
        for change in ("texte", "rang", "rubrique", "date", "lien", "passage", "doublon", "type", "absent"):
            with self.subTest(change=change):
                audit = json.loads(original)
                first, second = audit["decisions"][:2]
                ref = first["refs"][0]
                text = markdown
                if change == "texte":
                    first["text"] = "La formulation a changé."
                    first["text_sha256"] = wt.claims.digest(first["text"])
                elif change == "rang":
                    first["position"], second["position"] = second["position"], first["position"]
                elif change == "rubrique":
                    first["published_section"] = "Par thème"
                elif change == "date":
                    audit["sources"][ref]["date"] = "2026-12-21"
                elif change == "lien":
                    text = markdown.replace("https://news.example/", "https://autre.example/", 1)
                elif change == "passage":
                    first["passages_sha256"][ref] = wt.claims.digest("")
                elif change == "doublon":
                    first["position"] = second["position"]
                elif change == "type":
                    first["position"] = "1"
                else:
                    del first["text"]
                reject(audit, text, reseal=True)

    def test_no_downgrade_or_guessing_unknown_audits(self):
        self.publish()
        audit = json.loads(self.audit.read_text())
        for version in (3, "2", 2.0, True, None, 1):
            with self.subTest(version=version):
                self.audit.write_text(json.dumps(dict(audit, version=version)))
                self.update()
                with self.assertRaisesRegex(ValueError, "audit (incompatible|hybride)"):
                    self.rows()

    def test_correction_is_not_part_of_the_original_or_a_source_of_claims(self):
        self.publish()
        original = self.ed.path.read_text()
        correction = "\n## Correction du 30/11/2026\n\n- **Fait** : Ajout libre. ([ex](https://ex.example/))\n"
        self.ed.path.write_text(original + correction)
        self.update()
        published = [r for r in self.rows() if r["category"] == "published"]
        self.assertEqual(len(published), 8)
        self.assertTrue(all(r["corrections"] == ["2026-11-30"] for r in published))
        self.assertNotIn("Ajout libre", json.dumps(published))
        self.ed.path.write_text(original.replace("## En bref", "## Autre") + correction)
        self.update()
        self.assertFalse(any(r["category"] == "published" for r in self.rows()))

    def test_only_selected_text_is_public(self):
        def runner(prompt, workdir, label, schema, search, *, timeout=None):
            data = json.loads(fake_runner("claude")(prompt, workdir, label, schema, search))
            if label == "synthesis":
                for i, claim in enumerate(data["claims"]):
                    claim.update(text=f"Le projet présente sa nouvelle version {chr(65 + i)}.")
                data["claims"][-1]["text"] = "Proposition refusée par le contrôle."
                data["claims"].append({"text": "Donnée mal formée."})
            if label == "verification-1":
                data["decisions"][-1].update(verdict="contredit", proofs=[])
            return json.dumps(data)

        with mock.patch.dict(wt.RUNNERS, {"claude": runner}):
            self.publish()
        trace = self.audit.read_text()
        for private in ("Proposition refusée", "Donnée mal formée", "Le projet de recherche", '"quote"', '"excerpt"'):
            self.assertNotIn(private, trace)
        audit = json.loads(trace)
        self.assertEqual(sum("text" in d for d in audit["decisions"]), 7)
        self.assertEqual(len(audit["rejected"]), 1)
        self.assertEqual(sum(r["category"] == "published" for r in self.rows()), 7)

    def test_version_needs_exact_origin_hash_date_and_content(self):
        self.publish()
        fact = next(r for r in self.rows() if r["category"] == "published")
        proof, = fact["proofs"]
        self.assertTrue(proof["version"])
        self.assertNotIn("excerpt", proof)
        with facts.private_store.database(wt.RUNS, write=True) as db:
            db.execute("UPDATE observations SET origin='rss'")
        eid = fact["event_id"]
        self.assertIsNone(self.rows(eid)[1]["proofs"][0]["version"])
        with facts.private_store.database(wt.RUNS, write=True) as db:
            db.execute("UPDATE observations SET origin='weekly/2026-11-23', day='2026-11-24'")
        self.assertIsNone(self.rows(eid, self.ed.published)[1]["proofs"][0]["version"])
        self.assertTrue(self.rows(eid)[1]["proofs"][0]["version"])
        with facts.private_store.database(wt.RUNS, write=True) as db:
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
            self.publish(wt.edition("weekly", D("2026-11-30")))
        _, watch, update, rejected = self.rows(eid)
        self.assertIn("watch", watch)
        self.assertEqual(update["status"], "update")
        self.assertEqual(rejected["category"], "rejected")

    def test_three_horizons_reuse_occurrence_and_scope_impact(self):
        self.publish()
        self.publish(wt.edition("monthly", D("2026-12-01")))
        self.publish(wt.edition("yearly", D("2026-12-20")))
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

    def test_incremental_reads_and_writes_only_the_new_week(self):
        self.publish()
        git = mock.Mock(wraps=self.git)
        cold = facts.timeline(wt.RUNS, git)
        self.assertEqual(len([c for c in git.call_args_list if c.args[0] == "cat-file"]), 3)
        git.reset_mock()
        self.assertEqual(facts.timeline(wt.RUNS, git), cold)
        self.assertEqual([c.args[0] for c in git.call_args_list], ["rev-parse", "rev-parse"])

        def changes():
            return facts.refresh(wt.RUNS, git, facts.today_paris(), query=lambda db, commit: db.total_changes)

        self.assertEqual(changes(), 0)
        second = wt.edition("weekly", D("2026-11-30"))
        self.publish(second)
        git.reset_mock()
        written = changes()
        blobs = {self.git("rev-parse", f"origin/main:{path.relative_to(self.root)}")
                 for path in (second.path, second.raw_dir / "claims.json", second.raw_dir / "events.json")}
        self.assertCountEqual([c.args[2] for c in git.call_args_list if c.args[0] == "cat-file"], blobs)
        appended = self.rows()
        self.assertEqual(written, len(appended) - len(cold) + 2)  # invalidation et nouveau repère
        self.assertEqual(self.rebuild(), appended)
        with mock.patch.object(facts, "INDEX_FORMAT", 99):
            self.assertGreater(changes(), len(appended))
            self.assertEqual(self.rows(), appended)

    def rebuild(self):
        with facts.private_store.database(wt.RUNS, write=True) as db:
            db.execute("DELETE FROM fact_index")
        return self.rows()

    def test_same_day_report_correction_and_divergence(self):
        day = D("2027-03-01")
        with mock.patch.object(facts, "today_paris", return_value=day):
            week = wt.edition("weekly", day)
            self.publish(week)
            original = self.rows()
            self.publish(wt.edition("monthly", day))
            both = self.rows()
            self.assertEqual(both, self.rebuild())
            self.assertEqual([r["edition"] for r in both[:len(original)]], ["weekly"] * len(original))
            self.assertTrue(any(r["edition"] == "monthly" and r["category"] == "published" for r in both))
            with week.path.open("a") as out:
                out.write("\n## Correction du 02/03/2027\n\nRectification.\n")
            self.update()
            self.assertFalse(any(r.get("corrections") for r in self.rows()))
        with mock.patch.object(facts, "today_paris", return_value=D("2027-03-02")):
            corrected = self.rows()
            self.assertTrue(any(r.get("corrections") for r in corrected))
            self.assertEqual(corrected, self.rebuild())
            self.git("update-ref", "refs/remotes/origin/main", original[0]["commit"])
            self.assertEqual(self.rows(), original)

    def test_legacy_replay_and_modified_index(self):
        self.publish()
        self.events.unlink()
        self.audit.unlink()
        self.update()
        legacy = self.rows()
        self.assertTrue(all(r["legacy"] for r in legacy))
        self.publish(wt.edition("monthly", D("2026-12-01")))
        appended = self.rows()
        self.assertEqual(appended, self.rebuild())
        with facts.private_store.database(wt.RUNS, write=True) as db:
            db.execute("UPDATE entries SET payload='{}'")
        self.assertEqual(self.rows(), appended)

    def test_revision_change_rolls_back_and_unavailable_store_uses_git(self):
        self.publish()
        first = self.rows()
        self.publish(wt.edition("monthly", D("2026-12-01")))
        commit = self.git("rev-parse", "origin/main")
        with mock.patch.object(facts.History, "origin", side_effect=[commit, first[0]["commit"]]):
            with self.assertRaisesRegex(ValueError, "origine modifiée"):
                self.rows()
        with facts.private_store.database(wt.RUNS) as db:
            self.assertEqual(db.execute("SELECT revision FROM fact_index").fetchone()[0], first[0]["commit"])
            self.assertEqual(db.execute("SELECT COUNT(*) FROM entries").fetchone()[0], len(first))
        with mock.patch.object(facts.private_store, "database", side_effect=PermissionError("information sensible")), \
                mock.patch("sys.stderr", new_callable=io.StringIO) as err:
            direct = self.rows()
            self.assertIn("PermissionError", err.getvalue())
            self.assertNotIn("information sensible", err.getvalue())
            eid = next(r["event_id"] for r in first if r["category"] == "published")
            self.assertEqual(self.rows(eid, self.ed.published),
                             [r for r in direct if r["event_id"] == eid and r["edition"] == "weekly"])
        expected = self.rows()
        for row in expected:
            for proof in row.get("proofs", []):
                proof["version"] = None
        self.assertEqual(direct, expected)

    def test_first_invalid_audit_does_not_break_later_collection(self):
        self.publish()
        self.audit.write_text("invalide")
        self.update()
        fresh = wt.RUNS / "fresh"
        fresh.mkdir()
        with self.assertRaises(json.JSONDecodeError):
            facts.timeline(fresh, self.git)
        wt.source_archive.daily(fresh, facts.today_paris(), wt.feeds.Snapshot(), None, None)

    def test_concurrent_invalidation_during_replay_cannot_install_partial_index(self):
        self.publish()
        self.rows()
        self.publish(wt.edition("monthly", D("2026-12-01")))

        def invalidate(*args, **kwargs):
            if args[0] == "ls-tree":
                with facts.private_store.database(wt.RUNS, write=True) as db:
                    db.execute("DELETE FROM entries")
            return self.git(*args, **kwargs)

        with self.assertRaisesRegex(facts.private_store.InvalidArchive, "index modifié"):
            facts.refresh(wt.RUNS, invalidate, facts.today_paris())
        rows = self.rows()
        self.assertEqual({row["edition"] for row in rows}, {"weekly", "monthly"})
        self.assertEqual(rows, self.rebuild())

    def test_one_git_snapshot_per_draft_without_private_store(self):
        self.publish()
        month = wt.edition("monthly", D("2026-12-01"))
        git = mock.Mock(wraps=self.git)
        with mock.patch.object(wt.Repository, "git", git), \
                mock.patch.object(facts.private_store, "database", side_effect=AssertionError):
            run = wt.RunContext(month, wt.compose())
            registry = wt.rebuild(run)
            self.git("update-ref", "refs/remotes/origin/main", "origin/main~1")
            weeklies = wt.pipeline.editions_overlapping(run.history, "weekly", month.start, month.end)
            self.assertTrue(registry.history and run.facts and weeklies)
            self.assertEqual(sum(c.args[0] == "ls-tree" for c in git.call_args_list), 1)
            self.assertEqual(sum(c.args[0] == "cat-file" for c in git.call_args_list), 3)
            self.assertFalse(wt.rebuild(wt.RunContext(month, wt.compose())).history)

    def test_migrate_v2_rebuilds_entries_and_keeps_observations(self):
        self.publish()
        expected = self.rows()
        with facts.private_store.database(wt.RUNS, write=True) as db:
            db.execute("DELETE FROM entries")
            for action in ("INSERT", "UPDATE", "DELETE"):
                db.execute(f"DROP TRIGGER invalidate_{action}")
            db.execute("DROP TABLE fact_index")
            db.execute("PRAGMA user_version=2")
        self.assertEqual(self.rows(), expected)
        with facts.private_store.database(wt.RUNS) as db:
            self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], 3)

    def test_migration_and_rollback(self):
        self.publish()
        with facts.private_store.database(wt.RUNS, write=True) as db:
            db.execute("DROP TABLE fact_index")
            db.execute("DROP TABLE entries")
            db.execute("PRAGMA user_version=1")
        rows = self.rows()
        self.assertTrue(any(r.get("proofs") and r["proofs"][0]["version"] for r in rows))
        with facts.private_store.database(wt.RUNS, write=True) as db:
            db.execute("DELETE FROM fact_index")
            db.execute("""CREATE TRIGGER broken BEFORE INSERT ON entries
                          BEGIN SELECT RAISE(ABORT, 'erreur'); END""")
        with mock.patch("sys.stdout", new_callable=io.StringIO):
            self.assertEqual(wt.main(self.due), 0)
        self.log.assert_any_call("Alerte archive des sources (IntegrityError).")
        with facts.private_store.database(wt.RUNS) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM entries").fetchone()[0], len(rows))
