"""Contrat de rédaction, rapprochement avec les pages et rendu des seules affirmations étayées."""
from __future__ import annotations

import datetime as dt
import hashlib
import re
import urllib.parse
from collections import Counter, defaultdict
from collections.abc import Callable, Iterator, Mapping
from itertools import zip_longest
from typing import cast

if __package__:
    from .domain import (Catalogue, Claim, Decision, DraftClaim, EditionSpec, Event, Page, PageInfo,
                         Source, Topic, citation_date)
    from . import event_memory as memory, sources, weekly, retrospective
else:
    from domain import (Catalogue, Claim, Decision, DraftClaim, EditionSpec, Event, Page, PageInfo,
                         Source, Topic, citation_date)
    import event_memory as memory
    import sources
    import weekly
    import retrospective

SECTIONS = {
    "weekly": weekly.SECTIONS,
    "monthly": [retrospective.CHANGES, retrospective.BRIEF, retrospective.WATCH,
                "Les tendances du mois", "Par thème", "Les chiffres du mois",
                "Ce qui monte, ce qui retombe", "À surveiller le mois prochain"],
    "yearly": [retrospective.PAIRS, retrospective.IMPACT, retrospective.YEAR,
               "Les grands sujets de l'année", retrospective.PERCEPTION, "À surveiller"],
}
KINDS = {"fait": "Fait", "annonce": "Annonce", "perception": "Perception", "impact": "Impact"}
MAX_CLAIMS = 32
MAX_PAGES = 160
MAX_BATCH_PAGES = 60
PRIVATE = re.compile(
    r"(?<![\w.-])/(?:home|Users|root|tmp|private|var|etc|opt)/|\bfile://"
    r"|[\w.+-]{1,64}@(?:[a-z0-9-]+\.)+[a-z]{2,63}\b"
    r'|(?:api[_-]?key|password|passwd|(?:access|auth|refresh)[_-]?token|secret[_-]?key)\\?["\x27]?\s*[:=]'
    r'|\b(?:token|secret)(?:\s*=|\\?["\x27]\s*:)'
    r"|\bbearer\s+[\w.~+/=-]{8,}"
    r"|\b(?:(?:gh[pousr]_|github_pat_|sk-)\w{16,}|(?:sk-(?:proj|ant)-|glpat-)[\w-]{16,})", re.I)


def contains_private(data) -> bool:
    """Contrôler les clés et valeurs avant l'échappement JSON des retours à la ligne."""
    if isinstance(data, dict):
        return any(PRIVATE.search(f'"{key}":') or contains_private(value) for key, value in data.items())
    if isinstance(data, (list, tuple)):
        return any(contains_private(value) for value in data)
    return isinstance(data, str) and bool(PRIVATE.search(data))


def digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def balanced(rows: list[dict], kind: str):
    """À priorité égale, alterner les périodes des faits, indépendamment de l'ordre du registre."""
    buckets = defaultdict(lambda: defaultdict(list))
    for row in sorted(rows, key=lambda r: (r["event_id"], r["published"], r.get("edition", ""), r.get("url", ""))):
        day = dt.date.fromisoformat(row["date"])
        period = (day.year, day.month) if kind == "yearly" else day.isocalendar()[:2] if kind == "monthly" else day
        priority = (row["status"] == "repeat", -row["importance"])
        buckets[priority][period].append(row)
    for priority in sorted(buckets):
        periods = buckets[priority]
        for turn in zip_longest(*(periods[p] for p in sorted(periods))):
            yield from (row for row in turn if row is not None)


def page_info(url: str, role: str, page: Page | None, start: str, end: str) -> PageInfo:
    """Même contrôle avant le plafond et après lecture des pages manquantes."""
    day = page.get("page_date") if page is not None else None
    text = page.get("excerpt", "")[:sources.MAX_EXCERPT] if page is not None else ""
    valid = sources.public_url(url)
    host = (urllib.parse.urlsplit(url).hostname or "").removeprefix("www.") if valid else ""
    if not valid or PRIVATE.search(url):
        state = "adresse_refusée"
    elif host in memory.X_HOSTS or host.endswith((".x.com", ".twitter.com")) or host == "t.co":
        state = "signal_X"
    elif role == "rumeur":
        state = "rumeur"
    elif page is None:
        state = "à_lire"
    elif page.get("verdict") != "ok":
        state = "indisponible"
    elif not text.strip():
        state = "vide"
    elif not day:
        state = "sans_date"
    elif not start <= day <= end:
        state = "hors_période"
    else:
        state = "lisible"
    return dict(state=state, date=day, excerpt=text, host=host)


