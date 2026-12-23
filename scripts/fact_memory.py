"""Chronologie privée dérivée des publications Git. Aucun accès réseau ni rédaction."""
from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import sys
from collections import Counter, defaultdict
from itertools import zip_longest
from pathlib import Path
from typing import NamedTuple
from zoneinfo import ZoneInfo

if __package__:
    from .domain import EditionSpec
    from .git_publication import ensure_runs
    from .git_repository import History, Repository
    from .watchtower_config import GIT_TIMEOUT, ROOT, RUNS
    from . import claims, event_memory as memory, private_store, weekly, retrospective, publication_audit, rendering
else:
    from domain import EditionSpec
    from git_publication import ensure_runs
    from git_repository import History, Repository
    from watchtower_config import GIT_TIMEOUT, ROOT, RUNS
    import claims
    import event_memory as memory
    import private_store
    import weekly
    import retrospective
    import publication_audit
    import rendering

KINDS = ("weekly", "monthly", "yearly")
EDITION = re.compile(r"(weekly|monthly|yearly)/(\d{4}-\d\d-\d\d)_ai-\1\.md")
HASH = re.compile("[0-9a-f]{64}")


class Edition(NamedTuple):
    day: str
    rank: int
    markdown: str
    files: dict[str, str]

    @property
    def origin(self) -> str:
        return f"{KINDS[self.rank]}/{self.day}"


def manifest(history: History, today: str, *, before=None) -> list[Edition]:
    """Ordre de publication et identifiants Git de toutes les entrées du rejeu."""
    folders = defaultdict(dict)
    paths = []
    for path, blob in history.blobs.items():
        if match := EDITION.fullmatch(path):
            kind, day = match.groups()
            rank = KINDS.index(kind)
            if day <= today and (not before or (day, rank) < before):
                paths.append((day, rank, blob))
        elif path.startswith("raw/") and path.count("/") == 3:
            _, kind, day, name = path.split("/")
            folders[kind, day][name] = blob
    return [Edition(day, rank, blob, folders[KINDS[rank], day]) for day, rank, blob in sorted(paths)]


def metadata(history: History, ed: Edition):
    markdown = history.read(ed.markdown)
    meta, body = memory.read_front_matter(markdown.strip().replace("\r\n", "\n"))
    if (meta.get("type"), meta.get("published")) != (KINDS[ed.rank], ed.day):
        return None
    start, end = meta["period_start"], meta["period_end"]
    if not dt.date.fromisoformat(start) <= dt.date.fromisoformat(end) < dt.date.fromisoformat(ed.day):
        return None
    return markdown, body, start, end


def dependencies(history: History, editions: list[Edition], skip: int) -> set[str]:
    """Un bilan peut citer une occurrence passée. Seuls les anciens relevés sans
    registre ont besoin du rejeu des occurrences précédentes pour retrouver leurs identifiants.
    """
    needed = set()
    for ed in editions[skip:]:
        if "claims.json" in ed.files and metadata(history, ed):
            audit = json.loads(history.read(ed.files["claims.json"]))
            for decision in audit["decisions"]:
                group = decision["group"]
                if isinstance(group, str):
                    needed.add("/".join(group.rsplit("/", 2)[-2:]))
    for i in reversed(range(len(editions))):
        ed = editions[i]
        if (i >= skip or ed.origin in needed) and KINDS[ed.rank] != "yearly" and "events.json" not in ed.files:
            needed.update(prev.origin for prev in editions[:i])
            break
    return needed


