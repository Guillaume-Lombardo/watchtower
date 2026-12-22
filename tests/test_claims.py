"""Contrôle contradictoire hors ligne et limites de publication."""
import datetime as dt
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import watchtower as wt  # noqa: E402
from watchtower import claims, sources  # noqa: E402

DAY = "2026-12-15"
TEXT = "Le laboratoire publie une étude portant sur 42 cas."
URL = "https://labo.example/etude"


def source(group="G", url=URL, role="source"):
    return dict(group=group, role=role, origin="new", url=url, hint="étude")


def page(text=TEXT):
    return dict(excerpt=text, verdict="ok", page_date=DAY)


class ClaimsTests(unittest.TestCase):
    def setUp(self):
        self.rows = [source(), source(url="https://presse.example/test"), source("Autre")]
        self.pages = {URL: page(), self.rows[1]["url"]: page("Un test distinct confirme 42 cas.")}
        self.pool = claims.catalogue(self.rows, self.pages, DAY, DAY)
        self.row = dict(text=TEXT, kind="fait", section="Recherche", group="G", refs=["P1"])

    def parse(self, edition="weekly", **kwargs):
        return claims.parse_draft({"claims": [{**self.row, **kwargs}]}, edition, self.pool, wt.EMOJI)

    def verify(self, verdict="appuyé", quote=TEXT, sensitive=False, second=False, **kwargs):
        draft = self.parse(refs=["P1", "P2"] if second else ["P1"], **kwargs)
        proofs = [dict(ref="P1", role="primaire", quote=quote)]
        if second:
            proofs.append(dict(ref="P2", role="indépendante", quote=self.pool["P2"]["excerpt"]))
        decision = dict(id="A1", verdict=verdict, sensitive=sensitive, proofs=proofs)
        return claims.decisions(draft, {"decisions": [decision]}, self.pool)[0]["verdict"]

    def test_strict_reference_and_plain_text(self):
        for refs in ([], ["P3"], ["P999"], ["P1", "P1"]):
            with self.subTest(refs=refs), self.assertRaises(ValueError):
                self.parse(refs=refs)
        for text in ("[lien](https://autre.example/)", "https://autre.example", "<b>étranger</b>",
                     "texte\n- autre", "source /home/test/secret", "version 🚀", "source www.site.fr"):
            with self.subTest(text=text), self.assertRaises(ValueError):
                self.parse(text=text)
        with self.assertRaises(ValueError):
            self.parse(section="Un autre fait")
        with self.assertRaises(ValueError):
            self.parse(extra="affirmation libre")

    def test_unavailable_undated_empty_outside_and_x(self):
        for expected, changes in (("indisponible", dict(verdict="unverifiable")),
                                  ("sans_date", dict(page_date=None)), ("vide", dict(excerpt="")),
                                  ("hors_période", dict(page_date="2026-12-16"))):
            self.pool = claims.catalogue(self.rows, {URL: {**page(), **changes}}, DAY, DAY)
            self.assertEqual(self.pool["P1"]["state"], expected)
            with self.assertRaises(ValueError):
                self.parse()
        url = "https://x.com/i/trending/123456789"
        self.pool = claims.catalogue([source(url=url)], {url: page()}, DAY, DAY)
        with self.assertRaises(ValueError):
            self.parse()

    def test_announcement_rumour_and_perception(self):
        for role in ("annonce", "rumeur", "perception"):
            self.pool = claims.catalogue([source(role=role)], self.pages, DAY, DAY)
            with self.assertRaises(ValueError):
                self.parse()
            with self.assertRaises(ValueError):
                self.parse("yearly", section="Impact constaté", kind="impact")
            if role == "annonce":
                self.assertTrue(self.parse(kind="annonce"))

    def test_exact_quote_numbers_and_contradiction(self):
        self.assertEqual(self.verify(), "appuyé")
        self.assertEqual(self.verify(text=TEXT + " Autre fait."), "plusieurs_phrases")
        for verdict in ("contredit", "insuffisant", "rumeur", "hors_période"):
            self.assertEqual(self.verify(verdict), verdict)
        for value in ("43", "4", "42 %", "42,5"):
            self.assertEqual(self.verify(text=TEXT.replace("42", value)), "chiffre_absent")
        self.assertEqual(self.verify(quote="Un passage inventé sur 42 cas."), "passage_introuvable")
        with self.assertRaises(ValueError):
            claims.decisions(self.parse(), {"decisions": []}, self.pool)

    def test_sensitive_requires_different_sources_and_independent_confirmation(self):
        self.assertEqual(self.verify(sensitive=True), "corroboration_absente")
        self.assertEqual(self.verify(sensitive=True, second=True), "appuyé")
        self.pool["P2"]["host"] = self.pool["P1"]["host"]
        self.assertEqual(self.verify(sensitive=True, second=True), "corroboration_absente")

    def test_repeated_single_link_or_year_without_impact_is_insufficient(self):
        draft = [dict(self.parse()[0], id=str(i), group=str(i)) for i in range(5)]
        audit = [dict(id=str(i), verdict="appuyé") for i in range(5)]
        with self.assertRaisesRegex(ValueError, "insuffisant"):
            claims.render_verified("weekly", draft, audit, self.pool)
        for i, row in enumerate(draft):
            self.pool[str(i)] = dict(self.pool["P1"], url=URL + str(i))
            row.update(section="L'année en bref", refs=[str(i)])
        with self.assertRaisesRegex(ValueError, "insuffisant"):
            claims.render_verified("yearly", draft, audit, self.pool)

    def test_check_sees_other_pages_and_never_uses_research_summary_as_evidence(self):
        with tempfile.TemporaryDirectory() as work:
            ed = wt.Edition("weekly", dt.date(2026, 12, 21), Path(work))
            rows = self.rows[:2] + [source(str(i), URL + str(i)) for i in range(4)]
            pages = {r["url"]: page() for r in rows}
            pages[self.rows[1]["url"]] = page("Démenti publié après vérification.")
            rows[0]["hint"] = "suggestion trompeuse"

            def runner(prompt, directory, label, schema, search):
                self.assertFalse(search)
                if label == "synthesis":
                    return json.dumps({"claims": [self.row]})
                self.assertIn("Démenti publié", prompt)
                self.assertNotIn("suggestion trompeuse", prompt)
                return json.dumps({"decisions": [dict(id="A1", verdict="contredit", sensitive=False, proofs=[])]})
            with mock.patch.object(claims, "candidates", return_value=rows), \
                    mock.patch.object(wt, "check_urls", return_value=pages), \
                    mock.patch.dict(wt.RUNNERS, {"claude": runner}), self.assertRaisesRegex(wt.PipelineError, "contredit"):
                wt.synthesize(ed, Path(work), [], [])
            trace = (ed.raw_dir / "claims.json").read_text()
            self.assertNotIn(TEXT, trace)
            self.assertNotIn("Démenti publié", trace)
            self.assertIn("contredit", trace)

    def test_verifier_command_has_no_tools(self):
        with tempfile.TemporaryDirectory() as work, mock.patch.object(
                subprocess, "run", return_value=subprocess.CompletedProcess([], 0, '{"structured_output":{}}')) as run:
            wt.run_claude("message", Path(work), "verification", wt.SCHEMAS / "verification.schema.json", False)
            args = run.call_args.args[0]
            self.assertEqual(args[args.index("--tools") + 1], "")
            for option in ("--strict-mcp-config", "--restricted", "--safe-mode", "--no-session-persistence"):
                self.assertIn(option, args)


class FetchTests(unittest.TestCase):
    def test_html_script_only_and_excerpt_limit(self):
        self.assertFalse(sources.excerpt("<script>" + TEXT * 10 + "</script>"))
        body = f"<nav><p>secret</p></nav><article><p>{TEXT * 100}</p></article>"
        self.assertEqual(sources.excerpt(body), (TEXT * 100)[:sources.MAX_EXCERPT])

    def test_private_addresses_and_redirects_do_not_connect(self):
        for url in ("http://127.0.0.1/a", "file:///etc/hosts", "https://user@site.example/path",
                    "https://site.example/path?token=test", "https://site.example/)[x](fake"):
            self.assertFalse(sources.public_url(url))
        with mock.patch.object(sources.socket, "getaddrinfo", return_value=[(0, 0, 0, "", ("10.0.0.1", 443))]), \
                mock.patch.object(sources.socket, "create_connection", side_effect=AssertionError):
            self.assertEqual(wt.check_url(URL)["verdict"], "dead")
        with mock.patch.object(sources, "read_page", return_value=(302, "")) as read:
            self.assertEqual(wt.check_url(URL)["verdict"], "unverifiable")
            read.assert_called_once()