def candidates(ed: EditionSpec, events: list[Event], topics: list[Topic], excluded: Counter[str] | None = None,
               *, pages: Mapping[str, Page] | None = None,
               weekly_context: Mapping[str, dict] | None = None) -> list[Source]:
    """Pas de lien tiré du Markdown. Chaque référence appartient à une occurrence ou un sujet d'impact."""
    pages = pages or {}
    weekly_context = weekly_context or {}
    rows: list[Source] = []
    start, end = ed.start.isoformat(), ed.end.isoformat()
    if excluded is None:
        excluded = Counter()

    def eligible(url: str, role: str) -> bool:
        state = page_info(url, role, pages.get(url), start, end)["state"]
        if state in ("à_lire", "lisible"):
            return True
        excluded[state] += 1
        return False

    def include(group: list[Source], limit: int) -> None:
        if len(group) <= MAX_BATCH_PAGES and len(rows) + len(group) <= limit:
            rows.extend(group)
        else:
            excluded["hors_plafond"] += len(group)

    # Le rang I… reste celui du sujet archivé, même si un groupe précédent ne tient pas.
    proofs: list[Source]
    for topic in topics:
        proofs, seen = [], set()
        for evidence in topic["evidence"]:
            url, role = evidence["url"], evidence["role"]
            if not (start <= evidence["date"] <= end and role in ("impact", "perception") and eligible(url, role)):
                continue
            key = (role, memory.article(url))
            if key not in seen:
                seen.add(key)
                proofs.append(dict(group=topic["group"], origin="impact", role=role,
                                   url=url, hint=topic["topic"][:160]))
        include(proofs, min(120, MAX_PAGES) if events else MAX_PAGES)

    archives = []
    for event in events:
        items = [i for i in event["items"] if start <= i["date"] <= end]
        if not items or event["status"] == "repeat":
            continue
        group = f'{event["event_id"]}/{event["edition"]}/{event["published"]}'
        kinds = {v["kind"] for item in items for v in [item, *item["observations"]]}
        role = "rumeur" if "rumeur" in kinds else "annonce" if "annonce" in kinds else "source"
        lead = min(items, key=lambda i: (-i["importance"], i["date"]))
        proofs, seen = [], set()
        for item in items:
            for url in [item["url"], *item["other_urls"]]:
                if not eligible(url, role):
                    continue
                key = memory.article(url)
                if key in seen:
                    continue
                seen.add(key)
                extra = {}
                if ed.kind == "weekly":
                    info = weekly_context.get(event["event_id"], {})
                    extra = dict(importance=lead["importance"], **weekly.page_context(info, url))
                proofs.append(dict(group=group, origin=event["status"], url=url, role=role,
                                   hint=item["title"][:160], conflicts=list(event["conflicts"]), **extra))
        if proofs:
            archives.append(dict(event, date=lead["date"], importance=lead["importance"], proofs=proofs))
    for event in balanced(archives, ed.kind):
        include(event["proofs"], MAX_PAGES)
    return rows


def catalogue(rows: list[Source], pages: Mapping[str, Page], start: str, end: str) -> Catalogue:
    missing: Page = {"verdict": "dead", "page_date": None}
    return {f"P{i}": {**row, **page_info(row["url"], row["role"], pages.get(row["url"], missing), start, end)}
            for i, row in enumerate(rows, 1)}


def audit_sources(pool: Catalogue) -> dict:
    return {key: {**{k: row[k] for k in ("group", "role", "origin", "date", "state")},
                  "url_sha256": digest(row["url"]), "excerpt_sha256": digest(row["excerpt"])}
            for key, row in pool.items()}


def numbers(text: str) -> set[str]:
    # Garder les milliers ensemble, y compris les espaces insécables et la notation anglaise.
    text = re.sub(r"(?<![\d.,])([1-9]\d{0,2}(?:[ ,\u00a0\u202f]\d{3})+)(?!\d)",
                  lambda m: re.sub(r"\D", "", m[0]), text)
    text = re.sub(r"\s+%", "%", text.replace(",", "."))
    # Distinguer « 10-20 » et « 10 - 20 » d'un signe accolé comme dans « T2 -1 % ».
    text = re.sub(r"(?<=[\d%])(?:-|\s+-\s+)(?=\d)", " ", text)
    return {("-" if minus else "") + value
            for minus, value in re.findall(r"(?:((?<!\w)-|−)\s*)?(\d+(?:\.\d+)*%?)", text)}


