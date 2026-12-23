"""Composition des bilans à partir des seules phrases vérifiées."""
from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable

if __package__:
    from .domain import Catalogue, Decision, DraftClaim, citation_date
    from . import event_memory as memory
else:
    from domain import Catalogue, Decision, DraftClaim, citation_date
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


def blocks(draft: Iterable[DraftClaim]) -> Iterable[list[DraftClaim]]:
    """Un rapprochement doit être examiné en entier par le même vérificateur."""
    blocks: defaultdict[str | int, list[DraftClaim]] = defaultdict(list)
    for index, row in enumerate(draft):
        if row.get("section") in THREADS:
            key = row["section"]
        elif row.get("kind") in ("impact", "perception"):
            key = row["group"]
        else:
            key = index
        blocks[key].append(row)
    return blocks.values()


def select(draft: list[DraftClaim], audit: list[Decision], pool: Catalogue) -> list[DraftClaim]:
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
        return min(citation_date(pool[r]) for r in row["refs"])

    def pages(row):
        return {memory.article(pool[r]["url"]) for r in row["refs"]}

    selected: list[DraftClaim] = []
    for rows in blocks(unique.values()):
        first = rows[0]
        if first["section"] in THREADS:
            rows.sort(key=date)
            # Une nouvelle date de reprise du même article ne suffit pas.
            if any(date(a) < date(b) and pages(a).isdisjoint(pages(b)) for a in rows for b in rows):
                selected.extend({**r, "section": CHANGES, "continued": i > 0} for i, r in enumerate(rows))
            else:
                selected.extend({**r, "section": BRIEF} for r in rows)
        elif first["kind"] in ("perception", "impact"):
            effects = sorted((r for r in rows if r["kind"] == "impact"), key=date)
            if not effects:
                continue
            expectations = sorted((r for r in rows if r["kind"] == "perception" and
                                   max(citation_date(pool[p]) for p in r["refs"]) < date(effects[0])), key=date)
            if expectations:
                selected.extend({**r, "section": PAIRS, "continued": i > 0}
                                for i, r in enumerate(expectations + effects))
            else:
                selected.extend(effects)
        else:
            selected.append(first)
    return selected
