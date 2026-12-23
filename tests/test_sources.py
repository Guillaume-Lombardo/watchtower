"""Formes HTML réduites des deux hebdos, avec du texte synthétique."""
import json
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import claims
import sources
import watchtower as wt

TEXT = "Le communiqué décrit le résultat observé pendant la semaine et en précise les limites."
URL = "https://openai.com/index/exemple/"


def check(html, url=URL):
    with patch.object(sources, "read_page", return_value=(200, html, url)) as read:
        result = wt.check_url(url)
        read.assert_called_once_with(url, wt.USER_AGENT)
        return result


class PublicationTests(unittest.TestCase):
    def test_header_before_headline_and_related_times(self):
        for heading in ('<div data-article-hero-copy-region="meta"><p class="text-meta text-primary-100">'
                        'December 9, 2026</p><a href="/news/">Rubrique</a></div>',
                        '<p class="mb-6 text-meta text-primary-60">December 9, 2026</p>'):
            page = check(f'<main><article>{heading}<h1>Titre</h1><p>{TEXT}</p>'
                         '<p>Updated December 16, 2026</p>'
                         '<a href="/other"><time dateTime="2026-12-17">Voisin</time></a></article></main>')
            self.assertEqual(page["page_date"], "2026-12-09")
            for start, end, expected in (("07", "13", "lisible"), ("14", "20", "hors_période")):
                info = claims.page_info(URL, "fait", page, "2026-12-" + start, "2026-12-" + end)
                self.assertEqual(info["state"], expected)

    def test_published_label_on_safety_report(self):
        html = (f'<main><p class="text-meta">Published December 18, 2026</p><h1>Rapport</h1>'
                f'<article><p>{TEXT}</p></article></main>')
        url = "https://deploymentsafety.openai.com/exemple"
        self.assertEqual(check(html, url)["page_date"], "2026-12-18")
        self.assertIsNone(check(html.replace("Published", "Updated"), url)["page_date"])

    def test_no_inference_from_calendar_links_or_unrelated_hosts(self):
        header = '<p class="text-meta">December 9, 2026</p>'
        article = f'<article>{header}<h1>Titre</h1><p>{TEXT}</p></article>'
        self.assertIsNone(check(article, "https://other.example/2026/12/09")["page_date"])
        for near in (f'<a href="/next">{header}</a>', '<p class="text-meta">February 30, 2026</p>',
                     '<p class="text-meta"><span>Updated</span>December 9, 2026</p>',
                     '<meta name="date" content="2026-12-09">', '<meta itemprop="dateModified" content="2026-12-09">',
                     '<time datetime="2026-12-09">Conférence</time>',
                     '<div itemtype="https://schema.org/Event"><time itemprop="datePublished" '
                     'datetime="2026-12-09"></time></div>',
                     '<aside><meta itemprop="datePublished" content="2026-12-09"></aside>',
                     '<script>{"datePublished":"2026-12-09"}</script>'):
            with self.subTest(near=near):
                self.assertIsNone(check(article.replace(header, near + "<h1>Titre</h1>" + header))["page_date"])

    def test_publication_time_and_paris_midnight(self):
        for stamp, day in (("2026-12-13T23:30:00Z", "2026-12-14"), ("2026-07-01T22:15+0000", "2026-07-02"),
                           ("2026-12-07T01:00+09:00", "2026-12-06"), ("2026/12/09", "2026-12-09"),
                           ("2026-12-09T25:00Z", None), ("2026-12-09T00:00+01:60", None)):
            time = f'<time datetime="{stamp}" itemprop="datePublished"></time>'
            with self.subTest(stamp=stamp):
                self.assertEqual(check(f"<article>{time}<p>{TEXT}</p></article>")["page_date"], day)
                self.assertEqual(check(f"<meta name=pub_date content='{stamp}'>")["page_date"], day)

    def test_main_heading_outside_article(self):
        html = ('<main><h1>Résultats</h1><article><div itemprop="datePublished">'
                '<div><time datetime="2026-12-09"></time></div></div>'
                f'<div itemprop="articleBody"><div>{TEXT}</div><div>Suite.</div></div></article>'
                '<article><time datetime="2026-12-18" itemprop="datePublished"></time>'
                f'<p>Voisin {TEXT}</p></article></main>')
        page = check(html)
        self.assertEqual(page["page_date"], "2026-12-09")
        self.assertEqual(page["excerpt"], TEXT + " Suite.")

    def test_neighboring_story_cannot_date_the_main_heading(self):
        card = f'<h3>Voisin</h3><time itemprop="datePublished" datetime="2026-12-17"></time><p>{TEXT}</p>'
        for story in (f'<article>{card}</article>',
                      f'<div itemscope itemtype="https://schema.org/BlogPosting">{card}</div>'):
            for body in (f'<p>{TEXT}</p>', '<div>Corps bref</div>'):
                with self.subTest(story=story, body=body):
                    page = check(f'<main><h1>Titre</h1>{body}{story}</main>')
                    self.assertIsNone(page["page_date"])
                    self.assertNotIn("Voisin", page["excerpt"])

    def test_typed_wrapper_keeps_its_own_article_body(self):
        meta = '<meta itemprop="datePublished" content="2026-12-09">'
        for body in (f'<h1>Titre</h1>{meta}<article itemprop="articleBody"><p>{TEXT}</p></article>',
                     f'{meta}<article><h1>Titre</h1><p>{TEXT}</p></article>'):
            page = check(f'<main><div itemscope itemtype="https://schema.org/NewsArticle">{body}</div></main>')
            self.assertIn(TEXT, page["excerpt"])
            self.assertEqual(page["page_date"], "2026-12-09")

    def test_single_dated_body_below_heading(self):
        html = ('<head><meta property="article:published_time" content="2026-12-09"></head>'
                '<main><h1>Titre</h1><article><time itemprop="datePublished" datetime="2026-12-09"></time>'
                f'<p>{TEXT}</p></article></main>')
        self.assertEqual(check(html)["excerpt"], TEXT)
        for heading in ("<h3>Voisin</h3>", '<a href="/next"><h3>Voisin</h3></a>'):
            self.assertFalse(check(html.replace("<article>", "<article>" + heading))["excerpt"])
        self.assertFalse(check(html.replace('datetime="2026-12-09"', 'datetime="2026-12-10"'))["excerpt"])

    def test_dated_article_with_unmarked_neighbor(self):
        html = ('<main><article><time itemprop="datePublished" datetime="2026-12-09"></time>'
                f'<div>Corps bref</div><article><h3>Voisin</h3><p>{TEXT}</p></article></article></main>')
        self.assertEqual(check(html)["excerpt"], "")

    def test_article_identified_by_its_page(self):
        html = (f'<h1>Titre</h1><div itemscope itemtype="https://schema.org/NewsArticle">'
                f'<link itemprop="mainEntityOfPage url" href="{URL}">'
                f'<meta itemprop="datePublished" content="2026-12-09"><p>{TEXT}</p></div>')
        self.assertEqual(check(html)["page_date"], "2026-12-09")
        self.assertIsNone(check(html, URL + "autre")["page_date"])

    def test_structured_data_ignores_nested_or_foreign_articles(self):
        def read(nodes):
            return check(f'<script type="application/ld+json">{json.dumps({"@graph": nodes})}</script>')["page_date"]

        article = {"@type": "NewsArticle", "url": URL, "datePublished": "2026-12-09"}
        for other in ({"@type": "Event", "datePublished": "2026-12-10"},
                      {"@type": "ItemList", "itemListElement": [article]},
                      {**article, "url": URL + "other"}, {"@type": "Article", "dateModified": "2026-12-15"}):
            self.assertIsNone(read([other]))
            self.assertEqual(read([other, article]), "2026-12-09")
        self.assertIsNone(read([article, {**article, "datePublished": "2026-12-10"}]))
        self.assertIsNone(check('<meta name="pubdate" content="2026-12-10">'
                                '<meta name="datePublished" content="2026-12-09">')["page_date"])


