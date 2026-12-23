"""Redirections des pages d'articles, sans accès réseau."""
from email.message import Message
from http.client import HTTPResponse
from pathlib import Path
import sys
import unittest
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import links
import sources

URL = "https://openai.com/index/article"
DEEP = "https://deepmind.google/blog/article/"
BLOG = "https://blog.google/innovation-and-ai/article/"


def reply(status, *locations):
    response = MagicMock(spec=HTTPResponse)
    response.__enter__.return_value = response
    response.status = status
    response.headers = Message()
    for location in locations:
        response.headers["Location"] = location
    response.headers["Content-Type"] = "text/html"
    response.read.return_value = b"<article>Test</article>"
    return response


class RedirectTests(unittest.TestCase):
    def setUp(self):
        self.resolve = self.enterContext(patch.object(sources.socket, "getaddrinfo"))
        self.resolve.return_value = [(0, 0, 0, "", ("8.8.8.8", 443))]
        self.connect = self.enterContext(patch.object(sources.http.client, "HTTPSConnection"))
        self.socket = self.enterContext(patch.object(sources.socket, "create_connection"))

    def test_relative_and_absolute_redirects_close_each_response(self):
        for status in (301, 302, 303, 307, 308):
            with self.subTest(status=status):
                first = reply(status, "article/")
                second = reply(301, URL + "/final")
                final = reply(200)
                conn = self.connect.return_value
                conn.getresponse.side_effect = [first, second, final]
                conn.reset_mock()
                self.assertEqual(sources.read_page(URL, "test"), (200, "<article>Test</article>", URL + "/final"))
                self.assertEqual([c.args[1] for c in conn.request.call_args_list],
                                 ["/index/article", "/index/article/", "/index/article/final"])
                self.assertEqual(conn.close.call_count, 3)
                first.read.assert_not_called()
                second.read.assert_not_called()
                final.read.assert_called_once_with(600_000)

    def test_deepmind_uses_final_url_for_date_but_keeps_original_reference(self):
        final = reply(200)
        final.read.return_value = (f'<script type="application/ld+json">{{"@type":"Article","url":"{BLOG}",'
                                   '"datePublished":"2026-12-10"}</script><article>Test</article>').encode()
        self.connect.return_value.getresponse.side_effect = [
            reply(302, BLOG + "?utm_source=dm&utm_medium=rss&utm_campaign=launch&utm_content="), final]
        page = links.check_url(DEEP)
        self.assertEqual((page["url"], page["page_date"]), (DEEP, "2026-12-10"))
        self.assertEqual([c.args[0] for c in self.connect.call_args_list], ["deepmind.google", "blog.google"])
        self.assertEqual(self.connect.return_value.request.call_args.args[1], "/innovation-and-ai/article/")
        self.connect.return_value._create_connection(("blog.google", 443), 10)
        self.socket.assert_called_once_with(("8.8.8.8", 443), 10)

    def test_revalidate_dns_on_same_host(self):
        self.resolve.side_effect = [[(0, 0, 0, "", (ip, 443))] for ip in ("8.8.8.8", "127.0.0.1")]
        self.connect.return_value.getresponse.return_value = reply(308, "/index/article/")
        self.assertEqual(links.check_url(URL)["verdict"], "dead")
        self.connect.assert_called_once()
        self.socket.assert_not_called()

    def test_reject_unsafe_ambiguous_or_unrelated_targets(self):
        for start, target in [
            (URL, "http://openai.com/index/"), (URL, "//other.example/a"), (URL, "https://user@openai.com/"),
            (URL, "/a?token=secret"), (URL, "/a\nb"), (URL, "https://[::1]/"), (URL, "/a\\b"),
            (URL, "https://openai.com:443/a"), (URL, "///other.example/"),
            (URL, "https:/article"), (URL, "https:///article"), (URL, "https:article"),
            (URL, "/"), (URL, "https://openai.com"), (BLOG, "/other/"), (BLOG, BLOG + "../other"),
            (URL, BLOG), (DEEP, BLOG + "../other"), (DEEP, BLOG + "%2e%2e/other"),
            (DEEP, "https://blog.google/innovation-and-ai/../other"), (DEEP, BLOG + "?utm_content=x&id=3"), (DEEP, "https://blog.google/other/"),
            (DEEP, "https://blog.google.example/innovation-and-ai/"), ("https://x.com/i/trending/1", "/other"),
        ]:
            with self.subTest(start=start, target=target):
                self.assertIsNone(sources.redirect_target(start, target))
        for response in (reply(302), reply(301, "/a", "/b"), reply(305, "/a")):
            self.connect.reset_mock()
            self.connect.return_value.getresponse.return_value = response
            self.assertEqual(links.check_url(URL)["verdict"], "unverifiable")
            self.connect.assert_called_once()
            response.read.assert_not_called()

    def test_cycle_and_hop_limit(self):
        for paths in (["#top"], ["/b", URL], ["/b", "/c", "/d", "/e"]):
            self.connect.reset_mock()
            self.connect.return_value.getresponse.side_effect = [reply(302, p) for p in paths]
            self.assertEqual(links.check_url(URL)["verdict"], "unverifiable")
            self.assertEqual(self.connect.call_count, len(paths))
