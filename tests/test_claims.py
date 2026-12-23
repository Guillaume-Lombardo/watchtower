"""Contrôle contradictoire hors ligne et limites de publication."""
import datetime as dt
import json
import subprocess
import sys
import tempfile
import unittest
from collections import Counter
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


def page(text=TEXT) -> wt.Page:
    return {"excerpt": text, "verdict": "ok", "page_date": DAY}


def event(index, day=DAY, size=1, importance=3) -> wt.Event:
    urls = [f"{URL}/{index}/{j}" for j in range(size)]
    item: wt.Item = {"date": day, "kind": "fait", "title": "Étude", "url": urls[0], "other_urls": urls[1:],
                     "observations": [], "importance": importance, "source": "Labo", "found_by": ["test"],
                     "link_check": "ok", "x_buzz": "inconnu", "x_buzz_notes": "", "summary": "", "category": "usages"}
    return {"items": [item], "event_id": f"E-{index:03}", "edition": "weekly", "published": day,
            "conflicts": {}, "status": "new", "previous": None, "providers": ["test"],
            "primary_source_count": 1, "independence": "unknown"}


class ClaimsTests(unittest.TestCase):
    def setUp(self):
        self.rows = [source(), source(url="https://presse.example/test"), source("Autre")]
        self.pages = {URL: page(), self.rows[1]["url"]: page("Un test distinct confirme 42 cas.")}
        self.pool = claims.catalogue(self.rows, self.pages, DAY, DAY)
        self.row = dict(text=TEXT, kind="fait", section="En bref", group="G", refs=["P1"])

    def parse(self, edition="weekly", **kwargs):
        return claims.parse_draft({"claims": [{**self.row, **kwargs}]}, edition, self.pool, wt.EMOJI)

    def verify(self, verdict="appuyé", quote=TEXT, sensitive=False, second=False, **kwargs):
        draft = self.parse(refs=["P1", "P2"] if second else ["P1"], **kwargs)
        proofs = [dict(ref="P1", role="primaire", quote=quote)]
        if second:
            proofs.append(dict(ref="P2", role="indépendante", quote=self.pool["P2"]["excerpt"]))
        decision = dict(id="A1", verdict=verdict, sensitive=sensitive, proofs=proofs)
        return claims.decisions(draft, {"decisions": [decision]}, self.pool)[0]["verdict"]

    def test_group_uses_most_cautious_role_and_unique_articles(self):
        ed = wt.edition("weekly", dt.date(2026, 12, 21))
        group = event(1)
        item = group["items"][0]
        item["url"] = URL
        observation = wt.memory.observation({"kind": "rumeur"}, "test", URL + "/details", [])
        group["items"].append({**item, "url": URL + "/details", "other_urls": [URL + "#suite"],
                               "observations": [observation]})
        self.assertEqual(claims.candidates(ed, [group], []), [])
        observation["kind"] = "annonce"
        self.assertEqual([r["role"] for r in claims.candidates(ed, [group], [])], ["annonce", "annonce"])

    def test_exclude_before_deduplication_and_cap(self):
        ed = wt.edition("monthly", dt.date(2027, 1, 1))
        first = event(1, importance=5)
        first["items"][0].update(url=URL + "?utm_source=test", other_urls=[
            "https://mobile.twitter.com/test", "https://x.com/test", "https://t.co/test",
            URL + "/empty", URL + "/undated", URL + "/old", URL + "/dead", URL, URL + "#suite"])
        pages: dict[str, wt.Page] = {
            URL + "/empty": page(""), URL + "/undated": {**page(), "page_date": None},
            URL + "/old": {**page(), "page_date": "2026-11-30"},
            URL + "/dead": {**page(), "verdict": "unverifiable"}}
        excluded = Counter()
        with mock.patch.object(claims, "MAX_PAGES", 2):
            rows = claims.candidates(ed, [first, event(2)], [], excluded, pages=pages)
        self.assertEqual(excluded, {"signal_X": 3, "adresse_refusée": 1, "vide": 1, "sans_date": 1,
                                    "hors_période": 1, "indisponible": 1})
        self.assertEqual([r["url"] for r in rows], [URL, URL + "/2/0"])
        pool = claims.catalogue(rows, {URL: page()}, DAY, DAY)
        self.assertEqual([r["state"] for r in pool.values()], ["lisible", "indisponible"])

    def test_skip_whole_groups_and_fill_remaining_places(self):
        ed = wt.edition("yearly", dt.date(2026, 12, 20))

        def topic(rank, size):
            return dict(group=f"I{rank}", topic="Sujet", evidence=[
                dict(role="impact", date=DAY, url=f"{URL}/impact/{rank}/{j}") for j in range(size)])

        topics = [topic(i, 7) for i in range(1, 18)] + [topic(18, 2), topic(19, 1)]
        topics[-1]["evidence"].insert(0, dict(role="perception", date=DAY, url="https://x.com/test"))
        events = [event(0, size=61), *[event(i, size=2) for i in range(1, 20)],
                  event(20, size=3), event(21, size=2)]
        excluded = Counter()
        rows = claims.candidates(ed, events, topics, excluded)
        self.assertEqual(excluded, {"signal_X": 1, "hors_plafond": 66})
        self.assertEqual(len(rows), 160)
        self.assertEqual([r["group"] for r in rows[:120]], [f"I{i}" for i in range(1, 18) for _ in range(7)] + ["I19"])
        self.assertEqual(rows[119]["role"], "impact")
        self.assertEqual([r["group"].split("/")[0] for r in rows[120:]],
                         [e["event_id"] for e in events[1:20] + events[-1:] for _ in range(2)])
        self.assertEqual(len(claims.candidates(ed, [], topics)), 122)

    def test_rotate_periods_only_between_equal_priorities(self):
        for kind, published, late in (("monthly", dt.date(2027, 1, 1), DAY),
                                      ("yearly", dt.date(2026, 12, 20), "2026-01-02")):
            ed = wt.edition(kind, published)
            events = [event(i, "2026-12-01") for i in range(5)] + [event(5, late), event(6, late, importance=4)]
            events[3]["items"].append(event(7, "2025-12-01", importance=5)["items"][0])
            with self.subTest(kind=kind), mock.patch.object(claims, "MAX_PAGES", 3):
                rows = claims.candidates(ed, events, [])
                self.assertEqual(rows, claims.candidates(ed, events[::-1], []))
                self.assertEqual(rows[0]["url"], URL + "/6/0")
                self.assertEqual({r["url"] for r in rows[1:]}, {URL + "/0/0", URL + "/5/0"})

    def test_impact_timeline_rotates_months_before_chronological_rendering(self):
        rows = [dict(event_id=str(i), published=DAY, date=day, status="new", url=URL, importance=3)
                for day in ("2026-01-02", DAY) for i in range(240)]
        rows.extend([dict(rows[0], status="repeat", importance=5), dict(rows[0], date="2026-06-02", importance=4)])
        selected = wt.impact_timeline(rows)
        self.assertEqual(selected, wt.impact_timeline(rows[::-1]))
        self.assertEqual(len(rows), 482)
        self.assertEqual([r["date"] for r in selected], ["2026-01-02"] * 120 + ["2026-06-02"] + [DAY] * 119)
        self.assertFalse(any(r["status"] == "repeat" for r in selected))

    def test_impact_canonical_date_and_duplicate_url(self):
        ed = wt.edition("yearly", dt.date(2026, 12, 20))
        evidence = dict(url=f" {URL} ", date="15/12/2026", role="impact")
        data = {"a": {"topics": [{"topic": "Effet", "evidence": [evidence, evidence]}]}}
        topics, _, _ = wt.links.validate_impact(data, ed.start, ed.end, read=lambda urls: self.pages)
        row, = claims.candidates(ed, [], topics)
        self.assertEqual((row["url"], row["role"]), (URL, "impact"))

    def test_yearly_cap_is_independent_of_provider_order(self):
        ed = wt.edition("yearly", dt.date(2026, 12, 20))
        pages = {}

        def topic(provider, index, hosts):
            evidence = []
            for host in hosts:
                url = f"https://{host}.example/{provider}/{index}"
                pages[url] = page(f"Résultats de l'étude de {host}.")
                evidence.append(dict(url=url, date=DAY, role="impact"))
            return dict(topic=f"Étude {index}", evidence=evidence)

        # 122 liens pour 120 places, avec des sujets homonymes et une preuve illisible.
        results = {"a": {"topics": [topic("a", i, ["labo", "presse"]) for i in range(30)]},
                   "b": {"topics": [topic("b", i, ["institut", "journal"]) for i in range(31)]}}
        pages["https://presse.example/a/29"]["verdict"] = "unverifiable"
        archive = event(1)
        archive["items"][0].update(title="Archive", url=URL)

        def select(data):
            topics, _, _ = wt.links.validate_impact(data, ed.start, ed.end, read=lambda urls: pages)
            rows = claims.candidates(ed, [archive], topics)
            for row in rows:
                if row["origin"] == "impact":
                    topic = topics[int(row["group"][1:]) - 1]
                    self.assertIn(row["url"], [ev["url"] for ev in topic["evidence"]])
                    self.assertEqual((row["group"], row["hint"]), (topic["group"], topic["topic"]))
            return claims.catalogue(rows, pages, DAY, DAY)

        pool = select(results)
        self.assertEqual(len(pool), 121)
        reverse = select(dict(reversed(results.items())))
        self.assertEqual(pool, reverse)
        groups = {}
        for row in pool.values():
            if row["role"] == "impact" and row["state"] == "lisible":
                groups.setdefault(row["group"], set()).add(row["url"].split("/", 3)[-1])
        self.assertEqual(len(groups), 60)
        self.assertTrue(all(len(paths) == 1 for paths in groups.values()))

    def test_thousands_not_partial_matches_and_initials(self):
        for text in ("12 000", "12,000", "12\u00a0000", "12\u202f000", "12000"):
            self.assertEqual(claims.numbers(text), {"12000"})
        self.assertEqual(claims.numbers("0,123 % et 12,5"), {"0.123%", "12.5"})
        for name in ("U.S. Department", "Dr. Martin", "M. Martin", "J.P. Morgan", "A vs. B"):
            self.assertEqual(self.verify(text=f"{name} publie une étude."), "appuyé")

    def test_signed_numbers_in_approved_proofs(self):
        for claim, evidence, expected in (
                ("+1 %", "−1 %", "chiffre_absent"), ("−1 %", "+1 %", "chiffre_absent"),
                ("T2 +1 %", "T2 -1 %", "chiffre_absent"),
                ("1,5 %", "- 1.5%", "chiffre_absent"), ("- 1,5 %", "1.5%", "chiffre_absent"),
                ("-1,5 %", "−\u202f1.5 %", "appuyé"), ("+1 %", "1%", "appuyé"),
                ("−12 000", "-12,000", "appuyé"), ("12 000", "−12,000", "chiffre_absent")):
            with self.subTest(claim=claim, evidence=evidence):
                quote = f"La variation atteint {evidence}."
                self.pool["P1"]["excerpt"] = quote
                self.assertEqual(self.verify(text=f"La variation atteint {claim}.", quote=quote), expected)

    def test_hyphens_in_dates_ranges_and_versions(self):
        self.assertEqual(claims.numbers("2026-12-15 et GPT-5.2"), {"2026", "12", "15", "5.2"})
        for interval in ("10-20 %", "10 - 20 %", "10–20 %"):
            self.assertEqual(claims.numbers(interval), {"10", "20%"})
        self.assertEqual(claims.numbers("10 % - 20 %"), {"10%", "20%"})

    def test_private_data_and_french_text(self):
        for prefix in ("sk-ant-api03-", "sk-ant-oat01-", "sk-proj-", "github_pat_", "glpat-"):
            self.assertTrue(claims.PRIVATE.search(prefix + "z" * 24))
        with tempfile.TemporaryDirectory() as work:
            ed = wt.edition("weekly", dt.date(2026, 12, 21), Path(work))
            run = wt.RunContext(ed, wt.compose())
            for data in ({"access_token": "x"}, {"notes": '{"token": "x"}'}, {"url": URL + "?token=x"}):
                with self.assertRaises(wt.PipelineError):
                    run.save_raw("sample.json", data)
            self.assertFalse(ed.raw_dir.exists())
        for text in ("prix par token : 0,5 $", "projet tenu secret : suite", "score pass@1.", "transformers@4.50",
                     "Dockerfile: stage", "standard-bearer of", "https://site.example/users/sk-hynix-new-chip"):
            self.assertFalse(claims.PRIVATE.search(text), text)

    def test_multiline_raw_values_are_checked_before_serialization(self):
        with tempfile.TemporaryDirectory() as work:
            ed = wt.edition("weekly", dt.date(2026, 12, 21), Path(work))
            run = wt.RunContext(ed, wt.compose())
            for value in ("glpat-" + "z" * 24, "sk-ant-oat01-" + "z" * 24, "/home/test/fichier", "Bearer exemple-fictif"):
                for sep in ("\n", "\t"):
                    with self.assertRaises(wt.PipelineError):
                        run.save_raw("sample.json", {"items": [{"notes": "ligne" + sep + value}]})
            self.assertFalse(ed.raw_dir.exists())
            valid = {"notes": "une ligne\nune autre\tavec tabulation"}
            run.save_raw("sample.json", valid)
            self.assertEqual(json.loads((ed.raw_dir / "sample.json").read_text()), valid)

    def test_batch_keeps_groups_intact(self):
        pages: claims.Catalogue = {str(i): {**self.pool["P1"], "group": str(i // 8)} for i in range(64)}
        draft: list[wt.DraftClaim] = [{**self.parse()[0], "group": str(i)} for i in range(8)]
        self.assertEqual(list(claims.batches(draft, pages)), [draft[:7], draft[7:]])
        with self.assertRaises(ValueError):
            list(claims.batches(draft, dict.fromkeys(pages, pages["0"])))

    def test_verification_preserves_claim_key_order_after_normalization(self):
        row = dict(refs=["P1"], group="G", text=TEXT, section="En bref", kind="fait")
        claim, = claims.parse_draft({"claims": [row]}, "weekly", self.pool, wt.EMOJI, normalize=str.upper)
        self.assertEqual(list(claim), [*row, "id"])
        self.assertEqual(claim["text"], TEXT.upper())
        self.assertEqual(row["text"], TEXT)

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
        self.pool["P1"]["host"] = "deepmind.google"
        self.pool["P2"]["host"] = "blog.google"
        self.assertEqual(self.verify(sensitive=True, second=True), "corroboration_absente")
        self.pool["P2"]["host"] = self.pool["P1"]["host"]
        self.assertEqual(self.verify(sensitive=True, second=True), "corroboration_absente")

    def test_repeated_single_link_or_year_without_impact_is_insufficient(self):
        draft: list[wt.DraftClaim] = [{**self.parse()[0], "id": str(i), "group": str(i)} for i in range(5)]
        proof = dict(ref="P1", role="primaire", quote=TEXT)
        results = [dict(id=str(i), verdict="appuyé", sensitive=False, proofs=[proof]) for i in range(5)]
        audit = claims.decisions(draft, {"decisions": results}, self.pool)
        with self.assertRaisesRegex(ValueError, "insuffisant"):
            claims.render_verified("weekly", draft, audit, self.pool)
        for i, row in enumerate(draft):
            self.pool[str(i)] = {**self.pool["P1"], "url": URL + str(i)}
            row.update(section="L'année en bref", refs=[str(i)])
        with self.assertRaisesRegex(ValueError, "insuffisant"):
            claims.render_verified("yearly", draft, audit, self.pool)

    def test_duplicates_cannot_supply_a_missing_group_page_or_impact(self):
        draft, audit = [], []
        for i in range(6):
            ref = str(i)
            self.pool[ref] = {**self.pool["P1"], "url": URL + ref}
            draft.append(dict(id=ref, group=ref, text=f"Résultat {i}.", refs=[ref],
                              kind="fait", section="Le mois en bref"))
            audit.append(dict(id=ref, verdict="appuyé"))
        draft[4].update(text=draft[0]["text"], section="Par thème")
        with self.assertRaisesRegex(ValueError, "4/5 .*4 groupe.*4 page"):
            claims.render_verified("monthly", draft[:5], audit[:5], self.pool)
        for claim in draft:
            claim["section"] = "L'année en bref"
        draft[4].update(kind="impact", section="Impact constaté")
        with self.assertRaisesRegex(ValueError, "5/6 .*5 groupe.*5 page"):
            claims.render_verified("yearly", draft, audit, self.pool)

    @mock.patch.object(wt.routing, "which", lambda name: name)
    @mock.patch.object(wt, "provider_levels", lambda budget: {})
    def test_check_sees_other_pages_and_never_uses_research_summary_as_evidence(self):
        with tempfile.TemporaryDirectory() as work:
            ed = wt.edition("weekly", dt.date(2026, 12, 21), Path(work))
            rows = self.rows[:2] + [source(str(i), URL + str(i)) for i in range(4)]
            pages = {r["url"]: page() for r in rows}
            pages[self.rows[1]["url"]] = page("Démenti publié après vérification.")
            rows[0]["hint"] = "suggestion trompeuse"

            def runner(prompt, directory, label, schema, search, *, timeout=None):
                self.assertFalse(search)
                if label == "synthesis":
                    return json.dumps({"claims": [self.row]})
                self.assertIn("Démenti publié", prompt)
                self.assertNotIn("suggestion trompeuse", prompt)
                return json.dumps({"decisions": [dict(id="A1", verdict="contredit", sensitive=False, proofs=[])]})
            with mock.patch.object(claims, "candidates", return_value=rows), \
                    mock.patch.object(wt, "check_urls", return_value=pages), \
                    mock.patch.dict(wt.RUNNERS, {"claude": runner}), self.assertRaisesRegex(wt.PipelineError, "contredit"):
                wt.synthesize(wt.RunContext(ed, wt.compose()), [], [])
            trace = (ed.raw_dir / "claims.json").read_text()
            self.assertNotIn(TEXT, trace)
            self.assertNotIn("Démenti publié", trace)
            self.assertIn("contredit", trace)


class FetchTests(unittest.TestCase):
    def test_html_script_only_and_excerpt_limit(self):
        self.assertFalse(sources.excerpt("<script>" + TEXT * 10 + "</script>"))
        body = f"<nav><p>secret</p></nav><article><p>{TEXT * 100}</p></article>"
        self.assertEqual(sources.excerpt(body), (TEXT * 100)[:sources.MAX_EXCERPT])

    def test_optional_head_end_nested_navigation_and_teaser(self):
        html = ("<head><title>Info</title><body><nav><svg>menu</nav><article><p>Bref</p></article>"
                f"<p>42<span>%</span> de gains<br>{TEXT}</p><p>{TEXT}</p>")
        self.assertEqual(sources.excerpt(html), f"Bref 42% de gains {TEXT} {TEXT}")

    def test_full_research_capacity_keeps_batch_timeout(self):
        urls = {URL + str(i) for i in range(360)}
        with mock.patch.object(subprocess, "run", return_value=subprocess.CompletedProcess([], 0, "{}")) as run:
            wt.check_urls(urls)
            self.assertEqual(run.call_args.kwargs["timeout"], 300)
            with self.assertRaises(wt.PipelineError):
                wt.check_urls(urls | {URL})

    def test_private_addresses_and_unfollowed_redirects(self):
        for url in ("http://127.0.0.1/a", "file:///etc/hosts", "https://user@site.example/path",
                    "https://site.example/path?token=test", "https://site.example/)[x](fake"):
            self.assertFalse(sources.public_url(url))
        with mock.patch.object(sources.socket, "getaddrinfo", return_value=[(0, 0, 0, "", ("10.0.0.1", 443))]), \
                mock.patch.object(sources.socket, "create_connection", side_effect=AssertionError):
            self.assertEqual(wt.check_url(URL)["verdict"], "dead")
        with mock.patch.object(sources, "read_page", return_value=(302, "", URL)) as read:
            self.assertEqual(wt.check_url(URL)["verdict"], "unverifiable")
            read.assert_called_once()
