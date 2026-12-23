"""Publication avec un vrai dépôt git (origine nue locale) : reprise après un push raté, garde-fous."""
import datetime as dt
import hashlib
import io
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import watchtower as wt  # noqa: E402
from test_pipeline import REAL_ROOT, fake_runner, fake_pages  # noqa: E402


def sh(cwd, *args):
    return subprocess.run(args, cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


class PublishCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        base = Path(self.tmp.name)
        self.origin = base / "origin.git"
        sh(base, "git", "init", "-q", "--bare", "-b", "main", str(self.origin))
        self.root = base / "work"
        sh(base, "git", "clone", "-q", str(self.origin), str(self.root))
        for args in (("user.email", "test@example.com"), ("user.name", "test")):
            sh(self.root, "git", "config", *args)
        for d in ("prompts", "schemas"):
            shutil.copytree(REAL_ROOT / d, self.root / d)
        shutil.copy(REAL_ROOT / ".gitignore", self.root / ".gitignore")
        sh(self.root, "git", "add", "-A")
        sh(self.root, "git", "commit", "-qm", "base")
        sh(self.root, "git", "push", "-q", "origin", "HEAD:main")
        self.research_calls = 0
        runner = fake_runner("codex")

        def counting(prompt, workdir, label, schema, search, *, timeout=None):
            self.research_calls += bool(search)
            return runner(prompt, workdir, label, schema, search)

        patches = [
            mock.patch.object(wt.feeds, "FEEDS", {}),
            mock.patch.object(wt, "ROOT", self.root),
            mock.patch.object(wt, "PROMPTS", self.root / "prompts"),
            mock.patch.object(wt, "SCHEMAS", self.root / "schemas"),
            mock.patch.object(wt, "RUNS", self.root / "runs"),
            mock.patch.dict(wt.RUNNERS, {"codex": counting, "claude": counting}),
            mock.patch.object(wt, "check_urls", fake_pages),
            mock.patch.object(wt, "provider_levels", lambda budget: {}),
            mock.patch.object(wt.routing, "which", side_effect=lambda name: name),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

        self.publisher = wt.publisher()
        self.git = self.publisher.repo.git
        self.ed = wt.edition("weekly", dt.date(2026, 11, 23))
        self.rel = self.ed.path.relative_to(self.root).as_posix()
        self.due = ["due", "--today", "2026-11-23"]

    def on_origin(self, rel):
        return subprocess.run(["git", "cat-file", "-e", f"main:{rel}"], cwd=self.origin,
                              stderr=subprocess.DEVNULL).returncode == 0


class PublishTests(PublishCase):
    def test_lock_excludes_another_pass_and_refuses_symlinks(self):
        lock = wt.lock_runs(wt.RUNS)
        assert lock is not None
        with lock:
            self.assertEqual(wt.main(self.due), 3)
        self.assertEqual(wt.main(self.due + ["--dry-run"]), 0)
        path = wt.RUNS / ".lock"
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        path.unlink()
        target = self.root / "private"
        path.symlink_to(target)
        self.assertEqual(wt.main(self.due), 1)
        self.assertFalse(target.exists())
        self.assertEqual(self.research_calls, 0)

    def test_scheduled_budget_reaches_both_researchers_and_all_steps(self):
        clock = mock.Mock(return_value=0.0)

        def pull():
            clock.return_value = 5850.0  # 150 secondes pour le reste du passage.

        runners = {name: mock.Mock(wraps=fake_runner(name)) for name in wt.PROVIDERS}
        with mock.patch.object(wt.Repository, "pull_rebase", side_effect=pull), mock.patch.dict(wt.RUNNERS, runners), \
                mock.patch.object(wt, "check_urls", wraps=fake_pages) as read, \
                mock.patch.object(wt, "provider_levels", return_value={}) as levels:
            self.assertEqual(wt.main(self.due, clock=clock), 0)
        self.assertCountEqual([(name, call.args[2], call.kwargs["timeout"]) for name, runner in runners.items()
                               for call in runner.call_args_list],
                              [("codex", "research.trends", 150), ("claude", "research.trends", 150),
                               ("codex", "research", 150), ("claude", "research", 150),
                               ("claude", "synthesis", 150), ("claude", "verification-1", 150)])
        budget = levels.call_args_list[0].args[0]
        self.assertTrue(all(call.args[0] is budget for call in levels.call_args_list))
        self.assertGreaterEqual(read.call_count, 2)
        self.assertTrue(all(call.kwargs["budget"] is budget for call in read.call_args_list))

    def test_expired_pass_does_not_limit_later_invocations(self):
        clock = mock.Mock(return_value=0.0)

        def pull():
            clock.return_value = 6001.0

        with mock.patch.object(wt.Repository, "pull_rebase", side_effect=pull):
            self.assertEqual(wt.main(self.due, clock=clock), 1)
        self.assertEqual(self.research_calls, 0)
        self.assertFalse(self.on_origin(self.rel))
        for args in (self.due + ["--no-push"], ["weekly", "--date", "2026-11-23", "--no-push"]):
            runner = mock.Mock(wraps=fake_runner("claude"))
            with self.subTest(args=args), mock.patch.dict(wt.RUNNERS, {"claude": runner}):
                self.assertEqual(wt.main(args, clock=clock), 0)
                self.assertEqual([call.kwargs["timeout"] for call in runner.call_args_list],
                                 [900, 3600, 1800, 1800])
        self.assertEqual(wt.main(self.due, clock=clock), 0)
        self.assertTrue(self.on_origin(self.rel))

    def test_ordinary_days_feed_weekly_even_during_an_outage(self):
        feeds = {"OpenAI": ("https://openai.com/news/rss.xml", "https://openai.com/index/")}
        row = dict(url="https://openai.com/index/new", date="2026-11-17", title="Piste du mardi")
        cache = wt.RUNS / "rss-openai.json"
        initial = self.git("rev-parse", "origin/main")
        with mock.patch.object(wt.feeds, "FEEDS", feeds), mock.patch.object(wt, "today_paris") as today, \
                mock.patch.object(wt.feeds, "download") as download, \
                mock.patch("sys.stdout", new_callable=io.StringIO) as out:
            download.return_value = dict(status=200, items=[row, row], validators={})
            for day in (17, 18):
                today.return_value = dt.date(2026, 11, day)
                self.assertEqual(wt.main(["due"]), 0)
                self.assertEqual(self.git("rev-parse", "origin/main"), initial)
                self.assertEqual(self.research_calls, 0)
                self.assertEqual(json.loads(cache.read_text())["items"], [dict(row, seen="2026-11-17")])
            self.assertEqual(out.getvalue().count("RIEN À FAIRE"), 2)
            today.return_value = dt.date(2026, 11, 23)
            download.side_effect = TimeoutError
            self.assertEqual(wt.main(["due"]), 0)
        self.assertIn("Alerte flux RSS", out.getvalue())
        self.assertIn("PUBLIÉ", out.getvalue())
        prompt = next(wt.RUNS.glob("weekly-*/research.prompt.md")).read_text()
        self.assertEqual(prompt.count(row["url"]), 1)
        self.assertNotIn(row["url"], next(wt.RUNS.glob("weekly-*/synthesis.prompt.md")).read_text())
        self.assertIn("Alerte flux RSS", self.ed.path.read_text())
        self.assertIn("OpenAI (1)", self.ed.path.read_text())
        self.assertFalse(self.on_origin("runs/rss-openai.json"))
        for path in self.ed.raw_dir.glob("*.json"):
            self.assertNotIn(row["title"], path.read_text())

    def test_failed_push_is_resumed_without_new_research(self):
        rel = "weekly/2026-11-23_ai-weekly.md"
        sh(self.root, "git", "remote", "set-url", "--push", "origin", str(self.root / "nowhere.git"))
        self.assertEqual(wt.main(["due", "--today", "2026-11-23"]), 1)
        self.assertFalse(self.on_origin(rel))
        calls = self.research_calls
        original = self.publisher.inventory(self.ed)
        assert original is not None
        # Format et emplacements conservés pour une reprise après mise à jour du script.
        manifest = json.dumps({"edition": "ai-weekly 2026-11-23 (2026-11-16 → 2026-11-22)",
                               "files": original}, sort_keys=True).encode()
        self.assertEqual((wt.RUNS / "publish-weekly-2026-11-23.json").read_bytes(), manifest)
        self.assertEqual((self.root / ".git/publish-weekly-2026-11-23").read_bytes(),
                         hashlib.sha256(manifest).hexdigest().encode())
        self.assertGreater(calls, 0)

        sh(self.root, "git", "remote", "set-url", "--push", "origin", str(self.origin))
        self.assertEqual(wt.main(["due", "--today", "2026-11-24"]), 0)
        self.assertTrue(self.on_origin(rel))
        self.assertEqual(self.research_calls, calls)
        self.assertEqual(self.publisher.inventory(self.ed), original)
        self.assertIn("raw/weekly/2026-11-23/events.json", original)
        self.assertIn("raw/weekly/2026-11-23/claims.json", original)
        self.assertTrue(self.on_origin("raw/weekly/2026-11-23/claims.json"))
        self.assertTrue(self.on_origin("raw/weekly/2026-11-23/events.json"))
        self.assertEqual(sh(self.origin, "git", "log", "-1", "--format=%s", "main"),
                         "docs(weekly): ai-weekly 2026-11-23")
        self.assertEqual(wt.main(["due", "--today", "2026-11-25"]), 0)  # RIEN À FAIRE

    def test_local_change_to_a_published_edition_blocks_the_push(self):
        self.assertEqual(wt.main(["due", "--today", "2026-11-23"]), 0)
        published = self.root / "weekly/2026-11-23_ai-weekly.md"
        published.write_text("réécrit\n")
        sh(self.root, "git", "commit", "-qam", "réécriture")
        self.assertEqual(wt.main(["due", "--today", "2026-11-30"]), 1)
        self.assertFalse(self.on_origin("weekly/2026-11-30_ai-weekly.md"))

    def test_commit_and_pull_failures_resume_exact_bytes(self):
        for fail in ("commit", "pull"):
            def fail_git(*args, **kwargs):
                if args[0] == fail and self.ed.path.exists():
                    raise wt.PipelineError("panne")
                return self.git(*args, **kwargs)

            with mock.patch.object(wt.Repository, "git", side_effect=fail_git):
                self.assertEqual(wt.main(self.due), 1)
            if fail == "commit":
                self.assertTrue(self.git("diff", "--cached", "--name-only"))
                calls = self.research_calls
                files = self.publisher.inventory(self.ed)
            self.assertEqual((self.research_calls, self.publisher.inventory(self.ed)), (calls, files))
        self.assertEqual(wt.main(self.due), 0)
        self.assertEqual((self.research_calls, self.publisher.inventory(self.ed)), (calls, files))
        self.assertTrue(self.on_origin(self.rel))

    def test_drafts_do_not_publish_or_overwrite(self):
        weekly = ["weekly", "--date", "2026-11-23"]
        for cmd in (self.due, weekly, weekly + ["--force"]):
            with mock.patch("sys.stdout", new_callable=io.StringIO) as out:
                self.assertEqual(wt.main(cmd + ["--no-push"]), 0)
            self.assertNotIn("PUBLIÉ", out.getvalue())
            path = self.root / out.getvalue().split("BROUILLON : ")[1].strip()
            self.assertTrue(path.is_relative_to(wt.RUNS))
            self.assertTrue(path.is_file())
            path.write_text("brouillon")
            self.assertFalse(any((self.root / d).exists() for d in ("weekly", "monthly", "yearly", "raw")))
        calls = self.research_calls
        with mock.patch("sys.stdout", new_callable=io.StringIO) as out:
            self.assertEqual(wt.main(self.due), 0)
        self.assertIn(f"PUBLIÉ : {self.rel}", out.getvalue())
        self.assertGreater(self.research_calls, calls)
        files = self.publisher.inventory(self.ed)
        self.assertNotEqual(self.ed.path.read_text(), "brouillon")
        self.assertEqual(wt.main(weekly + ["--force", "--no-push"]), 0)
        self.assertEqual(self.publisher.inventory(self.ed), files)
        for cmd in (self.due, weekly, weekly + ["--no-push"]):
            with mock.patch("sys.stdout", new_callable=io.StringIO) as out:
                self.assertEqual(wt.main(cmd), 0)
            self.assertIn("RIEN À FAIRE", out.getvalue())
            self.assertNotIn("PUBLIÉ", out.getvalue())
            self.assertNotIn("BROUILLON", out.getvalue())

        # L'édition apparaît entre la sélection des éditions dues et leur production.
        with mock.patch.object(wt.Pipeline, "due_editions", return_value=[self.ed]), \
                mock.patch("sys.stdout", new_callable=io.StringIO) as out:
            self.assertEqual(wt.main(self.due + ["--no-push"]), 0)
        self.assertIn("RIEN À FAIRE", out.getvalue())
        self.assertNotIn("BROUILLON", out.getvalue())

    def test_untracked_residues_and_symlink_are_saved(self):
        self.ed.path.parent.mkdir()
        target = self.root / "private"
        target.write_text("privé")
        self.ed.path.symlink_to(target)
        self.ed.raw_dir.mkdir(parents=True)
        (self.ed.raw_dir / "stray.json").write_text("reste")
        with mock.patch("sys.stdout", new_callable=io.StringIO) as out:
            self.assertEqual(wt.main(self.due), 0)
        self.assertIn("mis de côté", out.getvalue())
        self.assertEqual(target.read_text(), "privé")
        self.assertTrue(next(wt.RUNS.glob("quarantine-*/*.md")).is_symlink())
        self.assertEqual(next(wt.RUNS.glob("quarantine-*/*/stray.json")).read_text(), "reste")
        self.assertFalse(self.on_origin("raw/weekly/2026-11-23/stray.json"))
        self.assertTrue(self.on_origin(self.rel))

    def test_invalid_attestation_never_reused(self):
        manifest, receipt = self.publisher.manifest_paths(self.ed)
        for issue in ("modified", "missing", "extra", "corrupt", "edition", "outside", "forged", "symlink"):
            with self.subTest(issue=issue):
                with mock.patch.object(wt.Publisher, "publish", side_effect=wt.PipelineError("panne avant git add")):
                    calls = self.research_calls
                    self.assertEqual(wt.main(self.due), 1)
                    self.assertGreater(self.research_calls, calls)
                self.assertTrue(self.publisher.attested(self.ed))
                data = json.loads(manifest.read_text())
                if issue == "modified":
                    self.ed.path.write_text("modifié")
                elif issue == "missing":
                    self.ed.path.unlink()
                elif issue == "extra":
                    (self.ed.raw_dir / "extra").write_text("reste")
                elif issue == "corrupt":
                    manifest.write_text("{")
                elif issue == "symlink":
                    other = wt.RUNS / "copy"
                    self.ed.path.rename(other)
                    self.ed.path.symlink_to(other)
                else:
                    if issue == "edition":
                        data["edition"] = "autre"
                    elif issue == "outside":
                        data["files"]["../autre"] = "0" * 64
                    else:
                        self.ed.path.write_text("forgé")
                        data["files"] = self.publisher.inventory(self.ed)
                    manifest.write_text(json.dumps(data))
                    if issue != "forged":
                        receipt.write_text(hashlib.sha256(manifest.read_bytes()).hexdigest())
                self.assertIsNone(self.publisher.attested(self.ed))
        self.assertEqual(wt.main(self.due), 0)
        self.assertTrue(self.on_origin(self.rel))

    def test_resume_v1_receipt_without_regeneration(self):
        folder = REAL_ROOT / "tests/fixtures/reference/weekly"
        self.ed.path.parent.mkdir()
        self.ed.raw_dir.mkdir(parents=True)
        shutil.copyfile(folder / "edition.md", self.ed.path)
        for name in ("claims.json", "events.json"):
            shutil.copyfile(folder / name, self.ed.raw_dir / name)
        files = self.publisher.inventory(self.ed)
        manifest, receipt = self.publisher.manifest_paths(self.ed)
        manifest.write_bytes(json.dumps({"edition": str(self.ed), "files": files}, sort_keys=True).encode())
        receipt.write_text(hashlib.sha256(manifest.read_bytes()).hexdigest())
        with mock.patch.object(wt.routing, "choose", side_effect=AssertionError):
            wt.produce(self.ed, ["claude"], push=True, force=False)
        self.assertEqual(self.publisher.inventory(self.ed), files)
        self.assertTrue(self.on_origin(self.rel))

    def test_interrupted_generation_has_no_manifest(self):
        def interrupted(run, *args):
            run.save_raw("research.validated.json", {})
            run.finish("incomplet", {})
            raise wt.PipelineError("panne")
        with mock.patch.dict(wt.BUILDERS, {"weekly": interrupted}):
            self.assertEqual(wt.main(self.due), 1)
        self.assertFalse(self.ed.path.exists())
        self.assertFalse(self.publisher.manifest_paths(self.ed)[0].exists())
        self.assertEqual(wt.main(self.due), 0)
        self.assertNotEqual(self.ed.path.read_text(), "incomplet")

    def test_unattested_commit_under_raw_refused(self):
        (self.root / "raw").mkdir()
        (self.root / "raw/foreign").write_text("privé")
        self.git("add", "raw")
        self.git("commit", "-m", "docs(weekly): ai-weekly 2026-11-23")
        self.assertEqual(wt.main(self.due), 1)
        self.assertFalse(self.on_origin("raw/foreign"))
        self.assertFalse(self.on_origin(self.rel))

    def test_tracked_residue_not_moved(self):
        self.ed.raw_dir.mkdir(parents=True)
        tracked = self.ed.raw_dir / "existing"
        tracked.write_text("local")
        self.git("add", "raw")
        self.assertEqual(wt.main(self.due), 1)
        self.assertEqual(tracked.read_text(), "local")
        self.assertFalse(self.on_origin(self.rel))

    def test_monthly_draft_uses_published_archives_only(self):
        self.assertEqual(wt.main(["due", "--today", "2027-03-01", "--no-push"]), 0)
        path = next(wt.RUNS.glob("monthly-*/raw/monthly/*/inputs.json"))
        self.assertEqual(json.loads(path.read_text())["weeklies"], [])
        self.assertEqual(wt.main(["due", "--today", "2027-03-01"]), 0)
        path = self.root / "raw/monthly/2027-03-01/inputs.json"
        self.assertEqual(json.loads(path.read_text())["weeklies"], ["2027-03-01_ai-weekly.md"])

    def test_registry_ignores_local_edits_and_drafts(self):
        later = wt.edition("weekly", dt.date(2026, 11, 30))
        self.assertEqual(wt.main(self.due + ["--no-push"]), 0)
        self.assertFalse(wt.rebuild(wt.RunContext(later, wt.compose())).history)
        self.assertEqual(wt.main(self.due), 0)
        published = wt.rebuild(wt.RunContext(later, wt.compose())).history
        self.assertEqual(len(published), 10)
        (self.ed.raw_dir / "events.json").write_text("contenu local")
        self.assertEqual(wt.rebuild(wt.RunContext(later, wt.compose())).history, published)
        self.assertFalse(wt.rebuild(wt.RunContext(self.ed, wt.compose())).history)

    def test_commit_bytes_are_checked_even_with_restored_worktree(self):
        with mock.patch.object(wt.Publisher, "publish", side_effect=wt.PipelineError("panne")):
            self.assertEqual(wt.main(self.due), 1)
        original = self.ed.path.read_bytes()
        self.ed.path.write_text("octets étrangers")
        self.git("add", "weekly", "raw")
        self.git("commit", "-m", "docs(weekly): ai-weekly 2026-11-23")
        self.ed.path.write_bytes(original)
        self.assertTrue(self.publisher.attested(self.ed))
        with self.assertRaisesRegex(wt.PipelineError, "ajout non attesté"):
            self.publisher.check_outgoing(self.git("rev-parse", "HEAD"))
        self.assertEqual(wt.main(self.due), 1)
        self.assertFalse(self.on_origin(self.rel))

    def test_executable_commit_refused_even_with_attested_bytes(self):
        with mock.patch.object(wt.Publisher, "publish", side_effect=wt.PipelineError("panne")):
            self.assertEqual(wt.main(self.due), 1)
        self.git("add", "weekly", "raw")
        self.git("update-index", "--chmod=+x", self.rel)
        self.git("commit", "-m", "docs(weekly): ai-weekly 2026-11-23")
        self.assertTrue(self.publisher.attested(self.ed))
        with self.assertRaisesRegex(wt.PipelineError, "ajout non attesté"):
            self.publisher.check_outgoing(self.git("rev-parse", "HEAD"))
        self.assertFalse(self.on_origin(self.rel))

    def test_symlink_parent_is_refused(self):
        other = self.root / "other"
        other.mkdir()
        (self.root / "raw").symlink_to(other)
        self.assertEqual(wt.main(self.due), 1)
        self.assertFalse(list(other.iterdir()))
        self.assertFalse(self.on_origin(self.rel))

    def test_local_commit_outside_editions_blocks_the_push(self):
        (self.root / "README.md").write_text("local\n")
        sh(self.root, "git", "add", "README.md")
        sh(self.root, "git", "commit", "-qm", "local")
        self.assertEqual(wt.main(["due", "--today", "2026-11-23"]), 1)
        self.assertFalse(self.on_origin("README.md"))
        self.assertFalse(self.on_origin("weekly/2026-11-23_ai-weekly.md"))


if __name__ == "__main__":
    unittest.main()
