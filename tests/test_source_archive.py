"""Relevés hors ligne et publications vers une origine Git jetable."""
import datetime as dt
import io
import json
import os
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest import mock

import test_publish
from test_pipeline import fake_pages, wt

archive = wt.source_archive
DAY = dt.date(2026, 11, 17)
URL = "https://openai.com/index/article"
DIGEST = wt.claims.digest(URL)


def snapshot(count=1):
    return wt.feeds.Snapshot({"OpenAI": [
        dict(title="Piste", date=str(DAY), seen=str(DAY), url=URL + (str(i) if i else ""))
        for i in range(count)]})


class ArchiveTests(unittest.TestCase):
    def setUp(self):
        self.runs = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.path = self.runs / "sources" / "archive.sqlite3"
        self.log = mock.Mock()

    def collect(self, days=0, read=fake_pages, leads=None):
        archive.daily(self.runs, DAY + dt.timedelta(days=days), leads or snapshot(), read, self.log)

    def query(self, sql):
        with closing(sqlite3.connect(self.path)) as db:
            return db.execute(sql).fetchall()

    def test_versions_disappearance_return_and_retention(self):
        self.collect()
        self.collect(read=mock.Mock(side_effect=AssertionError))
        self.collect(1)
        self.collect(2, lambda urls: {URL: dict(fake_pages(urls)[URL], excerpt="b" * 8000)})
        self.collect(3, lambda urls: {URL: dict(verdict="dead", status=404)})
        self.collect(4)
        rows = archive.history(self.runs, DIGEST)
        self.assertEqual(len(rows), 5)
        self.assertEqual(rows[0]["source"], "OpenAI")
        self.assertEqual(rows[0]["seen"], str(DAY))
        self.assertEqual(rows[2]["excerpt"], "b" * wt.sources.MAX_EXCERPT)
        self.assertEqual(rows[3]["status"], 404)
        self.assertIsNone(rows[3]["excerpt"])
        self.assertEqual(rows[0]["excerpt_sha256"], rows[4]["excerpt_sha256"])
        self.assertEqual(self.query("SELECT COUNT(*) FROM versions"), [(2,)])
        self.collect(366)
        self.assertEqual(len(archive.history(self.runs, DIGEST)), 5)
        self.collect(archive.RETENTION + 3)
        self.assertEqual(self.query("SELECT COUNT(*) FROM versions"), [(1,)])
        self.collect(archive.RETENTION + 5)
        for table in ("versions", "leads", "observations"):
            self.assertEqual(self.query(f"SELECT COUNT(*) FROM {table}"), [(0,)])

    def test_daily_bound_backlog_and_timeout(self):
        read = mock.Mock(side_effect=fake_pages)
        leads = snapshot(archive.DAILY_LIMIT + 2)
        leads.items["OpenAI"].append(dict(leads.items["OpenAI"][0], url="https://other.example/"))
        with self.assertRaises(TimeoutError):
            self.collect(read=mock.Mock(side_effect=TimeoutError), leads=leads)
        self.assertEqual(self.query("SELECT COUNT(*) FROM leads"), [(archive.DAILY_LIMIT + 2,)])
        self.collect(2, read, leads)
        self.collect(2, read, leads)
        self.collect(3, read, leads)
        self.collect(archive.WINDOW, read, leads)
        first, second = [call.args[0] for call in read.call_args_list]
        self.assertEqual(len(first), archive.DAILY_LIMIT)
        self.assertEqual(len(second - first), 2)
        self.assertTrue(all(wt.feeds.valid_link("OpenAI", url) for url in first | second))

    def test_same_day_changes_private_text_and_read_only_inspection(self):
        for text in ("un", "un", "deux", "un", "contact@example.com"):
            page = dict(verdict="ok", status=200, excerpt=text)
            archive.record(self.runs, DAY, "weekly/2026-11-23",
                           {URL: page, "https://x.com/unknown": page, "file:///bad": page})
        self.assertEqual(self.query("SELECT state FROM observations ORDER BY id"),
                         [("sans_date",)] * 3 + [("masqué",)])
        self.assertEqual(self.query("SELECT COUNT(*) FROM versions"), [(2,)])
        before = self.path.read_bytes()
        for arg in (URL, DIGEST):
            with mock.patch("sys.argv", ["inspect", arg]), mock.patch("sys.stdout", new_callable=io.StringIO) as out:
                self.assertEqual(archive.main(self.runs), 0)
                data = [json.loads(line) for line in out.getvalue().splitlines()]
                self.assertEqual(data[0]["url_sha256"], DIGEST)
                self.assertNotIn("excerpt", data[0])
        self.assertEqual(self.path.read_bytes(), before)

    def test_private_paths_and_unknown_databases(self):
        with self.assertRaises(FileNotFoundError):
            archive.history(self.runs, DIGEST)
        self.assertFalse(self.path.parent.exists())
        self.collect()
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)
        self.assertEqual(self.path.parent.stat().st_mode & 0o777, 0o700)
        target = self.runs / "saved"
        self.path.rename(target)
        self.path.symlink_to(target)
        with self.assertRaises(ValueError):
            self.collect(1)
        self.path.unlink()
        os.link(target, self.path)
        with self.assertRaises(ValueError):
            self.collect(1)
        target.unlink()
        journal = self.path.with_name(self.path.name + "-journal")
        journal.symlink_to(target)
        with self.assertRaises(ValueError):
            self.collect(1)
        journal.unlink()
        for invalid in ("PRAGMA user_version=9", "PRAGMA user_version=0"):
            self.query(invalid)
            before = self.path.read_bytes()
            with self.assertRaises(ValueError):
                self.collect(1)
            self.assertEqual(self.path.read_bytes(), before)
        self.path.write_bytes(b"")
        with self.assertRaises(ValueError):
            self.collect(1)
        self.assertEqual(self.path.read_bytes(), b"")

    def test_interrupted_transaction_does_not_replace_data(self):
        self.collect()
        with self.assertRaises(RuntimeError):
            with archive.private_store.database(self.runs, write=True) as db:
                db.execute("DELETE FROM observations")
                raise RuntimeError
        self.assertEqual(len(archive.history(self.runs, DIGEST)), 1)