def publications(history: History, editions: list[Edition], *, skip=0):
    registry = memory.Registry()
    groups = {}
    read = history.read
    needed = dependencies(history, editions, skip) if skip else set()
    for i, ed in enumerate(editions):
        if i < skip and ed.origin not in needed:
            continue
        data = metadata(history, ed)
        if not data:
            continue
        markdown, body, start, end = data
        day, kind, files = ed.day, KINDS[ed.rank], ed.files
        origin = ed.origin
        if kind != "yearly":
            research = {k: v for k, v in files.items() if memory.RESEARCH.fullmatch(k)}
            for event in memory.replay(registry, kind, day, research, read):
                eid = event["event_id"]
                group = f"{eid}/{origin}"
                groups[group] = event
                if i < skip:
                    continue
                for item in event["items"]:
                    yield eid, day, kind, "lead", dict(
                        group=group, status=event["status"], previous=event.get("previous"),
                        # Les anciens fichiers gap… recommencent chacun à S1.
                        item_id=item.get("id") if "events.json" in files else None,
                        title=item["title"], date=item["date"],
                        kind=item["kind"], providers=item["found_by"], conflicts=event["conflicts"],
                        url_sha256=claims.digest(item["url"]), legacy="events.json" not in files)
        if i < skip:
            continue
        # Une correction libre ne désigne pas nécessairement une phrase précise.
        corrections = sorted(dt.datetime.strptime(value, "%d/%m/%Y").date().isoformat()
                             for value in publication_audit.CORRECTION.findall(body))
        corrections = [date for date in corrections if day <= date]
        topics = {}
        if kind == "yearly" and "impact.validated.json" in files:
            for number, topic in enumerate(json.loads(read(files["impact.validated.json"]))["kept"], 1):
                group = f"I{number}"
                if topic.get("group", group) != group:
                    continue
                topics[group] = topic
                yield f"{origin}/{group}", day, kind, "lead", dict(
                    group=group, title=topic["topic"], providers=[topic["found_by"]], legacy="group" not in topic,
                    audited="claims.json" in files, corrections=corrections)
        if "claims.json" not in files:
            continue
        audit = json.loads(read(files["claims.json"]))
        records = publication_audit.records(audit, body)
        ids = Counter(d["id"] for d in audit["decisions"] + audit.get("rejected", []))
        positions = Counter(d.get("position") for d in audit["decisions"]) if records else Counter()
        results = []
        entries = []

        def order(decision):
            position = decision.get("position")
            return position if type(position) is int and position > 0 else sys.maxsize

        for d in sorted(audit["decisions"], key=order):
            group = d["group"]
            event = groups.get(group)
            topic = topics.get(group)
            eid = event["event_id"] if event else f"{origin}/{group}" if topic else None
            detail = {k: d[k] for k in ("id", "kind", "group", "verdict", "text_sha256", "refs")}
            if not d.get("published_section"):
                results.append((eid, "rejected", detail, None))
                continue
            detail["corrections"] = corrections
            position = d.get("position")
            confirmed = None
            if (eid and type(position) is int and 1 <= position <= len(records)
                    and ids[d["id"]] == positions[position] == 1):
                checked = publication(d, records[position - 1], audit.get("sources", {}), kind,
                                      start, end, event, topic, origin)
                if checked:
                    confirmed, entry = checked
                    entries.append(entry)
            results.append((eid, "unconfirmed", detail, confirmed))
        # Un bloc incomplet ne permet plus de garantir l'ordre et les rubriques de la v2.
        valid = True
        if audit["version"] == publication_audit.VERSION:
            original = publication_audit.original(audit, markdown)
            valid = original is not None and len(entries) == len(records) and rendering.matches(original, entries)
        for eid, category, detail, confirmed in results:
            if valid and confirmed:
                yield eid, day, kind, "published", {**detail, **confirmed}
            else:
                yield eid, day, kind, category, detail
        for rejected in audit.get("rejected", []):
            yield None, day, kind, "rejected", dict(id=rejected["id"], reason=rejected["reason"])


def context(git, ed: EditionSpec, today: dt.date) -> list[dict]:
    return context_from_history(History(git), ed, today)


