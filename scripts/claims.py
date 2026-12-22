"""Contrat de rédaction, rapprochement avec les pages et rendu des seules affirmations étayées."""
from __future__ import annotations

import hashlib
import re
import urllib.parse
from collections import Counter

if __package__:
    from . import event_memory as memory, sources, weekly
else:
    import event_memory as memory, sources, weekly

SECTIONS = {
    "weekly": weekly.SECTIONS,
    "monthly": ["Le mois en bref", "Les tendances du mois", "Par thème", "Les chiffres du mois",
                "Ce qui monte, ce qui retombe", "À surveiller le mois prochain"],
    "yearly": ["L'année en bref", "Les grands sujets de l'année", "Perceptions initiales",
               "Impact constaté", "À surveiller"],
}
KINDS = {"fait": "Fait", "annonce": "Annonce", "perception": "Perception", "impact": "Impact"}
MAX_CLAIMS = 32
MAX_PAGES = 160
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


def candidates(ed, events: list[dict], topics: list[dict]) -> list[dict]:
    """Pas de lien tiré du Markdown. Chaque référence appartient à une occurrence ou un sujet d'impact."""
    rows = []
    start, end = ed.start.isoformat(), ed.end.isoformat()
    for topic in topics:
        seen = set()
        for evidence in topic["evidence"]:
            key = (evidence["role"], memory.article(evidence["url"]))
            if start <= evidence["date"] <= end and evidence["role"] in ("impact", "perception") and key not in seen:
                seen.add(key)
                rows.append(dict(group=topic["group"], origin="impact", role=evidence["role"],
                                 url=evidence["url"], hint=topic["topic"][:160]))
    # Réserver de la place aux archives même si la recherche annuelle sature le catalogue.
    if events:
        rows = rows[:120]
    ranked = sorted(events, key=lambda e: -max(i["importance"] for i in e["items"]))
    for event in ranked:
        if event["status"] == "repeat":
            continue
        group = f'{event["event_id"]}/{event["edition"]}/{event["published"]}'
        items = [i for i in event["items"] if start <= i["date"] <= end]
        kinds = {v["kind"] for item in items for v in [item, *item["observations"]]}
        role = "rumeur" if "rumeur" in kinds else "annonce" if "annonce" in kinds else "source"
        seen = set()
        for item in items:
            for url in [item["url"], *item["other_urls"]]:
                key = memory.article(url)
                if key in seen:
                    continue
                seen.add(key)
                extra = {}
                if ed.kind == "weekly":
                    info = ed.weekly_context.get(event["event_id"], {})
                    extra = dict(importance=max(i["importance"] for i in items), **weekly.page_context(info, url))
                rows.append(dict(group=group, origin=event["status"], url=url, role=role,
                                 hint=item["title"][:160], conflicts=list(event["conflicts"]), **extra))
    return rows[:MAX_PAGES]


def catalogue(rows: list[dict], pages: dict, start: str, end: str) -> dict:
    result = {}
    for i, row in enumerate(rows, 1):
        url = row["url"]
        page = pages.get(url, {})
        day = page.get("page_date")
        text = page.get("excerpt", "")[:sources.MAX_EXCERPT]
        valid = sources.public_url(url)
        host = (urllib.parse.urlsplit(url).hostname or "").removeprefix("www.") if valid else ""
        if not valid or PRIVATE.search(url):
            state = "adresse_refusée"
        elif host in memory.X_HOSTS or host.endswith((".x.com", ".twitter.com")) or host == "t.co":
            state = "signal_X"
        elif row["role"] == "rumeur":
            state = "rumeur"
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
        result[f"P{i}"] = {**row, "state": state, "date": day, "excerpt": text, "host": host}
    return result


def audit_sources(pool: dict) -> dict:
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


def parse_draft(data: dict, edition: str, pool: dict, emoji: re.Pattern) -> list[dict]:
    if not isinstance(data, dict) or set(data) != {"claims"} or not isinstance(data["claims"], list):
        raise ValueError("objet claims attendu")
    if not 1 <= len(data["claims"]) <= MAX_CLAIMS:
        raise ValueError("nombre d'affirmations invalide")
    draft = []
    for i, row in enumerate(data["claims"], 1):
        if not isinstance(row, dict) or set(row) != {"section", "text", "kind", "group", "refs"}:
            raise ValueError("structure invalide")
        text, refs, kind = row["text"], row["refs"], row["kind"]
        if (row["section"] not in SECTIONS[edition] or kind not in KINDS
                or not isinstance(text, str) or not 10 <= len(text) <= 420 or text != text.strip()
                or not text.isprintable() or emoji.search(text) or PRIVATE.search(text)
                or re.search(r"[<>\[\]\\`*#~|&]|://|www\.", text, re.I)):
            raise ValueError("texte ou rubrique invalide")
        if (not isinstance(refs, list) or not 1 <= len(refs) <= 3 or len(set(refs)) != len(refs)
                or any(r not in pool or pool[r]["group"] != row["group"] for r in refs)):
            raise ValueError("référence étrangère")
        roles = {pool[r]["role"] for r in refs}
        if (any(pool[r]["state"] != "lisible" for r in refs)
                or (kind in ("impact", "perception") and (edition != "yearly" or roles != {kind}))
                or (kind == "fait" and roles != {"source"})
                or (kind == "annonce" and not roles <= {"source", "annonce"})
                or (row["section"] == "Impact constaté") != (kind == "impact")
                or (row["section"] == "Perceptions initiales") != (kind == "perception")):
            raise ValueError("rôle de preuve incompatible")
        draft.append(dict(row, id=f"A{i}"))
    return draft


