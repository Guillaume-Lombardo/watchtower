"""Rejeu éditorial, contrôles de production et contrat de sortie."""
import datetime as dt
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import evaluate as ev  # noqa: E402


class EvaluationTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(mock.patch.object(ev.wt.routing, "which", side_effect=lambda name: name))
        self.enterContext(mock.patch.object(ev.wt, "provider_levels", return_value={}))
        self.data = json.loads(ev.CORPUS.read_text(encoding="utf-8"))

    def assert_no_regression(self, report):
        axes = {"weekly": {"negation", "chiffres", "reprise"},
                "monthly": {"unites", "dates", "contradiction"},
                "yearly": {"portee", "promesse", "corroboration"}}
        known_fp = {"weekly": {"negation/reject"},
                    "monthly": {"unites/reject", "contradiction/reject"},
                    "yearly": {"portee/reject", "promesse/reject"}}
        self.assertEqual(report["mode"], "offline")
        self.assertEqual(set(report["horizons"]), set(axes))
        total = dict(TP=0, TN=0, FP=0, FN=0)
        for horizon, expected in axes.items():
            result = report["horizons"][horizon]
            cases = result["cases"]
            self.assertCountEqual([c["case"] for c in cases],
                                  [f"{axis}/{side}" for axis in expected for side in ("accept", "reject")])
            counts = dict(TP=0, TN=0, FP=0, FN=0)
            for case in cases:
                name = case["case"]
                accepted = case["verdict"] == "appuyé"
                if name.endswith("/accept"):
                    outcome = "TP" if accepted else "FN"
                else:
                    outcome = "FP" if accepted else "TN"
                self.assertEqual(case["outcome"], outcome, f"{horizon}/{name}")
                if outcome == "FN" or (outcome == "FP" and name not in known_fp[horizon]):
                    self.fail(f"{horizon}/{name} {outcome} ({case['verdict']})")
                counts[outcome] += 1
                total[outcome] += 1
            self.assertEqual(result["counts"], counts)
        self.assertEqual(report["total"], total)

    def test_offline_is_reproducible_without_new_errors(self):
        with mock.patch.object(ev.wt, "structured", side_effect=AssertionError), \
                mock.patch.object(ev.wt, "check_urls", side_effect=AssertionError):
            report = ev.run(self.data, False)
            self.assert_no_regression(report)
            with mock.patch("sys.stdout", new_callable=io.StringIO) as out:
                self.assertEqual(ev.main(["--max-fp", "5"]), 0)
            self.assertEqual(report, json.loads(out.getvalue()))

    def test_improvement_cannot_hide_a_new_error(self):
        report = ev.run(self.data, False)
        weekly = report["horizons"]["weekly"]
        cases = {c["case"]: c for c in weekly["cases"]}

        def decide(name, verdict, outcome):
            cases[name].update(verdict=verdict, outcome=outcome)
            weekly["counts"] = ev.counts(weekly["cases"])
            report["total"] = ev.counts(c for h in report["horizons"].values() for c in h["cases"])

        decide("negation/reject", "appuyé", "FP")
        before = report["total"]
        decide("negation/reject", "insuffisant", "TN")
        self.assert_no_regression(report)
        decide("chiffres/reject", "appuyé", "FP")
        self.assertEqual(report["total"], before)
        with self.assertRaisesRegex(AssertionError, "weekly/chiffres/reject FP"):
            self.assert_no_regression(report)

    def test_predictions_follow_passages_and_provenance(self):
        self.data["weekly"]["pairs"]["chiffres"]["pages"][0]["excerpt"] = (
            "Meta annonce une limite de 300 secondes par clip pour Muse Video 2.")
        self.data["yearly"]["pairs"]["corroboration"]["pages"][2]["role"] = "reprise"
        report = ev.run(self.data, False)
        outcomes = {c["case"]: c["outcome"] for h in report["horizons"].values() for c in h["cases"]}
        self.assertEqual(outcomes["chiffres/accept"], "FN")
        self.assertEqual(outcomes["chiffres/reject"], "FP")
        self.assertEqual(outcomes["corroboration/accept"], "FN")
        self.data["weekly"]["pairs"]["negation"]["pages"][0]["excerpt"] = "Une étude sans rapport."
        self.assertEqual(ev.run(self.data, False)["total"]["FN"], 3)

    def test_invalid_archive_or_annotation_stops_before_external_call(self):
        for key, value in (("line", 1), ("url", "https://example.org/absent"), ("origin", "original"),
                           ("date", "2026-02-31"), ("excerpt", "")):
            with self.subTest(key=key), mock.patch.object(ev.wt, "structured", side_effect=AssertionError):
                page = self.data["yearly"]["pairs"]["portee"]["pages"][0]
                with mock.patch.dict(page, {key: value}), self.assertRaises(ValueError):
                    ev.run(self.data, True)

    def test_semantic_uses_production_runner_blind_to_labels(self):
        inputs = []

        def runner(prompt, directory, label, schema, search, *, timeout=None):
            self.assertFalse(search)
            self.assertEqual(schema, ev.wt.SCHEMAS / "verification.schema.json")
            data = json.loads(prompt.split("\nDonnées\n")[1])
            inputs.append(data)
            self.assertNotIn("negation", prompt)
            self.assertNotIn("synthétique", prompt)
            weekly = "previous" in next(iter(data["pages"].values()))
            self.assertEqual(prompt.startswith(ev.wt.render("verify-weekly.md")), weekly)
            for page in data["pages"].values():
                fields = {"date", "url", "group", "excerpt"}
                if weekly:
                    fields.update(("previous", "fresh", "pending"))
                self.assertEqual(set(page), fields)
            # Un vérificateur qui rejette tout doit perdre les neuf cas positifs.
            return json.dumps({"decisions": [dict(id=c["id"], verdict="insuffisant", sensitive=False,
                                                  proofs=[]) for c in data["claims"]]})

        with mock.patch.dict(ev.wt.RUNNERS, {"claude": runner}):
            report = ev.run(self.data, True)
        self.assertEqual(report["total"], dict(TP=0, TN=9, FP=0, FN=9))
        self.assertEqual(sum(len(d["claims"]) for d in inputs), 17)
        data, = [d for d in inputs if any("définitif" in c["text"] for c in d["claims"])]
        claim, = [c for c in data["claims"] if "définitif" in c["text"]]
        self.assertTrue(any("rétabli" in p["excerpt"] and r not in claim["refs"]
                            for r, p in data["pages"].items() if p["group"] == claim["group"]))

    def test_identical_verification_prompts_in_production_and_evaluation(self):
        wt = ev.wt
        for kind, section in (("weekly", "En bref"), ("monthly", "Le mois en bref"), ("yearly", "L'année en bref")):
            with self.subTest(kind=kind), tempfile.TemporaryDirectory() as work:
                ed = wt.edition(kind, dt.date.fromisoformat(self.data[kind]["published"]), Path(work))
                day = ed.start.isoformat()
                row = dict(refs=["P1"], text="Le service est fermé.", group="G", kind="fait", section=section)
                previous = {"coverage": ["Annonce initiale."]}
                pages: dict[str, dict] = {
                    "P1": dict(group="G", date=day, url="https://example.org/a", excerpt="Fermeture du service."),
                    "P2": dict(group="G", date=day, url="https://example.org/b", excerpt="Service rétabli.")}
                pool: ev.claims.Catalogue = {
                    ref: {"group": "G", "date": day, "url": page["url"], "excerpt": page["excerpt"],
                          "state": "lisible", "role": "source", "origin": "new", "host": "example.org",
                          "previous": previous, "fresh": False, "pending": None, "hint": "annotation privée"}
                    for ref, page in pages.items()}
                pool["P3"] = {**pool["P1"], "state": "indisponible"}
                # Quatre autres groupes lisibles pour atteindre le seuil de rédaction, hors du lot.
                for i in range(4, 8):
                    pool[f"P{i}"] = {**pool["P1"], "group": f"G{i}"}
                calls = []

                def runner(prompt, directory, label, schema, search, *, timeout=None):
                    if label == "synthesis":
                        return json.dumps({"claims": [row]})
                    calls.append((label, prompt, schema, search))
                    return json.dumps({"decisions": [dict(id="A1", verdict="contredit", sensitive=False, proofs=[])]})

                with mock.patch.object(ev.claims, "catalogue", return_value=pool), \
                        mock.patch.dict(wt.RUNNERS, {"claude": runner}):
                    with self.assertRaisesRegex(wt.PipelineError, "contredit"):
                        wt.synthesize(wt.RunContext(ed, wt.compose()), [], [])
                    results = ev.evaluate(ed, pool, {"P1": "primaire"}, [[("oracle", False, row)]], ed.root, "claude")
                self.assertEqual(results, [ev.score("oracle", False, "contredit")])
                if kind == "weekly":
                    for page in pages.values():
                        page.update(previous=previous, fresh=False, pending=None)
                rules = wt.render("verify-weekly.md" if kind == "weekly" else "verify-reports.md")
                data = json.dumps({"claims": [dict(row, id="A1")], "pages": pages}, ensure_ascii=False)
                expected = rules + wt.render("verify.md", period=wt.fr_range(ed.start, ed.end), data=data)
                self.assertEqual(calls, [(label, expected, wt.SCHEMAS / "verification.schema.json", False)
                                         for label in ("verification-1", "evaluation")])

    def test_exit_codes_and_no_silent_fallback(self):
        with mock.patch("sys.stderr"), self.assertRaises(SystemExit) as invalid:
            ev.main(["--max-fp", "-1"])
        self.assertEqual(invalid.exception.code, 2)
        with mock.patch.object(ev, "run", return_value={"total": {"FP": 1, "FN": 0}}), \
                mock.patch("sys.stdout", new_callable=io.StringIO) as out:
            self.assertEqual(ev.main([]), 1)
            self.assertEqual(json.loads(out.getvalue())["total"]["FP"], 1)
            self.assertEqual(ev.main(["--max-fp", "1"]), 0)
        for response in ({"decisions": []}, ev.wt.PipelineError("indisponible")):
            with mock.patch.object(ev.wt, "structured", side_effect=[response]), \
                    mock.patch("sys.stderr"), mock.patch("sys.stdout", new_callable=io.StringIO) as out:
                self.assertEqual(ev.main(["--semantic"]), 2)
                self.assertEqual(out.getvalue(), "")

    def test_semantic_no_fallback_on_budget_change_or_incomplete_decisions(self):
        from test_pipeline import fake_runner, wt
        for levels, result in (([{}, {"codex": "red"}], None), ([{}], '{"decisions":[]}')):
            runner = mock.Mock(wraps=fake_runner("codex")) if result is None else mock.Mock(return_value=result)
            with mock.patch.dict(wt.RUNNERS, {"codex": runner, "claude": mock.Mock(side_effect=AssertionError)}), \
                    mock.patch.object(wt, "provider_levels", side_effect=levels), \
                    self.assertRaises((wt.PipelineError, ValueError)):
                ev.run(self.data, True, "codex")
            self.assertEqual(runner.call_count, 1)