def context_from_history(history: History, ed: EditionSpec, today: dt.date) -> list[dict]:
    """Projection Git en lecture seule, sans SQLite ni extrait, même pour un brouillon."""
    cutoff = today.isoformat()
    before = (ed.published.isoformat(), KINDS.index(ed.kind))
    start, end = ed.start.isoformat(), ed.end.isoformat()
    recent = (ed.start.replace(day=1) - dt.timedelta(days=1)).replace(day=1).isoformat()
    periods, previous, leads = defaultdict(list), [], {}
    editions = manifest(history, cutoff, before=before)
    for eid, day, kind, category, detail in publications(history, editions):
        if "corrections" in detail:
            detail["corrections"] = [date for date in detail["corrections"] if date <= cutoff]
        prior_year = ed.kind == kind == "yearly" and day == start
        if prior_year and category == "lead" and not detail["audited"] and not detail["corrections"]:
            if not claims.contains_private(detail):
                title = detail["title"][:160]
                leads.setdefault(title.casefold(), dict(edition=kind, published=day, lead=title))
        if category != "published" or detail["corrections"] or claims.contains_private((eid, detail)):
            continue
        watch = detail.get("watch")
        item = dict(event_id=eid, published=day, edition=kind, kind=detail["kind"],
                    text=detail["text"], watch=watch)
        if prior_year:
            previous.append(item)
        elif any(start <= p["date"] <= end for p in detail["proofs"]) or (
                watch and (start <= watch["due_date"] <= end or not watch["due_date"] and day >= recent)):
            period = day[:7] if ed.kind == "yearly" else day
            periods[period].append(item)
    # Alterner les périodes pour éviter de consacrer tout le contexte à la dernière parution.
    for rows in periods.values():
        rows.sort(key=lambda r: (bool(r["watch"]), r["edition"] != "weekly"), reverse=True)
    items = [row for turn in zip_longest(*periods.values()) for row in turn if row]
    previous.extend(leads[key] for key in sorted(leads))
    return items[:64] + previous[:32]


def fingerprint(value) -> bool:
    return isinstance(value, str) and bool(HASH.fullmatch(value)) and value != claims.digest("")


def publication(d, record: publication_audit.Record, sources, kind, start, end, event, topic, origin):
    """Exiger la même phrase, les mêmes preuves et le même rendu que dans Git."""
    section, text = record.section, record.text
    if (section != d["published_section"] or section not in claims.SECTIONS[kind]
            or d["verdict"] != "appuyé" or not d["refs"] or d["kind"] not in claims.KINDS):
        return None
    if claims.digest(text) != d["text_sha256"]:
        return None
    if event:
        status = event["status"]
        if status not in ("new", "update"):
            return None
        if kind == "weekly":
            mention = dict(id=d["id"], text=text, section=section)
            if d["group"] != f'{event["event_id"]}/{origin}' or mention not in event.get("coverage", []):
                return None
        items = [i for i in event["items"] if start <= i["date"] <= end]
        kinds = {v["kind"] for i in items for v in [i, *i["observations"]]}
        role = "rumeur" if "rumeur" in kinds else "annonce" if "annonce" in kinds else "source"
        urls = {claims.digest(u): u for i in items for u in [i["url"], *i["other_urls"]]}
    else:
        status, role = "impact", d["kind"]
        if role not in ("perception", "impact") or not topic.get("group"):
            return None
        urls = {claims.digest(e["url"]): e["url"] for e in topic["evidence"]
                if start <= e["date"] <= end and e["role"] == role}
    pool, proofs = {}, []
    for ref in d["refs"]:
        source = sources.get(ref, {})
        url = urls.get(source.get("url_sha256"))
        passage = d.get("passages_sha256", {}).get(ref, "")
        attribution = d.get("roles", {}).get(ref)
        if (not url or source.get("state") != "lisible" or source.get("group") != d["group"]
                or source.get("origin") != status or source.get("role") != role
                or not fingerprint(source.get("excerpt_sha256")) or not fingerprint(passage)
                or attribution not in ("primaire", "indépendante", "reprise")):
            return None
        date = source.get("date") or ""
        try:
            valid_date = dt.date.fromisoformat(date).isoformat() == date
        except ValueError:
            return None
        if not valid_date or not start <= date <= end:
            return None
        info = claims.page_info(url, role, None, start, end)
        if info["state"] != "à_lire":
            return None
        pool[ref] = dict(source, url=url, host=info["host"])
        proofs.append(dict(ref=ref, url=url, date=date, role=role, attribution=attribution,
                           passage_sha256=passage, url_sha256=source["url_sha256"],
                           excerpt_sha256=source["excerpt_sha256"]))
    try:
        # Le regroupement est fait après contrôle, sur la rubrique proposée.
        proposed = section
        if section == retrospective.PAIRS:
            proposed = d.get("section")
            if proposed not in (retrospective.PERCEPTION, retrospective.IMPACT):
                return None
        elif section == retrospective.CHANGES:
            proposed = d.get("section")
            if proposed not in retrospective.THREADS:
                return None
        claim = claims.parse_claim(dict(group=d["group"], section=proposed, text=text,
                                        kind=d["kind"], refs=d["refs"]), kind, pool, re.compile("(?!)"), None)
    except ValueError:
        return None
    if d.get("sensitive") or d["kind"] == "impact":
        if not any(claims.distinct_hosts(pool[a]["host"], pool[b]["host"])
                   and pool[a]["excerpt_sha256"] != pool[b]["excerpt_sha256"]
                   for a in pool if d["roles"][a] == "primaire"
                   for b in pool if d["roles"][b] == "indépendante"):
            return None
    result = dict(text=text, section=section, position=d["position"], status=status, proofs=proofs)
    if kind == "monthly" and section == retrospective.WATCH and d["kind"] == "annonce":
        primary = [memory.article(p["url"]) for p in proofs if p["attribution"] == "primaire"]
        if primary:
            pending = weekly.context(event, [event], end)["pending"]
            due = next((pending[key]["due_date"] for key in primary if key in pending), "")
            result["watch"] = dict(follow_up=text, due_date=due)
    if kind == "weekly" and section == weekly.WATCH and d["kind"] == "annonce":
        pending = weekly.context(event, [event], end)["pending"].get(memory.article(proofs[0]["url"]))
        if pending and event.get("watch") == pending and proofs[0]["attribution"] == "primaire":
            result["watch"] = pending
    line = rendering.render_line(claim, pool)
    if record.legacy_line is not None and line != record.legacy_line:
        return None
    return result, rendering.Entry(section, line, d["group"], d.get("continued", False))


