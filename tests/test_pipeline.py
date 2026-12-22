"""Passages complets avec de faux modèles : aucun appel réseau ni CLI."""
import datetime as dt
import json
import io
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import watchtower as wt  # noqa: E402

REAL_ROOT = Path(__file__).resolve().parent.parent
D = dt.date


def fake_item(i, day):
    return {"title": f"Sujet {i}", "summary": "Résumé.", "category": "modeles", "kind": "fait",
            "date": day.isoformat(), "source": "Ex", "url": f"https://news.example/{day}/{i}",
            "other_urls": [], "importance": 3, "x_buzz": "fort", "x_buzz_notes": "Discuté."}


def trend_url(day, n):
    ms = int(dt.datetime(day.year, day.month, day.day, 12, tzinfo=wt.TZ).timestamp() * 1000)
    return f"https://x.com/i/trending/{((ms - wt.X_EPOCH_MS) << 22) + n}"


def fake_runner(provider):
    def run(prompt, workdir, label, schema, search):
        start = None
        if search:
            start = D.fromisoformat(wt.re.search(r"\((\d{4}-\d{2}-\d{2}) →", prompt).group(1))
        if schema and schema.name == "trends.schema.json":
            # Les deux fournisseurs voient la même première tendance ; la seconde n'est vue que par un.
            n = 1 if provider == "codex" else 2
            return json.dumps({"trends": [{"url": trend_url(start, 0), "subject": "IA"},
                                          {"url": trend_url(start, n), "subject": "IA"}], "notes": ""})
        if schema and schema.name == "research.schema.json":
            items = [fake_item(f"{provider}{i}", start) for i in range(10)]
            # La recherche rattache la première tendance fournie en piste à un sujet.
            if (m := wt.re.search(r"https://x\.com/i/trending/\d+", prompt)):
                items[0]["other_urls"] = [m.group(0)]
            return json.dumps({"items": items, "notes": ""})
        if schema and schema.name == "impact.schema.json":
            topics = [{"topic": f"T{i}", "category": "modeles", "when": "2026-05", "initial_perception": "p",
                       "hype": 4, "actual_impact": "a", "impact": 2, "verdict": "surestime",
                       "evidence": [{"claim": "c", "url": f"https://news.example/impact/{provider}{i}",
                                     "source": "Ex", "date": "2026-05-01", "role": "impact"}]} for i in range(8)]
            return json.dumps({"topics": topics, "notes": ""})
        urls = sorted(set(wt.re.findall(r"https://news\.example/[^\s\"'`)]+", prompt)))[:8]
        return "## L'essentiel\n" + "\n".join(f"- Fait. ([Ex]({u}))" for u in urls)
    return run


class PipelineTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        for d in ("prompts", "schemas"):
            shutil.copytree(REAL_ROOT / d, self.root / d)
        patches = [
            mock.patch.object(wt, "ROOT", self.root),
            mock.patch.object(wt, "PROMPTS", self.root / "prompts"),
            mock.patch.object(wt, "SCHEMAS", self.root / "schemas"),
            mock.patch.object(wt, "RUNS", self.root / "runs"),
            mock.patch.dict(wt.RUNNERS, {"codex": fake_runner("codex"), "claude": fake_runner("claude")}),
            mock.patch.object(wt, "check_urls", lambda urls: {
                u: {"url": u, "verdict": "ok", "page_date": None, "status": 200, "reason": "",
                    **({"x_trend": {"title": "Nouveau modèle d'IA", "description": "d"}} if "trending" in u else {})}
                for u in urls}),
            mock.patch.object(wt, "provider_levels", lambda: {}),
            mock.patch.object(wt, "git", lambda *a, **k: ""),
            mock.patch.object(wt, "archive_paths", lambda pattern: sorted(self.root.glob(pattern))),
            mock.patch.object(wt, "archive_text", Path.read_text),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(self.tmp.cleanup)

    def produce(self, kind, day):
        return wt.produce(wt.Edition(kind, day), ["codex", "claude"], push=False, force=False)

    def archive(self, path):
        # Simuler une publication sans les champs de la nouvelle version.
        for folder in (path.parent.name, "raw"):
            shutil.copytree(path.parents[1] / folder, self.root / folder, dirs_exist_ok=True)
        for data in self.root.glob("raw/*/*/*trends.validated.json"):
            data.write_text(json.dumps({"kept": json.loads(data.read_text())["kept"]}))

    def test_weekly_then_monthly_then_yearly(self):
        weekly = self.produce("weekly", D(2026, 11, 23))
        self.archive(weekly)
        text = weekly.read_text()
        self.assertIn("period_start: 2026-11-16", text)
        self.assertIn("## Méthode", text)
        self.assertIn("- Signal X (Twitter), recherches : 20 sujet(s) jugé(s) très discuté(s)", text)
        self.assertTrue((self.root / "raw/weekly/2026-11-23/research.validated.json").exists())
        trends = json.loads((self.root / "raw/weekly/2026-11-23/research.trends.validated.json").read_text())
        self.assertEqual(len(trends["kept"]), 3)
        research = json.loads((self.root / "raw/weekly/2026-11-23/research.validated.json").read_text())
        self.assertEqual(len(research["trends_uncovered"]), 2)
        self.assertIn("- Relevé des tendances X, recherches : 3 tendance(s) IA vérifiée(s) (0 écartée(s)), données"
                      " comme pistes aux recherches ; 1 rattachée(s) à un sujet sourcé, 2 non rattachée(s).", text)

        report = json.loads((self.root / "raw/weekly/2026-11-23/events.json").read_text())
        eid = report["events"][0]["event_id"]
        self.assertIn(eid, (weekly.parents[1] / "synthesis.prompt.md").read_text())
        next_week = self.produce("weekly", D(2026, 11, 30))
        self.assertIn(eid, (next_week.parents[1] / "research.prompt.md").read_text())

        monthly = self.produce("monthly", D(2026, 12, 1))
        self.archive(monthly)
        inputs = json.loads((self.root / "raw/monthly/2026-12-01/inputs.json").read_text())
        self.assertEqual(inputs["weeklies"], ["2026-11-23_ai-weekly.md"])
        self.assertEqual(inputs["gaps"], [["2026-11-01", "2026-11-15"], ["2026-11-23", "2026-11-30"]])
        self.assertIn("ai-monthly de novembre 2026", monthly.read_text())
        month = json.loads((self.root / "raw/monthly/2026-12-01/events.json").read_text())
        self.assertIn(eid, {r["event_id"] for r in month["timeline"]})
        self.assertIn(eid, (monthly.parents[1] / "synthesis.prompt.md").read_text())
        self.assertNotIn(eid, (monthly.parents[1] / "gap1.prompt.md").read_text())
        self.assertIn(eid, (monthly.parents[1] / "gap2.prompt.md").read_text())
        gap_id = month["events"][0]["event_id"]

        # Hebdo d'octobre sans mensuel d'octobre : il reste dans les archives de l'année.
        legacy = self.produce("weekly", D(2026, 10, 12))
        legacy.write_text(legacy.read_text().replace("<!--\n", "---\n", 1).replace("\n-->\n", "\n---\n", 1))
        self.archive(legacy)
        yearly = self.produce("yearly", D(2026, 12, 20))
        for prompt in ("impact", "synthesis"):
            context = (yearly.parents[1] / f"{prompt}.prompt.md").read_text()
            self.assertIn(eid, context)
            self.assertIn(gap_id, context)
        text = yearly.read_text()
        self.assertIn("rétrospective 2026", text)
        self.assertIn("1 édition(s) mensuelle(s), 1 hebdomadaire(s), 12 tendance(s) X archivée(s)", text)

        for edition in (weekly, monthly, yearly):
            with self.subTest(edition=edition.name):
                text = edition.read_text()
                self.assertTrue(text.startswith("<!--\n"))
                self.assertEqual(text.count("[^generation-ia]"), 2)
                self.assertRegex(text, r"\*\[\^generation-ia\]\n\n\[\^generation-ia\]: \*\*Texte généré")
                _, body = wt.read_front_matter(edition.read_text())
                self.assertNotIn(f"{wt.REPO_URL}/issues", wt.strip_method_section(body))

    def test_synthesis_with_unknown_link_is_refused(self):
        def bad(prompt, workdir, label, schema, search):
            return "## L'essentiel\n" + "\n".join(f"- x ([A](https://other.example/{i}))" for i in range(6))
        with mock.patch.dict(wt.RUNNERS, {"codex": bad, "claude": bad}):
            with self.assertRaises(wt.PipelineError):
                wt.synthesize("p", self.root, "s", ["claude", "codex"], {"https://news.example/1"})

    def test_due_tries_every_edition_after_a_failure(self):
        calls = []

        def produce(ed, *a, **k):
            calls.append(ed.kind)
            if ed.kind == "weekly":
                raise wt.PipelineError("panne")
            return ed.path

        with mock.patch.object(wt, "produce", produce):
            code = wt.main(["due", "--today", "2027-03-01", "--no-push"])
        self.assertEqual((code, calls), (1, ["weekly", "monthly"]))

    def test_force_needs_no_push(self):
        with self.assertRaises(SystemExit):
            wt.main(["weekly", "--date", "2026-11-23", "--force"])

    def test_empty_metadata_0_of_64_warns_in_log_and_method(self):
        day = D(2026, 12, 14)
        trends = [{"url": trend_url(day, i)} for i in range(64)]
        runner = fake_runner("codex")

        def run(prompt, workdir, label, schema, search):
            if label.endswith(".trends"):
                return json.dumps({"trends": trends})
            return runner(prompt, workdir, label, schema, search)

        def checks(urls):
            return {u: {"status": 200, "verdict": "ok", "page_date": None,
                        "x_trend": {"title": "", "description": ""}} for u in urls}

        with mock.patch.dict(wt.RUNNERS, dict.fromkeys(wt.PROVIDERS, run)), \
                mock.patch.object(wt, "check_urls", checks), mock.patch("sys.stdout", new_callable=io.StringIO) as out:
            path = self.produce("weekly", D(2026, 12, 21))
        data = json.loads((path.parents[1] / "raw/weekly/2026-12-21/research.trends.validated.json").read_text())
        stats = data["stats"]
        self.assertEqual((stats["kept"], stats["x_trends_no_metadata"], stats["x_trends_off_topic"]), (0, 64, 0))
        self.assertIn("0/64", stats["alert"])
        self.assertIn(stats["alert"], out.getvalue())
        self.assertIn(stats["alert"], path.read_text().split("## Méthode")[1])
        self.assertEqual(data["rejected"][0]["status"], 200)

    def test_failed_or_empty_scan_does_not_block_research(self):
        for mode, warning in (("failed", "échec du relevé"), ("empty", "aucune proposition"),
                              ("partial", "claude sans réponse"), ("threshold", "1/2 pages")):
            def run(prompt, workdir, label, schema, search):
                if label.endswith(".trends"):
                    if mode == "failed":
                        raise wt.PipelineError("panne")
                    if mode == "empty":
                        return '{"trends":[]}'
                return fake_runner("codex")(prompt, workdir, label, schema, search)

            def claude(*args):
                if mode == "partial":
                    raise wt.PipelineError("panne")
                return run(*args)

            original = wt.check_urls

            def checks(urls):
                values = original(urls)
                if mode == "threshold" and len(urls) == 2:
                    values[sorted(urls)[0]]["verdict"] = "unverifiable"
                return values

            with self.subTest(mode=mode), mock.patch.dict(wt.RUNNERS, {"codex": run, "claude": claude}), \
                    mock.patch.object(wt, "check_urls", checks), mock.patch("sys.stdout", new_callable=io.StringIO) as log:
                text = self.produce("weekly", D(2026, 11, 23)).read_text()
                self.assertIn(warning, log.getvalue())
                self.assertIn(warning, text.split("## Méthode")[1])
                if mode == "partial":
                    self.assertIn("Recherche effectuée par codex.", text)
                    self.assertNotIn("claude", text.split("## L'essentiel")[0])

    def test_month_fully_covered_has_no_research(self):
        for day in (8, 15, 22):
            self.archive(self.produce("weekly", D(2027, 2, day)))
        self.archive(self.produce("weekly", D(2027, 3, 1)))
        with mock.patch.object(wt, "research_all", side_effect=AssertionError):
            text = self.produce("monthly", D(2027, 3, 1)).read_text()
        self.assertEqual(text.count("sans recherche complémentaire"), 2)
        self.assertIn("Texte généré automatiquement par IA", text)