def parse_claim(row: object, edition: str, pool: Catalogue, emoji: re.Pattern,
                normalize: Callable[[str], str] | None) -> Claim:
    if not isinstance(row, dict) or set(row) != {"section", "text", "kind", "group", "refs"}:
        raise ValueError("structure invalide")
    text, refs, kind = row["text"], row["refs"], row["kind"]
    if not isinstance(kind, str) or not isinstance(text, str):
        raise ValueError("structure invalide")
    if normalize:
        text = normalize(text).replace("\u00a0", " ").replace("\u202f", " ")
    sections = SECTIONS[edition]
    if edition == "monthly":
        sections = sections + retrospective.THREADS
    if (row["section"] not in sections or kind not in KINDS
            or not 10 <= len(text) <= 420 or text != text.strip()
            or not text.isprintable() or emoji.search(text) or PRIVATE.search(text)
            or re.search(r"[<>\[\]\\`*#~|&]|://|www\.", text, re.I)):
        raise ValueError("texte ou rubrique invalide")
    if (not isinstance(refs, list) or not 1 <= len(refs) <= 3
            or not all(isinstance(r, str) for r in refs) or len(set(refs)) != len(refs)
            or any(r not in pool or pool[r]["group"] != row["group"] for r in refs)):
        raise ValueError("référence étrangère")
    roles = {pool[r]["role"] for r in refs}
    if (any(pool[r]["state"] != "lisible" for r in refs)
            or (kind in ("impact", "perception") and (edition != "yearly" or roles != {kind}))
            or (kind == "fait" and roles != {"source"})
            or (kind == "annonce" and not roles <= {"source", "annonce"})
            or row["section"] in (retrospective.CHANGES, retrospective.PAIRS)
            or (row["section"] == "Impact constaté") != (kind == "impact")
            or (row["section"] == "Perceptions initiales") != (kind == "perception")):
        raise ValueError("rôle de preuve incompatible")
    # Toutes les clés sont contrôlées. Conserver leur ordre dans le prompt de vérification.
    return cast(Claim, dict(row, text=text))


def parse_draft(data: object, edition: str, pool: Catalogue, emoji: re.Pattern,
                rejected: list[dict] | None = None, normalize: Callable[[str], str] | None = None) -> list[DraftClaim]:
    if not isinstance(data, dict) or set(data) != {"claims"} or not isinstance(data["claims"], list):
        raise ValueError("objet claims attendu")
    if not 1 <= len(data["claims"]) <= MAX_CLAIMS:
        raise ValueError("nombre d'affirmations invalide")
    draft: list[DraftClaim] = []
    for i, row in enumerate(data["claims"], 1):
        try:
            claim = parse_claim(row, edition, pool, emoji, normalize)
            # Les rubriques historiques restent lisibles uniquement lors du rejeu Git.
            if edition in retrospective.INPUTS and claim["section"] not in retrospective.INPUTS[edition]:
                raise ValueError("ancienne rubrique")
        except ValueError as exc:
            if rejected is None:
                raise
            rejected.append(dict(id=f"A{i}", reason=str(exc)))
        else:
            draft.append({**claim, "id": f"A{i}"})
    return draft


def batches(draft: list[DraftClaim], usable: Catalogue) -> Iterator[list[DraftClaim]]:
    """Ne pas couper les preuves d'un groupe pour tenir dans le contexte."""
    sizes = Counter(p["group"] for p in usable.values())
    batch, groups = [], set()
    for block in retrospective.blocks(draft):
        combined = {c["group"] for c in block}
        if len(block) > 8 or sum(sizes[g] for g in combined) > MAX_BATCH_PAGES:
            raise ValueError("groupe trop volumineux")
        if len(batch) + len(block) > 8 or sum(sizes[g] for g in groups | combined) > MAX_BATCH_PAGES:
            yield batch
            batch, groups = [], set()
        batch.extend(block)
        groups.update(combined)
    if batch:
        yield batch