class ExcerptTests(unittest.TestCase):
    def test_main_before_cards_and_no_hidden_text(self):
        html = (f'<main><h1>Titre</h1><p>{TEXT}</p><aside><p>{TEXT}</p></aside><p hidden>{TEXT}</p>'
                f'<article><a href="/next"><div><p>{TEXT * 4}</p></div></a></article></main>')
        self.assertEqual(sources.excerpt(html), "Titre " + TEXT)

    def test_nested_wrapper_and_related_story(self):
        html = (f'<main><article><article><h1>Titre</h1><p>{TEXT}</p>'
                f'<article><time itemprop="datePublished" datetime="2026-12-10"></time>'
                f'<p>Autre {TEXT}</p></article></article></article></main>')
        self.assertEqual(sources.extract(html), ("Titre " + TEXT, None))

    def test_empty_truncated_or_malformed_pages(self):
        for html in (f'<head><meta name="description" content="{TEXT}"><style>{TEXT}',
                     f'<main><div aria-hidden="true"><p>{TEXT}</p></div></main>',
                     f'<main><script>{TEXT}</script></main>', '<p>' + 'a' * 79 + '</p>',
                     '<div>' * 300 + f'<p>{TEXT}</p>'):
            self.assertEqual(sources.excerpt(html), "")
        self.assertEqual(sources.excerpt(f'<article><div itemprop="articleBody">{TEXT * 100}'),
                         (TEXT * 100)[:sources.MAX_EXCERPT])
