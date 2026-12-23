"""Passages complets avec de faux modèles : aucun appel réseau ni CLI."""
import datetime as dt
import json
import re
import shutil
import sys
import tempfile
import unittest
from collections.abc import Callable
from dataclasses import replace
from functools import partial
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


def fake_pages(urls, *, budget=None):
    pages = {}
    for url in sorted(urls):  # Même ordre que read_batch pour les identifiants des observations.
        day = re.search(r"\d{4}-\d{2}-\d{2}", url)
        pages[url] = {"url": url, "verdict": "ok", "page_date": day[0] if day else "2026-05-01",
                      "status": 200, "reason": "", "excerpt": f"Le projet de recherche publie ses résultats {url.split('/')[-1]}."}
        if "trending" in url:
            trend_day = wt.x_post_date(url)
            assert trend_day is not None
            pages[url]["page_date"] = trend_day.isoformat()
            pages[url]["x_trend"] = {"title": "Nouveau modèle d'IA", "description": "d"}
    return pages


def fake_runner(provider):
    def run(prompt, workdir, label, schema, search, *, timeout=None):
        start = None
        if search:
            period = re.search(r"\((\d{4}-\d{2}-\d{2}) →", prompt)
            assert period is not None
            start = D.fromisoformat(period.group(1))
        if schema and schema.name == "trends.schema.json":
            # Les deux fournisseurs voient la même première tendance ; la seconde n'est vue que par un.
            n = 1 if provider == "codex" else 2
            return json.dumps({"trends": [{"url": trend_url(start, 0), "subject": "IA"},
                                          {"url": trend_url(start, n), "subject": "IA"}], "notes": ""})
        if schema and schema.name == "research.schema.json":
            items = [fake_item(f"{provider}{i}", start) for i in range(10)]
            # La recherche rattache la première tendance fournie en piste à un sujet.
            if (m := re.search(r"https://x\.com/i/trending/\d+", prompt)):
                items[0]["other_urls"] = [m.group(0)]
            return json.dumps({"items": items, "notes": ""})
        if schema and schema.name == "impact.schema.json":
            topics = [{"topic": f"T{i}", "category": "modeles", "when": "2026-05", "initial_perception": "p",
                       "hype": 4, "actual_impact": "a", "impact": 2, "verdict": "surestime",
                       "evidence": [{"claim": "c", "url": f"https://news.example/impact/{provider}{i}",
                                     "source": "Ex", "date": "2026-05-01", "role": "impact"},
                                    {"claim": "c", "url": f"https://second.example/impact/{provider}{i}b",
                                     "source": "Ex", "date": "2026-05-01", "role": "impact"}]} for i in range(8)]
            return json.dumps({"topics": topics, "notes": ""})
        data = json.loads(prompt.split("\nDonnées\n")[1])
        if schema.name == "claims.schema.json":
            yearly = "ai-yearly" in prompt
            section = "Impact constaté" if yearly else "Le mois en bref" if "ai-monthly" in prompt else "L'essentiel"
            groups = {}
            for ref, row in data.items():
                if yearly == (row["role"] == "impact"):
                    groups.setdefault(row["group"], []).append(ref)
            return json.dumps({"claims": [
                {"text": data[refs[0]]["excerpt"], "kind": "impact" if yearly else "fait", "group": group,
                 "section": section, "refs": refs[:2] if yearly else refs[:1]}
                for group, refs in list(groups.items())[:8]]})
        assert schema.name == "verification.schema.json" and not search
        return json.dumps({"decisions": [
            {"id": c["id"], "verdict": "appuyé", "sensitive": False,
             "proofs": [{"ref": r, "quote": data["pages"][r]["excerpt"],
                         "role": "indépendante" if i else "primaire"} for i, r in enumerate(c["refs"])]}
            for c in data["claims"]]})
    return run