def version(db, origin, cutoff, proof):
    """Une lecture compatible, sans conserver de lien périmé après la purge."""
    for row in db.execute("""
        SELECT o.id, o.day, o.url, v.excerpt FROM observations o JOIN versions v USING(excerpt_sha256)
        WHERE o.url_sha256=? AND o.origin=? AND o.day<=? AND o.page_date=?
          AND o.excerpt_sha256=? AND o.state='lisible' AND o.verdict='ok'
        ORDER BY o.day DESC, o.id DESC
    """, (proof["url_sha256"], origin, cutoff, proof["date"], proof["excerpt_sha256"])):
        if row["url"] == proof["url"] and claims.digest(row["excerpt"]) == proof["excerpt_sha256"]:
            return dict(observation_id=row["id"], day=row["day"])
    return None


# À incrémenter si les règles de rejeu, de filtrage privé ou le contenu des entrées
# changent (claims, event_memory, publication_audit, rendering, weekly, retrospective).
INDEX_FORMAT = 2


def signature(editions: list[Edition]) -> str:
    return claims.digest(json.dumps(editions, sort_keys=True))


def entries(history: History, editions: list[Edition], skip: int = 0):
    for eid, day, kind, category, payload in publications(history, editions, skip=skip):
        if not claims.contains_private(payload):
            yield eid, day, kind, category, json.dumps(payload, sort_keys=True)