def decisions(batch: list[DraftClaim], response: object, pool: Catalogue) -> list[Decision]:
    """Une décision complète par affirmation. Aucune citation libre du vérificateur n'est publiée."""
    if not isinstance(response, dict) or set(response) != {"decisions"}:
        raise ValueError("objet decisions attendu")
    results = response["decisions"]
    if not isinstance(results, list) or len(results) != len(batch):
        raise ValueError("contrôle incomplet")
    audit: list[Decision] = []
    for claim, result in zip(batch, results):
        verdict = result["verdict"]
        if (set(result) != {"id", "verdict", "sensitive", "proofs"} or not isinstance(result["proofs"], list)
                or result["id"] != claim["id"] or type(result["sensitive"]) is not bool
                or verdict not in ("appuyé", "contredit", "insuffisant", "rumeur", "hors_période")):
            raise ValueError("décision invalide")
        proofs = result["proofs"]
        for proof in proofs:
            if (not isinstance(proof, dict) or set(proof) != {"ref", "quote", "role"}
                    or not isinstance(proof["quote"], str) or not isinstance(proof["ref"], str)
                    or proof["role"] not in ("primaire", "indépendante", "reprise")):
                raise ValueError("preuve invalide")
        roles, passages = {}, {}
        if verdict == "appuyé":
            if [p["ref"] for p in proofs] != claim["refs"]:
                raise ValueError("contrôle des références incomplet")
            for proof in proofs:
                ref, quote, role = proof["ref"], proof["quote"], proof["role"]
                page = pool[ref]
                roles[ref] = role
                if not 12 <= len(quote) <= 300 or quote not in page["excerpt"]:
                    verdict = "passage_introuvable"
                else:
                    passages[ref] = digest(quote)
                    if not numbers(claim["text"]) <= numbers(quote):
                        verdict = "chiffre_absent"
            if verdict == "appuyé" and (result["sensitive"] or claim["kind"] == "impact"):
                # L'indépendance éditoriale est évaluée sur le contenu, jamais inférée du nombre de liens.
                if not any(pool[a]["host"] != pool[b]["host"] and pool[a]["excerpt"] != pool[b]["excerpt"]
                           for a in roles if roles[a] == "primaire"
                           for b in roles if roles[b] == "indépendante"):
                    verdict = "corroboration_absente"
        sentence = re.sub(r"\b(?:(?:[A-Z]\.)+|(?:Dr|Pr|vs)\.) ", " ", claim["text"])
        if verdict == "appuyé" and re.search(r"[.!?] +[A-ZÀ-ÖØ-ÞŒ]", sentence):
            verdict = "plusieurs_phrases"
        audit.append({"id": claim["id"], "group": claim["group"], "kind": claim["kind"],
                      "refs": claim["refs"], "section": claim["section"],
                      "text_sha256": digest(claim["text"]), "verdict": verdict,
                      "sensitive": result["sensitive"], "roles": roles, "passages_sha256": passages})
    return audit


def render_line(claim: Claim, pool: Catalogue) -> str:
    links = []
    for ref in claim["refs"]:
        page = pool[ref]
        day = "/".join(reversed(citation_date(page).split("-")))
        links.append(f'[{page["host"]}]({page["url"]}), {day}')
    return f'- **{KINDS[claim["kind"]]}** : {claim["text"]} ({" · ".join(links)})'


def render_verified(edition: str, draft: list[DraftClaim], audit: list[Decision], pool: Catalogue) -> tuple[str, str]:
    decisions = {d["id"]: d for d in audit}
    selected = [c for c in draft if decisions[c["id"]]["verdict"] == "appuyé"]
    rendered = {c["id"]: render_line(c, pool) for c in selected}
    if edition == "weekly":
        selected = weekly.select(draft, audit, pool, rendered)
    else:
        selected = sorted(retrospective.select(draft, audit, pool),
                          key=lambda c: SECTIONS[edition].index(c["section"]))
    sections = {s: [] for s in SECTIONS[edition]}
    groups, urls, impacts = set(), set(), set()
    for position, claim in enumerate(selected, 1):
        name = claim["section"]
        lines = sections[name]
        line = rendered[claim["id"]]
        decisions[claim["id"]].update(published_section=name, position=position)
        if edition == "weekly" and name == weekly.DOSSIERS and claim["group"] in groups:
            line = "  " + line
        if name in (retrospective.CHANGES, retrospective.PAIRS):
            if claim["continued"]:
                line = "  " + line
            elif lines:
                lines.append("")
        lines.append(line)
        groups.add(claim["group"])
        urls.update(memory.article(pool[r]["url"]) for r in claim["refs"])
        if claim["kind"] == "impact":
            impacts.add(claim["group"])
    counts = Counter(d["verdict"] for d in audit)
    summary = (f"{len(selected)}/{len(draft)} affirmation(s) retenue(s), {len(groups)} groupe(s), "
               f"{len(urls)} page(s) citée(s). Décisions : "
               + ", ".join(f"{key} ({n})" for key, n in sorted(counts.items())) + ".")
    if len(groups) < 5 or len(urls) < 5 or (edition == "yearly" and not impacts):
        raise ValueError("appui insuffisant : " + summary)
    return "\n\n".join(f"## {name}\n\n" + "\n".join(lines)
                       for name, lines in sections.items() if lines), summary
