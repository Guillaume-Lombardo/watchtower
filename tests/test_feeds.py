"""Flux officiels simulés, sans requête réseau."""
import datetime as dt
import io
import json
import subprocess
import sys
import tempfile
import unittest
from email.message import Message
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import watchtower as wt  # noqa: E402

feeds = wt.feeds
D = dt.date
URL = "https://openai.com/index/test"
ETAG = {"If-None-Match": '"abc"'}
TODAY = D(2026, 12, 22)


def item(day="2026-12-21", url=URL, title="Annonce"):
    return {"date": day, "title": title, "url": url}


def rss(*entries):
    return ("<rss><channel>" + "".join(
        f"<item><title>{title}</title><link>{link}</link><pubDate>{date}</pubDate>"
        "<description>Ne pas recopier</description></item>" for title, link, date in entries)
        + "</channel></rss>").encode()


class FeedTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.directory = Path(tmp.name)
        self.cache = self.directory / "rss-openai.json"
        patch = mock.patch.object(feeds, "FEEDS", {"OpenAI": feeds.FEEDS["OpenAI"]})
        patch.start()
        self.addCleanup(patch.stop)

    def collect(self, *rows, write=wt.write_atomic, status=200, today=TODAY):
        response = dict(status=status, items=rows, validators=ETAG)
        with mock.patch.object(feeds, "download", return_value=response) as download:
            result = feeds.collect(self.directory, today, "test", wt.log, wt.is_ai_related, write)
            self.validators = download.call_args.args[-1]
            return result

    def test_paris_midnight_and_bad_entries(self):
        day = "Mon, 21 Dec 2026 23:00:00 GMT"
        body = rss(("Hiver", URL, day), ("Été", URL, "Tue, 30 Jun 2026 22:00:00 GMT"),
                   ("A" * 200, URL, "Tue, 30 Jun 2026 21:59:59 GMT"),
                   ("Pas de fuseau", URL, "21 Dec 2026 23:00:00"), ("Date absente", URL, ""),
                   ("Adresse", "http://127.0.0.1/", day), ("Domaine", "https://openai.com.example/test", day),
                   ("Sortie", URL + "/../../other", day), ("Encodé", URL + "/%2e%2e/other", day),
                   ("Paramètre", URL + "?id=test", day), ("Contact a@example.com", URL, day))
        self.assertEqual(feeds.parse("OpenAI", body), [item("2026-12-22", title="Hiver"),
                         item("2026-07-01", title="Été"), item("2026-06-30", title="A" * 160)])
        with self.assertRaises(ValueError):
            feeds.parse("OpenAI", b'<!DOCTYPE rss [<!ENTITY x "test">]>' + body)
        with self.assertRaises(ValueError):
            feeds.parse("OpenAI", rss())

    def test_http_boundaries(self):
        with mock.patch.object(feeds.sources.socket, "getaddrinfo", return_value=[(0, 0, 0, "", ("10.0.0.1", 443))]), \
                mock.patch.object(feeds.sources.socket, "create_connection", side_effect=AssertionError):
            with self.assertRaises(ValueError):
                feeds.fetch("OpenAI", "test", {})
        with mock.patch.object(feeds.sources, "public_response") as request:
            response = request.return_value.__enter__.return_value
            response.headers = Message()
            response.headers["Content-Type"] = "application/rss+xml"
            response.headers["ETag"] = '"abc"'
            response.status = 302
            self.assertEqual(feeds.fetch("OpenAI", "test", ETAG), {"status": 302})
            request.assert_called_once()
            self.assertEqual(request.call_args.args[1]["If-None-Match"], '"abc"')
            response.read.assert_not_called()
            response.status = 200
            response.read.return_value = b"x" * (feeds.MAX_BYTES + 1)
            with self.assertRaises(ValueError):
                feeds.fetch("OpenAI", "test", {})
            response.read.assert_called_once_with(feeds.MAX_BYTES + 1)
            response.read.return_value = rss(("IA", URL, "Mon, 21 Dec 2026 23:00:00 GMT"))
            self.assertEqual(feeds.fetch("OpenAI", "test", {})["validators"], ETAG)

    def test_cache_first_observation_expiry_limits_and_replay(self):
        first = self.collect(item(), item(url=URL + "/"), item("2024-01-01", URL + "old"))
        self.assertEqual(len(first.items["OpenAI"]), 1)
        self.assertEqual(self.collect(status=304), first)
        self.assertEqual(self.validators, ETAG)
        self.assertEqual(self.collect(item(title="Réécriture"), today=D(2026, 12, 23)), first)
        self.assertEqual(self.collect(item("2026-12-24", URL + "future")), first)
        self.assertEqual(json.loads(self.cache.read_text())["validators"], {})
        self.assertTrue(self.collect(status=304).alerts)
        rows = [item(url=URL + str(i)) for i in range(feeds.MAX_ITEMS + 5)]
        snap = self.collect(*rows)
        self.assertEqual(len(snap.items["OpenAI"]), feeds.MAX_ITEMS)
        self.assertEqual(len(snap.select(D(2026, 12, 21), TODAY, TODAY)), feeds.MAX_LEADS)
        self.assertFalse(snap.select(D(2026, 12, 21), TODAY, D(2026, 12, 21)))

    def test_general_feed_filters_before_eviction_without_false_alert(self):
        prefix = "https://blog.github.com/changelog/"
        with mock.patch.object(feeds, "FEEDS", {"GitHub": (prefix + "feed/", prefix)}):
            self.collect(item("2026-01-03", prefix + "initial", "Copilot"))
            unrelated = [item(url=prefix + str(n), title="Notifications") for n in range(520)]
            snap = self.collect(*unrelated)
            self.assertFalse(snap.alerts)
            self.assertEqual([r["title"] for r in snap.items["GitHub"]], ["Copilot"])
            cache = json.loads((self.directory / "rss-github.json").read_text())
            self.assertEqual(cache["items"], snap.items["GitHub"])

    def test_pull_failure_still_refreshes_and_reports_feed_errors(self):
        errors = io.StringIO()
        reported = []
        with mock.patch.object(wt, "RUNS", self.directory), \
                mock.patch.object(wt.Repository, "pull_rebase", side_effect=wt.PipelineError("panne")), \
                mock.patch.object(feeds, "download", return_value={"error": "ParseError"}), \
                mock.patch("sys.stderr", errors), \
                mock.patch.object(wt.source_archive, "daily", side_effect=lambda *a: reported.append(errors.getvalue())), \
                mock.patch("sys.stdout", new_callable=io.StringIO) as log:
            self.assertEqual(wt.main(["due"]), 1)
            self.assertIn("Alerte flux RSS : OpenAI (ParseError)", log.getvalue())
            self.assertEqual(reported, ["ÉCHEC : panne\n"])

    def test_corruption_and_failure_keep_previous_cache(self):
        self.cache.write_text("{")
        self.assertTrue(self.collect(item()).alerts)
        before = self.cache.read_bytes()
        with mock.patch("os.replace", side_effect=OSError):
            self.assertTrue(self.collect(item(url=URL + "new")).alerts)
        self.assertEqual(self.cache.read_bytes(), before)
        self.assertEqual(list(self.directory.iterdir()), [self.cache])
        snapshot = self.collect(status=503)
        self.assertIn("HTTP 503", snapshot.alerts[0])
        self.assertEqual(snapshot.items["OpenAI"][0]["url"], URL)
        self.assertEqual(self.cache.read_bytes(), before)
        data = json.loads(before)
        data["validators"]["If-None-Match"] = "x\r\nCookie: y"
        self.cache.write_text(json.dumps(data))
        self.assertTrue(self.collect(item()).alerts)
        self.assertEqual(self.validators, {})

    def test_symlink_and_timeout_do_not_block_other_feeds(self):
        target = self.directory / "other"
        target.write_text("privé")
        self.cache.symlink_to(target)
        other = "https://pytorch.org/blog/"
        with mock.patch.dict(feeds.FEEDS, {"PyTorch": (other + "feed/", other)}), \
                mock.patch.object(subprocess, "run", side_effect=[subprocess.TimeoutExpired("test", 15),
                    subprocess.CompletedProcess([], 0, json.dumps(dict(status=200, validators={},
                                                items=[item(url=other + "news")])))]) as run:
            snap = feeds.collect(self.directory, TODAY, "test", wt.log, wt.is_ai_related, wt.write_atomic)
        self.assertEqual(run.call_args.kwargs["timeout"], 15)
        self.assertEqual(target.read_text(), "privé")
        self.assertEqual(len(snap.alerts), 2)
        self.assertEqual(len(snap.items["PyTorch"]), 1)

    def test_dry_run_and_no_push_leave_cache_alone(self):
        self.collect(item())
        before = self.cache.read_bytes()
        with mock.patch.object(wt, "RUNS", self.directory), \
                mock.patch.object(wt.Repository, "git", side_effect=AssertionError), \
                mock.patch.object(wt.Pipeline, "due_editions", return_value=[]), mock.patch.object(feeds, "download") as get, \
                mock.patch("sys.stdout", new_callable=io.StringIO) as log:
            self.assertEqual(wt.main(["due", "--dry-run"]), 0)
            get.assert_not_called()
            get.return_value = dict(status=200, validators={}, items=[item(url=URL + "new")])
            self.assertEqual(wt.main(["due", "--no-push"]), 0)
            get.assert_called_once()
            self.assertIn("RIEN À FAIRE", log.getvalue())
        self.assertEqual(self.cache.read_bytes(), before)
