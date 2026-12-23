"""Choix éditoriaux de l'hebdo, appliqués après le contrôle individuel des phrases."""
from __future__ import annotations

from collections import defaultdict

if __package__:
    from .domain import Catalogue, Decision, DraftClaim, Event
    from . import event_memory as memory
else:
    from domain import Catalogue, Decision, DraftClaim, Event
    import event_memory as memory

TOP, DOSSIERS, SHORT, FOLLOW, CHECK, WATCH = (
    "L'essentiel", "Dossiers de la semaine", "En bref", "On en avait parlé", "Bruit et réalité", "À surveiller")
SECTIONS = [TOP, DOSSIERS, SHORT, FOLLOW, CHECK, WATCH]
MAX_WORDS = 1800


def context(event: Event, history: list[Event], end: str) -> dict:
    """Contexte de comparaison uniquement, sans ajouter de référence aux preuves actuelles."""
    prior = [e for e in history if e["published"] < event["published"]]
    known = {memory.article(u) for e in prior for i in e["items"] for u in [i["url"], *i["other_urls"]]}
    variants = [v for i in event["items"] for v in i["observations"] if v["date"] <= end]
    # Une observation sans date ne doit ni effacer une échéance ni réactiver une attente échue.
    dates = {v["due_date"] for v in variants if v.get("due_date")}
    pending = {}
    if "due_date" not in event["conflicts"] and all(day > end for day in dates):
        for v in variants:
            if v.get("follow_up") and (not dates or v["due_date"]):
                pending[memory.article(v["url"])] = {"follow_up": v["follow_up"], "due_date": v["due_date"]}
    return {"previous": memory.previous(prior) if prior else None, "known": known,
            "development": [v["development"] for v in variants if v.get("development")],
            "pending": pending}


def page_context(info: dict, url: str) -> dict:
    key = memory.article(url)
    return {"previous": info.get("previous"), "development": info.get("development", []),
            "fresh": key not in info.get("known", ()), "pending": info.get("pending", {}).get(key)}


def eligible(claim: DraftClaim, decision: Decision, pool: Catalogue) -> bool:
    pages = [pool[r] for r in claim["refs"]]
    page = pages[0]
    prior = page.get("previous") or {}
    if page["origin"] == "update":
        if not prior or not all(p["fresh"] and memory.specific(p["url"]) for p in pages):
            return False
        if claim["text"].casefold().rstrip(".") in {t.casefold().rstrip(".") for t in prior["coverage"]}:
            return False
    if claim["section"] == FOLLOW:
        return page["origin"] == "update" and bool(prior["coverage"])
    if claim["section"] == WATCH:
        return (claim["kind"] == "annonce" and bool(page.get("pending"))
                and decision["roles"][claim["refs"][0]] == "primaire")
    if claim["section"] == CHECK:
        return claim["kind"] == "fait" and bool({"primaire", "indépendante"} & set(decision["roles"].values()))
    return True


def select(draft: list[DraftClaim], audit: list[Decision], pool: Catalogue, lines: dict[str, str]) -> list[DraftClaim]:
    """Une seule place par événement. Une phrase de dossier isolée reste publiable."""
    decisions = {d["id"]: d for d in audit}
    groups: defaultdict[str, list[DraftClaim]] = defaultdict(list)
    seen = set()
    for claim in draft:
        decision = decisions[claim["id"]]
        decision["published_section"] = None
        if decision["verdict"] != "appuyé" or not eligible(claim, decision, pool):
            continue
        key = claim["text"].casefold().rstrip(".")
        if key not in seen:
            groups[claim["group"]].append(claim)
            seen.add(key)

    def priority(rows):
        page = pool[rows[0]["refs"][0]]
        return -page.get("importance", 0), rows[0]["section"] != TOP

    sections: dict[str, list[list[DraftClaim]]] = {s: [] for s in SECTIONS}
    words = 0
    for rows in sorted(groups.values(), key=priority):
        first = rows[0]
        section = first["section"]
        entry = [first]
        dossier = [r for r in rows if r["section"] == DOSSIERS]
        if section == DOSSIERS and len(dossier) >= 2 and len(sections[DOSSIERS]) < 3:
            entry = dossier[:4]
        elif section not in (FOLLOW, WATCH, CHECK):
            section = TOP if len(sections[TOP]) < 5 else SHORT
            if section == SHORT and len(sections[SHORT]) >= 15:
                continue
        # Compte conservateur incluant les titres, le balisage et les références.
        size = sum(len(lines[r["id"]].split()) for r in entry)
        if not sections[section]:
            size += len(section.split()) + 1
        if words + size <= MAX_WORDS:
            words += size
            sections[section].append(entry)

    return [{**row, "section": name} for name, entries in sections.items() for entry in entries for row in entry]


def remember(events: list[Event], selected: list[DraftClaim], pool: Catalogue) -> None:
    by_id = {e["event_id"]: e for e in events}
    for claim in selected:
        event = by_id[claim["group"].split("/")[0]]
        event.setdefault("coverage", []).append({k: claim[k] for k in ("id", "section", "text")})
        if claim["section"] == WATCH:
            pending = pool[claim["refs"][0]]["pending"]
            assert pending is not None  # Vérifié par eligible.
            event["watch"] = pending