def refresh(runs: Path, git, today: dt.date, *, query=None):
    """Préparer le rejeu hors verrou, puis valider repère et lignes ensemble."""
    history = History(git)
    commit, cutoff = history.commit, today.isoformat()

    def checkpoint(db):
        return db.execute("SELECT * FROM fact_index WHERE id=1 AND format=?", (INDEX_FORMAT,)).fetchone()

    def finish(db):
        result = query(db, commit) if query else None
        if commit != history.origin():
            raise ValueError("origine modifiée")
        return result

    # L'initialisation doit survivre à une première lecture Git interrompue.
    with private_store.database(runs, write=True) as db:
        state = checkpoint(db)
        if state and (state["revision"], state["cutoff"]) == (commit, cutoff):
            return finish(db)

    editions = manifest(history, cutoff)
    # Une insertion rétroactive, une correction ou une suppression peut modifier
    # toutes les occurrences suivantes. Ne conserver qu'un préfixe intégralement identique.
    skip = state["editions"] if state else 0
    if not 0 < skip <= len(editions) or signature(editions[:skip]) != state["digest"]:
        skip = 0
    rows = list(entries(history, editions, skip)) if skip < len(editions) else []
    digest = signature(editions)
    with private_store.database(runs, write=True) as db:
        if checkpoint(db) != state:
            raise private_store.InvalidArchive("index modifié pendant le rejeu")
        if not skip:
            db.execute("DELETE FROM entries")
        db.executemany("INSERT INTO entries VALUES (?,?,?,?,?)", rows)
        db.execute("INSERT OR REPLACE INTO fact_index VALUES (1,?,?,?,?,?)",
                   (commit, cutoff, INDEX_FORMAT, len(editions), digest))
        return finish(db)


def today_paris() -> dt.date:
    return dt.datetime.now(ZoneInfo("Europe/Paris")).date()


def timeline(runs: Path, git, event_id: str | None = None, *, through: dt.date | None = None) -> list[dict]:
    """Resynchroniser puis consulter une ou toutes les chronologies, à date incluse."""
    today = today_paris()
    cutoff = min(through or today, today).isoformat()

    def render(rows, commit, db=None):
        result = []
        for eid, day, kind, category, payload in rows:
            detail = json.loads(payload)
            if claims.contains_private(detail):
                continue
            if "corrections" in detail:
                detail["corrections"] = [date for date in detail["corrections"] if date <= cutoff]
            for proof in detail.get("proofs", []):
                proof["version"] = version(db, f"{kind}/{day}", cutoff, proof) if db is not None else None
            result.append(dict(event_id=eid, published=day, edition=kind, commit=commit,
                               path=f"{kind}/{day}_ai-{kind}.md", raw=f"raw/{kind}/{day}/",
                               category=category, **detail))
        return result

    def select(db, commit):
        sql = "SELECT event_id, published, edition, category, payload FROM entries WHERE published<=?"
        args = [cutoff]
        if event_id is not None:
            sql += " AND event_id=?"
            args.append(event_id)
        return render(db.execute(sql + " ORDER BY published, rowid", args), commit, db)

    try:
        import sqlite3
    except ImportError as exc:
        reason = type(exc).__name__
    else:
        try:
            return refresh(runs, git, today, query=select)
        except (sqlite3.Error, OSError, private_store.InvalidArchive) as exc:
            reason = type(exc).__name__
    print(f"Archive indisponible ({reason}), lecture Git sans versions privées.", file=sys.stderr)
    # Base indisponible : ne jamais rendre une chronologie périmée ni deviner les versions.
    history = History(git)
    rows = entries(history, manifest(history, today.isoformat()))
    result = render((row for row in rows if row[1] <= cutoff and (event_id is None or row[0] == event_id)),
                    history.commit)
    if history.commit != history.origin():
        raise ValueError("origine modifiée")
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description="Chronologie des publications de l’origine Git locale.")
    parser.add_argument("event_id", nargs="?", help="E-… ou yearly/AAAA-MM-JJ/I…")
    parser.add_argument("--through", type=dt.date.fromisoformat, help="dernière parution incluse")
    args = parser.parse_args()
    try:
        ensure_runs(RUNS)
        for row in timeline(RUNS, Repository(ROOT, GIT_TIMEOUT).git, args.event_id, through=args.through):
            print(json.dumps(row))
    except Exception as exc:
        print(f"Mémoire inaccessible ({type(exc).__name__}).", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
