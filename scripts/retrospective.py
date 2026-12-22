"""Composition des bilans à partir des seules phrases vérifiées."""
from __future__ import annotations

from collections import defaultdict

if __package__:
    from . import event_memory as memory
else:
    import event_memory as memory

THREADS = [f"Fil {n}" for n in range(1, 13)]
CHANGES = "Évolutions du mois"
WATCH = "Engagements à suivre"
BRIEF = "Le mois en bref"
PAIRS = "Attentes et effets observés"
PERCEPTION = "Perceptions initiales"
IMPACT = "Impact constaté"
YEAR = "L'année en bref"
INPUTS = {"monthly": [*THREADS, BRIEF, WATCH], "yearly": [PERCEPTION, IMPACT, YEAR]}


def blocks(draft):
    """Un rapprochement doit être examiné en entier par le même vérificateur."""
    blocks = defaultdict(list)
    for index, row in enumerate(draft):
        if row.get("section") in THREADS:
            key = row["section"]
        elif row.get("kind") in ("impact", "perception"):
            key = row["group"]
        else:
            key = index
        blocks[key].append(row)
    return blocks.values()


def select(draft, audit, pool):
    decisions = {d["id"]: d for d in audit}
    for decision in audit:
        decision["published_section"] = None
    unique = {}
    for row in draft:
        decision = decisions[row["id"]]
        if decision["verdict"] != "appuyé":
            continue
        if row["section"] == WATCH and (row["kind"] != "annonce" or
                                       "primaire" not in decision["roles"].values()):
            continue
        unique.setdefault(row["text"].casefold().rstrip("."), row)

    def date(row):
        return min(pool[r]["date"] for r in row["refs"])

    def pages(row):
        return {memory.article(pool[r]["url"]) for r in row["refs"]}

    selected = []
    for rows in blocks(unique.values()):
        first = rows[0]
        if first["section"] in THREADS:
            rows.sort(key=date)
            # Une nouvelle date de reprise du même article ne suffit pas.
            if any(date(a) < date(b) and pages(a).isdisjoint(pages(b)) for a in rows for b in rows):
                selected.extend(dict(r, section=CHANGES, continued=i > 0) for i, r in enumerate(rows))
            else:
                selected.extend(dict(r, section=BRIEF) for r in rows)
        elif first["kind"] in ("perception", "impact"):
            effects = sorted((r for r in rows if r["kind"] == "impact"), key=date)
            if not effects:
                continue
            expectations = sorted((r for r in rows if r["kind"] == "perception" and
                                   max(pool[p]["date"] for p in r["refs"]) < date(effects[0])), key=date)
            if expectations:
                selected.extend(dict(r, section=PAIRS, continued=i > 0)
                                for i, r in enumerate(expectations + effects))
            else:
                selected.extend(effects)
        else:
            selected.append(first)
    return selected
