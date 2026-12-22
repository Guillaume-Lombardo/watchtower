"""Rejeu éditorial, contrôles de production et contrat de sortie."""
import io
import json
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import evaluate as ev  # noqa: E402


class EvaluationTests(unittest.TestCase):
    def setUp(self):
        self.data = json.loads(ev.CORPUS.read_text(encoding="utf-8"))

    def test_offline_is_reproducible_and_exposes_blind_spots(self):
        with mock.patch.object(ev.wt, "structured", side_effect=AssertionError), \
                mock.patch.object(ev.wt, "check_urls", side_effect=AssertionError):
            report = ev.run(self.data, False)
            self.assertEqual(report, ev.run(self.data, False))
        self.assertEqual(report["total"], dict(TP=9, TN=4, FP=5, FN=0))
        axes = {"weekly": {"negation", "chiffres", "reprise"},
                "monthly": {"unites", "dates", "contradiction"},
                "yearly": {"portee", "promesse", "corroboration"}}
        errors = set()
        for horizon, expected in axes.items():
            cases = report["horizons"][horizon]["cases"]
            self.assertCountEqual([c["case"] for c in cases],
                                  [f"{axis}/{side}" for axis in expected for side in ("accept", "reject")])
            errors.update(c["case"] for c in cases if c["outcome"] == "FP")
        self.assertEqual(errors, {"negation/reject", "unites/reject", "contradiction/reject",
                                  "portee/reject", "promesse/reject"})

    def test_predictions_follow_passages_and_provenance(self):
        self.data["weekly"]["pairs"]["chiffres"]["pages"][0]["excerpt"] = (
            "Meta annonce une limite de 300 secondes par clip pour Muse Video 2.")
        self.data["yearly"]["pairs"]["corroboration"]["pages"][2]["role"] = "reprise"
        report = ev.run(self.data, False)
        self.assertEqual(report["total"], dict(TP=7, TN=3, FP=6, FN=2))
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

        def runner(prompt, directory, label, schema, search):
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

    def test_exit_codes_and_no_silent_fallback(self):
        with mock.patch("sys.stderr"), self.assertRaises(SystemExit) as invalid:
            ev.main(["--max-fp", "-1"])
        self.assertEqual(invalid.exception.code, 2)
        with mock.patch("sys.stdout", new_callable=io.StringIO) as out:
            self.assertEqual(ev.main([]), 1)
            self.assertEqual(json.loads(out.getvalue())["total"]["FP"], 5)
            self.assertEqual(ev.main(["--max-fp", "5"]), 0)
        for response in ({"decisions": []}, ev.wt.PipelineError("indisponible")):
            with mock.patch.object(ev.wt, "structured", side_effect=[response]), \
                    mock.patch("sys.stderr"), mock.patch("sys.stdout", new_callable=io.StringIO) as out:
                self.assertEqual(ev.main(["--semantic"]), 2)
                self.assertEqual(out.getvalue(), "")