def draft_pipeline(root: Path, runners: dict[str, wt.transports.Runner], log: Callable[[str], None]) -> wt.Pipeline:
    for folder in ("prompts", "schemas"):
        shutil.copytree(REAL_ROOT / folder, root / folder)
    repo = mock.create_autospec(wt.Repository, instance=True, root=root)
    repo.git.return_value = repo.git_path.return_value = ""
    repo.revision.return_value = "inconnue"
    history = repo.history.return_value
    history.archive_paths.side_effect = lambda pattern: sorted(root.glob(pattern))
    history.archive_text.side_effect = Path.read_text
    history.blobs = {}
    publication = wt.Publisher(repo, root / "runs", wt.REPO_URL, partial(wt.pipeline.edition, repo), log)
    clients = wt.transports.Clients(root / "schemas", runners, lambda budget: {}, runners.__contains__)
    return wt.Pipeline(publication=publication, clients=clients, prompts=root / "prompts", read_pages=fake_pages,
                       collect=lambda runs, today, *, refresh, persist: wt.feeds.Snapshot(),
                       today=lambda: D(2026, 12, 22))


class PipelineCase(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.runners = {name: fake_runner(name) for name in wt.PROVIDERS}
        self.logs = []
        self.pipeline = draft_pipeline(self.root, self.runners, self.logs.append)
        self.edition = self.pipeline.publication.edition


class PipelineTests(PipelineCase):
    def produce(self, kind, day):
        return self.pipeline.produce(self.edition(kind, day), ["codex", "claude"], push=False, force=False)

    def test_two_passes_keep_their_own_services(self):
        # Le second passage démarre pendant que le premier détient encore son verrou.
        other = Path(self.enterContext(tempfile.TemporaryDirectory()))
        logs = []

        def other_pages(urls, *, budget):
            pages = fake_pages(urls, budget=budget)
            for page in pages.values():
                page["excerpt"] = page["excerpt"].replace("Le projet", "Le laboratoire")
            return pages

        second = draft_pipeline(other, {"claude": fake_runner("second")}, logs.append)
        second = replace(second, read_pages=other_pages)
        (other / "prompts/style.md").write_text("Style du second passage")
        args = ["due", "--today", "2026-11-23", "--providers", "claude", "--no-push"]

        def collect(runs, today, *, refresh, persist):
            self.assertEqual((runs, refresh, persist), (self.root / "runs", True, False))
            self.assertEqual(wt.main(args, pipeline=second), 0)
            row = dict(date="2026-11-16", seen="2026-11-17", title="Piste privée", url="https://news.example/lead")
            return wt.feeds.Snapshot({"Ex": [row]})

        first = replace(self.pipeline, collect=collect)
        self.assertEqual(wt.main(args, pipeline=first), 0)
        self.assertTrue(self.logs and logs)
        for root, is_second in ((self.root, False), (other, True)):
            path, = root.glob("runs/*/weekly/*.md")
            work = path.parents[1]
            self.assertEqual("second0" in path.read_text(), is_second)
            self.assertEqual("Le laboratoire" in path.read_text(), is_second)
            self.assertEqual("Style du second passage" in (work / "synthesis.prompt.md").read_text(), is_second)
            self.assertEqual("Piste privée" in (work / "research.prompt.md").read_text(), not is_second)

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
        self.assertIn("), 16/11/2026", text)
        self.assertIn("## Méthode", text)
        self.assertIn("Écartées avant le catalogue : signal_X (2)", text)
        audit = json.loads((weekly.parents[1] / "raw/weekly/2026-11-23/claims.json").read_text())
        self.assertEqual(audit["excluded"], {"signal_X": 2})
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
        self.assertIn("1 édition(s) mensuelle(s), 2 hebdomadaire(s), 12 tendance(s) X archivée(s)", text)
        raw = yearly.parents[1] / "raw/yearly/2026-12-20"
        topics = json.loads((raw / "impact.validated.json").read_text())["kept"]
        audit = json.loads((raw / "claims.json").read_text())
        for decision in audit["decisions"]:
            group = decision["group"]
            topic = topics[int(group[1:]) - 1]
            self.assertEqual([audit["sources"][r]["url_sha256"] for r in decision["refs"]],
                             [wt.claims.digest(ev["url"]) for ev in topic["evidence"]])
            self.assertEqual(topic["group"], group)

        for edition in (weekly, monthly, yearly):
            with self.subTest(edition=edition.name):
                text = edition.read_text()
                self.assertTrue(text.startswith("<!--\n"))
                self.assertIn("[news.example](https://news.example/", text)
                self.assertIn("8/8 affirmation(s)", text)
                trace = next((edition.parents[1] / "raw").glob("*/*/claims.json")).read_text()
                audit = json.loads(trace)
                self.assertEqual(audit["version"], 2)
                self.assertEqual(len(audit["decisions"]), 8)
                for decision in audit["decisions"]:
                    self.assertIn(decision.pop("text"), text)
                self.assertNotIn("Le projet de recherche", json.dumps(audit))
                self.assertEqual(text.count("[^generation-ia]"), 2)
                self.assertRegex(text, r"\*\[\^generation-ia\]\n\n\[\^generation-ia\]: \*\*Texte généré")
                self.assertEqual(text.count(f"{wt.REPO_URL}/issues"), 1)

    def test_published_commitment_rechecked_until_supported_update(self):
        day = D(2026, 11, 23)
        eid = None
        mode = "annonce"
        runner = fake_runner("claude")
        promise = "Atlas annonce une ouverture aux écoles le 25 novembre."
        update = "Projet Atlas ouvre ses inscriptions aux écoles."
        prompts = []

        def pages(urls, *, budget=None):
            result = fake_pages(urls)
            for url, page in result.items():
                if url.endswith("/atlas"):
                    page["excerpt"] = promise if mode == "annonce" else update
            return result

        def run(prompt, workdir, label, schema, search, *, timeout=None):
            data = json.loads(runner(prompt, workdir, label, schema, search))
            if label == "research":
                if eid:
                    self.assertIn(promise, prompt)
                    self.assertIn('"recheck": true', prompt)
                    self.assertIn('"due": true', prompt)
                    if mode == "oubli":
                        data["rechecks"] = True
                    else:
                        data["rechecks"] = [{"event_id": eid, "query": "Projet Atlas écoles ouverture"}]
                if mode in ("annonce", "refus", "suite"):
                    item = fake_item("atlas", day - dt.timedelta(days=7))
                    item.update(title="Projet Atlas pour les écoles", importance=5)
                    if mode == "annonce":
                        item.update(kind="annonce", follow_up="Ouverture aux écoles", due_date="2026-11-25")
                    else:
                        item.update(prior_event_id=eid, development="Inscriptions ouvertes")
                    data["items"].append(item)
            if label == "synthesis" and mode in ("annonce", "refus", "suite"):
                claim = data["claims"][0]
                self.assertEqual(claim["text"], promise if mode == "annonce" else update)
                if mode == "annonce":
                    claim.update(section="À surveiller", kind="annonce")
                else:
                    claim.update(section="On en avait parlé")
            if label.startswith("verification") and mode in ("refus", "suite"):
                prompts.append(prompt)
                if mode == "refus":
                    data["decisions"][0].update(verdict="insuffisant", proofs=[])
            return json.dumps(data)

        def produce():
            return self.pipeline.produce(self.edition("weekly", day), ["claude"], push=False, force=True)

        def events(path):
            return json.loads(next((path.parents[1] / "raw").glob("weekly/*/events.json")).read_text())["events"]

        self.runners["claude"] = run
        self.pipeline = replace(self.pipeline, read_pages=pages)
        first = produce()
        self.archive(first)
        watch, = [e for e in events(first) if e.get("watch")]
        eid = watch["event_id"]
        self.assertEqual(watch["coverage"][0]["text"], promise)
        self.assertEqual(watch["watch"]["due_date"], "2026-11-25")
        day = D(2026, 11, 30)
        mode = "oubli"
        with self.assertRaisesRegex(wt.PipelineError, "relance"):
            produce()
        mode = "silence"
        silent = produce().read_text()
        self.assertNotIn("Atlas", silent)
        self.assertIn("Relances déclarées : 1", silent)
        mode = "refus"
        refused = produce()
        self.assertNotIn("Atlas", refused.read_text())
        rejected = next(e for e in events(refused) if e["event_id"] == eid)
        self.assertNotIn("coverage", rejected)
        self.archive(refused)
        day = D(2026, 12, 7)
        history = wt.rebuild(wt.RunContext(self.edition("weekly", day), self.pipeline)).history[eid]
        self.assertEqual(wt.memory.classify(history, rejected["items"]), "repeat")
        mode = "suite"
        result = produce()
        self.assertIn(promise, prompts[-1])
        self.assertIn("## On en avait parlé", result.read_text())
        self.assertEqual(result.read_text().count(update), 1)
        self.assertNotIn(promise, result.read_text())
        suite = next(e for e in events(result) if e["event_id"] == eid)
        self.assertEqual(suite["status"], "update")
        self.assertNotEqual(suite["items"][0]["url"], rejected["items"][0]["url"])
        self.assertEqual(suite["coverage"][0]["text"], update)
        self.assertNotIn("watch", suite)
        self.archive(result)
        registry = wt.rebuild(wt.RunContext(self.edition("weekly", D(2026, 12, 14)), self.pipeline))
        item: wt.Item = suite["items"][0].copy()
        item.update(url="https://news.example/2026-12-08/atlas", date="2026-12-08")
        item["observations"] = [{**v, "url": item["url"], "date": item["date"]} for v in item["observations"]]
        repeat, = registry.record("weekly", "2026-12-14", [item], [])["events"]
        self.assertEqual((repeat["event_id"], repeat["status"]), (eid, "repeat"))

    def test_reports_publish_identical_claim_only_once(self):
        runner = fake_runner("claude")

        def duplicate(prompt, workdir, label, schema, search, *, timeout=None):
            data = json.loads(runner(prompt, workdir, label, schema, search))
            if label == "synthesis":
                data["claims"][-1] = data["claims"][0]
                if data["claims"][0]["kind"] == "fait":
                    data["claims"][0].update(section=wt.retrospective.WATCH, kind="annonce")
            return json.dumps(data)

        self.runners["claude"] = duplicate
        for kind, day in (("monthly", 1), ("yearly", 20)):
            with self.subTest(kind=kind):
                path = self.produce(kind, D(2026, 12, day))
                text = path.read_text()
                self.assertIn("7/8 affirmation(s)", text)
                self.assertEqual(text.count("Le projet de recherche publie"), 7)
                trace = next((path.parents[1] / "raw").glob("*/*/claims.json"))
                audit = json.loads(trace.read_text())["decisions"]
                self.assertEqual([d["verdict"] for d in audit], ["appuyé"] * 8)
                positions = [7, 1, 2, 3, 4, 5, 6] if kind == "monthly" else list(range(1, 8))
                self.assertEqual([d.get("position") for d in audit], [*positions, None])
                self.assertIsNone(audit[-1]["published_section"])
                self.assertNotIn("text", audit[-1])

    def test_each_gap_and_yearly_search_get_their_own_feeds(self):
        self.archive(self.produce("weekly", D(2026, 11, 23)))
        rows = [dict(date=date, url=f"https://openai.com/index/{i}", title=f"Piste {i}", seen=seen)
                for i, (date, seen) in enumerate([
                    ("2026-11-15", "2026-11-16"), ("2026-11-16", "2026-11-16"),
                    ("2026-11-30", "2026-12-01"), ("2026-11-29", "2026-12-02"),
                    ("2026-12-19", "2026-12-20"), ("2026-12-20", "2026-12-20"),
                    ("2026-12-18", "2026-12-21")])]
        for kind, day, expected in (("monthly", 1, {"gap1": [0], "gap2": [2]}),
                                    ("yearly", 20, {"impact": [0, 1, 2, 3, 4]})):
            ed = self.edition(kind, D(2026, 12, day))
            snapshot = wt.feeds.Snapshot({"OpenAI": rows})
            path = self.pipeline.produce(ed, ["claude"], push=False, force=False, snapshot=snapshot)
            assert path is not None
            for label, indices in expected.items():
                prompt = (path.parents[1] / f"{label}.prompt.md").read_text()
                self.assertEqual([i for i, r in enumerate(rows) if r["url"] in prompt], indices)
                self.assertIn("Flux RSS", path.read_text())

    def test_no_free_markdown_even_with_five_identical_links(self):
        def bad(prompt, workdir, label, schema, search, *, timeout=None):
            if search:
                return fake_runner("claude")(prompt, workdir, label, schema, search)
            return "Sans source. " + "[A](https://news.example/2026-11-16/claude1) " * 5
        self.runners["claude"] = bad
        with self.assertRaises(wt.PipelineError):
            self.produce("weekly", D(2026, 11, 23))

    def test_missing_verifier_blocks_publication(self):
        def outage(prompt, workdir, label, schema, search, *, timeout=None):
            if label.startswith("verification"):
                raise wt.PipelineError("panne")
            return fake_runner("claude")(prompt, workdir, label, schema, search)
        self.runners["claude"] = outage
        with self.assertRaisesRegex(wt.PipelineError, "bloquée"):
            self.produce("weekly", D(2026, 11, 23))
        self.assertFalse(list(self.root.glob("runs/*/weekly/*.md")))

    def test_due_tries_every_edition_after_a_failure(self):
        calls = []

        def fail_weekly(prompt, workdir, label, schema, search, *, timeout=None):
            if label == "synthesis":
                kind = workdir.name.split("-")[0]
                calls.append(kind)
                if kind == "weekly":
                    raise wt.PipelineError("panne")
            return fake_runner("claude")(prompt, workdir, label, schema, search)

        self.runners["claude"] = fail_weekly
        code = wt.main(["due", "--today", "2027-03-01", "--no-push"], pipeline=self.pipeline)
        self.assertEqual((code, calls), (1, ["weekly", "monthly"]))
        self.assertTrue(list(self.root.glob("runs/*/monthly/*.md")))

    def test_force_needs_no_push(self):
        with self.assertRaises(SystemExit):
            wt.main(["weekly", "--date", "2026-11-23", "--force"], pipeline=self.pipeline)

    def test_empty_metadata_0_of_64_warns_in_log_and_method(self):
        day = D(2026, 12, 14)
        trends = [{"url": trend_url(day, i)} for i in range(64)]
        runner = fake_runner("codex")

        def run(prompt, workdir, label, schema, search, *, timeout=None):
            if label.endswith(".trends"):
                return json.dumps({"trends": trends})
            return runner(prompt, workdir, label, schema, search)

        def checks(urls, *, budget=None):
            return {u: {**v, "x_trend": {"title": "", "description": ""}} for u, v in fake_pages(urls).items()}

        self.runners.update(dict.fromkeys(wt.PROVIDERS, run))
        self.pipeline = replace(self.pipeline, read_pages=checks)
        path = self.produce("weekly", D(2026, 12, 21))
        data = json.loads((path.parents[1] / "raw/weekly/2026-12-21/research.trends.validated.json").read_text())
        stats = data["stats"]
        self.assertEqual((stats["kept"], stats["x_trends_no_metadata"], stats["x_trends_off_topic"]), (0, 64, 0))
        self.assertIn("0/64", stats["alert"])
        self.assertIn(stats["alert"], "\n".join(self.logs))
        self.assertIn(stats["alert"], path.read_text().split("## Méthode")[1])
        self.assertEqual(data["rejected"][0]["status"], 200)

    def test_failed_or_empty_scan_does_not_block_research(self):
        for mode, warning in (("failed", "échec du relevé"), ("empty", "aucune proposition"),
                              ("partial", "claude sans réponse"), ("threshold", "1/2 pages")):
            def run(prompt, workdir, label, schema, search, *, timeout=None):
                if label.endswith(".trends"):
                    if mode == "failed":
                        raise wt.PipelineError("panne")
                    if mode == "empty":
                        return '{"trends":[]}'
                return fake_runner("codex")(prompt, workdir, label, schema, search)

            def claude(*args, timeout=None):
                if mode == "partial" and args[-1]:
                    raise wt.PipelineError("panne")
                return run(*args)

            def checks(urls, *, budget=None):
                values = fake_pages(urls)
                if mode == "threshold" and len(urls) == 2:
                    values[sorted(urls)[0]]["verdict"] = "unverifiable"
                return values

            with self.subTest(mode=mode):
                self.logs.clear()
                self.runners.update(codex=run, claude=claude)
                self.pipeline = replace(self.pipeline, read_pages=checks)
                text = self.produce("weekly", D(2026, 11, 23)).read_text()
                self.assertIn(warning, "\n".join(self.logs))
                self.assertIn(warning, text.split("## Méthode")[1])
                if mode == "partial":
                    self.assertIn("Recherche effectuée par codex.", text)
                    self.assertNotIn("claude", text.split("## L'essentiel")[0])

    def test_month_fully_covered_has_no_research(self):
        for day in (8, 15, 22):
            self.archive(self.produce("weekly", D(2027, 2, day)))
        self.archive(self.produce("weekly", D(2027, 3, 1)))

        def no_search(prompt, workdir, label, schema, search, *, timeout=None):
            self.assertFalse(search)
            return fake_runner("claude")(prompt, workdir, label, schema, search)

        self.runners.update(dict.fromkeys(wt.PROVIDERS, no_search))
        text = self.produce("monthly", D(2027, 3, 1)).read_text()
        self.assertEqual(text.count("sans recherche complémentaire"), 2)
        self.assertIn("Texte généré automatiquement par IA", text)