def batches(draft: list[dict], usable: dict):
    """Ne pas couper les preuves d'un groupe pour tenir dans le contexte."""
    sizes = Counter(p["group"] for p in usable.values())
    batch, groups = [], set()
    for claim in draft:
        group = claim["group"]
        if sizes[group] > 60:
            raise ValueError("groupe trop volumineux")
        if len(batch) == 8 or sum(sizes[g] for g in groups | {group}) > 60:
            yield batch
            batch, groups = [], set()
        batch.append(claim)
        groups.add(group)
    if batch:
        yield batch


def decisions(batch: list[dict], response: dict, pool: dict) -> list[dict]:
    """Une décision complète par affirmation. Aucune citation libre du vérificateur n'est publiée."""
    if not isinstance(response, dict) or set(response) != {"decisions"}:
        raise ValueError("objet decisions attendu")
    results = response["decisions"]
    if not isinstance(results, list) or len(results) != len(batch):
        raise ValueError("contrôle incomplet")
    audit = []
    for claim, result in zip(batch, results):
        verdict = result["verdict"]
        if (set(result) != {"id", "verdict", "sensitive", "proofs"} or not isinstance(result["proofs"], list)
                or result["id"] != claim["id"] or type(result["sensitive"]) is not bool
                or verdict not in ("appuyé", "contredit", "insuffisant", "rumeur", "hors_période")):
            raise ValueError("décision invalide")
        proofs = result["proofs"]
        roles, passages = {}, {}
        if verdict == "appuyé":
            if [p["ref"] for p in proofs] != claim["refs"]:
                raise ValueError("contrôle des références incomplet")
            for proof in proofs:
                ref, quote, role = proof["ref"], proof["quote"], proof["role"]
                page = pool[ref]
                if set(proof) != {"ref", "quote", "role"} or role not in ("primaire", "indépendante", "reprise"):
                    raise ValueError("type de source invalide")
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
        audit.append({**{k: claim[k] for k in ("id", "group", "kind", "refs", "section")},
                      "text_sha256": digest(claim["text"]), "verdict": verdict,
                      "sensitive": result["sensitive"], "roles": roles, "passages_sha256": passages})
    return audit


def render_line(claim: dict, pool: dict) -> str:
    links = []
    for ref in claim["refs"]:
        page = pool[ref]
        day = "/".join(reversed(page["date"].split("-")))
        links.append(f'[{page["host"]}]({page["url"]}), {day}')
    return f'- **{KINDS[claim["kind"]]}** : {claim["text"]} ({" · ".join(links)})'


def render_verified(edition: str, draft: list[dict], audit: list[dict], pool: dict) -> tuple[str, str]:
    decisions = {d["id"]: d for d in audit}
    selected = [c for c in draft if decisions[c["id"]]["verdict"] == "appuyé"]
    rendered = {c["id"]: render_line(c, pool) for c in selected}
    if edition == "weekly":
        selected = weekly.select(draft, audit, pool, rendered)
    else:
        # Conserver le verdict de chaque proposition, mais ne compter que la
        # première occurrence étayée de chaque phrase, toutes rubriques confondues.
        for decision in audit:
            decision["published_section"] = None
        unique = {}
        for claim in selected:
            unique.setdefault(claim["text"].casefold().rstrip("."), claim)
        selected = sorted(unique.values(), key=lambda c: SECTIONS[edition].index(c["section"]))
    sections = {s: [] for s in SECTIONS[edition]}
    groups, urls, impacts = set(), set(), set()
    for position, claim in enumerate(selected, 1):
        name = claim["section"]
        lines = sections[name]
        line = rendered[claim["id"]]
        decisions[claim["id"]].update(published_section=name, position=position)
        if edition == "weekly" and name == weekly.DOSSIERS and claim["group"] in groups:
            line = "  " + line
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