class PublicationTests(test_publish.PublishCase):
    def setUp(self):
        super().setUp()
        self.out = self.enterContext(mock.patch("sys.stdout", new_callable=io.StringIO))
        self.enterContext(mock.patch.object(wt, "today_paris", return_value=DAY))
        self.enterContext(mock.patch.object(wt.feeds, "FEEDS", {
            "OpenAI": ("https://openai.com/news/rss.xml", "https://openai.com/index/")}))
        self.enterContext(mock.patch.object(wt.feeds, "collect", return_value=snapshot()))
        self.path = wt.RUNS / "sources" / "archive.sqlite3"

    def test_daily_without_edition_drafts_and_verified_publication(self):
        self.assertEqual(wt.main(["due", "--dry-run"]), 0)
        self.assertEqual(wt.main(self.due + ["--no-push"]), 0)
        self.assertFalse(self.path.parent.exists())
        with mock.patch.object(wt, "check_urls", return_value={
                URL: dict(verdict="ok", page_date=str(DAY), excerpt="texte témoin privé")}) as read:
            clock = mock.Mock(return_value=42.0)
            self.assertEqual(wt.main(["due"], clock=clock), 0)
            read.assert_called_once_with({URL}, budget=wt.Budget(6042, clock))
        before = self.path.read_bytes()
        self.assertEqual(wt.main(self.due + ["--dry-run"]), 0)
        self.assertEqual(wt.main(["weekly", "--date", "2026-11-23", "--no-push", "--force"]), 0)
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(wt.main(self.due), 0)
        audit = json.loads((self.ed.raw_dir / "claims.json").read_text())
        for proof in audit["sources"].values():
            row, = archive.history(wt.RUNS, proof["url_sha256"])
            self.assertEqual(row["excerpt_sha256"], proof["excerpt_sha256"])
            self.assertEqual((row["origin"], row["day"]), ("weekly/2026-11-23", str(DAY)))
        self.assertFalse(self.git("ls-tree", "origin/main", "--", "runs"))
        self.assertFalse(self.git("grep", "-F", "texte témoin privé", "origin/main", check=False))

    def test_archive_never_rescues_missing_evidence(self):
        with mock.patch.object(wt.transports.Clients, "structured", side_effect=wt.PipelineError("panne")):
            with self.assertRaisesRegex(wt.PipelineError, "panne"):
                wt.produce(self.ed, ["claude"], push=True, force=False)
        url = wt.claims.digest("https://news.example/2026-11-16/codex0")
        self.assertTrue(archive.history(wt.RUNS, url)[0]["excerpt"])
        with mock.patch.object(wt, "check_urls", side_effect=lambda urls, *, budget: {
                u: dict(verdict="unverifiable", page_date=None, status=None, url=u) for u in urls}):
            with self.assertRaisesRegex(wt.PipelineError, "cinq groupes"):
                wt.produce(self.ed, ["claude"], push=True, force=False)
        self.assertIsNone(archive.history(wt.RUNS, url)[-1]["excerpt"])
        self.assertFalse(self.publisher.on_remote(self.ed))
        self.assertEqual(wt.main(self.due), 0)
        self.assertTrue(self.publisher.on_remote(self.ed))

    def test_corruption_is_visible_and_does_not_block_publication(self):
        self.assertEqual(wt.main(["due"]), 0)
        self.path.write_bytes(b"archive illisible")
        self.assertEqual(wt.main(self.due), 0)
        self.assertIn("Alerte archive des sources", self.out.getvalue())
        self.assertIn("PUBLIÉ", self.out.getvalue())
        self.assertTrue(self.publisher.on_remote(self.ed))
        self.assertEqual(self.path.read_bytes(), b"archive illisible")
