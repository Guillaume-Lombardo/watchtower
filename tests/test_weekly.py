"""Hiérarchie et budget de lecture après le contrôle contradictoire."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from test_claims import event as sample_event  # noqa: E402
from watchtower import claims, memory, weekly as w  # noqa: E402


class WeeklyTests(unittest.TestCase):
    def setUp(self):
        self.draft, self.audit, self.pool = [], [], {}

    def add(self, section=w.SHORT, event=None, verdict="appuyé", importance=3, words=40, **page):
        i = len(self.draft) + 1
        ref = f"P{i}"
        group = f"E-{event or i}/weekly/2026-12-21"
        text = f"Le projet {i} publie " + "les " * (words - 5) + "résultats."
        self.pool[ref] = {**dict(group=group, importance=importance, origin="new", fresh=True,
                                 url=f"https://source.example/{i}", host="source.example", date="2026-12-15"), **page}
        self.draft.append(dict(id=f"A{i}", group=group, text=text, section=section,
                               kind="annonce" if section == w.WATCH else "fait", refs=[ref]))
        self.audit.append(dict(id=f"A{i}", verdict=verdict, roles={ref: "primaire"}))
        return self.draft[-1]

    def render(self):
        body, summary = claims.render_verified("weekly", self.draft, self.audit, self.pool)
        self.assertLessEqual(len(body.split()), 1800)
        published = sorted((d for d in self.audit if d["published_section"]), key=lambda d: d["position"])
        self.assertEqual(len(published), body.count("](https://"))
        self.assertIn(f"{len(published)}/{len(self.draft)} affirmation", summary)
        for pos, decision in enumerate(published, 1):
            self.assertEqual(decision["position"], pos)
            index = int(decision["id"][1:]) - 1
            self.assertIn(self.draft[index]["text"], body)
            self.assertIn(f"](https://source.example/{index + 1}), 15/12/2026", body)
        return body

    def rich(self, words=42):
        for i in range(5):
            self.add(w.TOP, words=words)
        for event in ("a", "b", "c"):
            for i in range(3):
                self.add(w.DOSSIERS, event, words=words)
        for i in range(15):
            self.add(words=words)
        self.add(w.FOLLOW, origin="update", previous={"coverage": ["Une promesse."]}, words=words)
        self.add(w.CHECK, words=words)
        self.add(w.WATCH, pending={"follow_up": "Ouverture", "due_date": ""}, words=words)

    def test_rich_week_groups_links_and_size(self):
        self.rich()
        body = self.render()
        self.assertGreaterEqual(len(body.split()), 1200)
        self.assertEqual([s[3:] for s in body.splitlines() if s.startswith("## ")], w.SECTIONS)
        self.assertEqual([sum(line.startswith("- ") for line in part.splitlines())
                          for part in body.split("## ")[1:]], [5, 3, 15, 1, 1, 1])
        self.assertEqual(body.count("\n  - "), 6)

    def test_ceiling_keeps_whole_entries_and_drops_links_from_audit_selection(self):
        self.rich(words=90)
        body = self.render()
        self.assertGreater(len(body.split()), 1600)
        self.assertNotIn("https://source.example/32", body)
        self.assertIsNone(self.audit[-1]["published_section"])

    def test_eleven_of_thirty_one_reranked_after_rejections(self):
        for i in range(20):
            self.add(w.TOP, verdict="insuffisant", importance=5)
        self.add(w.DOSSIERS)
        for i in range(9):
            self.add()
        best = self.add(importance=5)
        body = self.render()
        self.assertLess(len(body.split()), 650)
        self.assertIn(best["text"], body.splitlines()[2])
        self.assertEqual(body.split("## En bref")[0].count("- **"), 5)
        self.assertEqual(body.count("## "), 2)
        self.assertNotIn("https://source.example/1)", body)
        self.assertEqual(self.audit[20]["published_section"], w.TOP)

    def test_missing_date_neither_erases_nor_reopens_a_deadline(self):
        lead = memory.observation({"date": "2026-12-15", "follow_up": "Ouverture"},
                                  "test", "https://source.example/atlas", [])
        for day in ("2027-02-15", "2026-12-20"):
            dated = lead.copy()
            dated["due_date"] = day
            for variants in ([lead, dated], [dated, lead]):
                group = sample_event(1, "2026-12-21")
                group["items"][0]["observations"] = variants
                info = w.context(group, [], "2026-12-20")
                pending = w.page_context(info, lead["url"])["pending"]
                if day == "2027-02-15":
                    self.assertEqual(pending["due_date"], day)
                else:
                    self.assertIsNone(pending)

    def test_duplicate_and_unsupported_sections_do_not_fill_the_threshold(self):
        for i in range(4):
            self.add()
        self.add(w.TOP, 1)
        self.add(w.DOSSIERS, 1)
        self.add()["text"] = self.draft[0]["text"]
        self.add(w.WATCH)
        self.add(w.FOLLOW)
        self.add(w.FOLLOW, origin="update", previous={"coverage": []})
        self.add(w.FOLLOW, origin="update", fresh=False, previous={"coverage": ["Avant"]})
        self.add(w.FOLLOW, origin="update", previous={"coverage": ["Déjà dit"]})["text"] = "Déjà dit."
        self.add(w.CHECK)
        self.audit[-1]["roles"] = {"P13": "reprise"}
        with self.assertRaisesRegex(ValueError, "4/13"):
            self.render()
        self.add()
        body = self.render()
        self.assertEqual(body.count("## "), 1)
        self.assertEqual(body.count("](https://"), 5)
