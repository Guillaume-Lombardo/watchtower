"""Historique privé des lectures. Aucune page de cette base ne sert à la publication."""
from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import sys
from pathlib import Path

if __package__:
    from . import claims, feeds, private_store, sources
else:
    import claims
    import feeds
    import private_store
    import sources

RETENTION = 400
WINDOW = 14
DAILY_LIMIT = 24


def attempt(log, operation, *args) -> None:
    try:
        operation(*args)
    except Exception as exc:
        # Ni message du serveur, ni chemin, ni données de la base dans le journal.
        log(f"Alerte archive des sources ({type(exc).__name__}).")


def record(runs: Path, day: dt.date, origin: str, pages: dict) -> None:
    """Un lot fraîchement lu, y compris les échecs. Conserver les transitions A → B → A."""
    with private_store.database(runs, write=True) as db:
        for url, page in pages.items():
            info = claims.page_info(url, "", page, "0001-01-01", "9999-12-31")
            state = info["state"]
            if state in ("adresse_refusée", "signal_X"):
                continue
            text = info["excerpt"] if state in ("lisible", "sans_date") else ""
            if claims.contains_private(text):
                text, state = "", "masqué"
            fingerprint = claims.digest(text) if text else None
            if text:
                db.execute("INSERT INTO versions VALUES (?, ?) ON CONFLICT DO NOTHING", (fingerprint, text))
            key = (claims.digest(url), origin, day.isoformat())
            observation = (info["date"], state, page.get("verdict"), page.get("status"), fingerprint)
            previous = db.execute("""
                SELECT page_date, state, verdict, status, excerpt_sha256 FROM observations
                WHERE url_sha256=? AND origin=? AND day=? ORDER BY id DESC LIMIT 1
            """, key).fetchone()
            if previous is None or observation != tuple(previous):
                db.execute("""
                    INSERT INTO observations(url_sha256, origin, day, url, host, page_date,
                                             state, verdict, status, excerpt_sha256)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """, (*key, url, info["host"], *observation))


def daily(runs: Path, today: dt.date, snapshot: feeds.Snapshot, read, log) -> None:
    """Seules les pistes validées du relevé courant peuvent déclencher une connexion."""
    cutoff = (today - dt.timedelta(days=RETENTION)).isoformat()
    start = (today - dt.timedelta(days=WINDOW - 1)).isoformat()
    day = today.isoformat()
    candidates = {}
    with private_store.database(runs, write=True) as db:
        db.execute("DELETE FROM observations WHERE day < ?", (cutoff,))
        db.execute("DELETE FROM versions WHERE NOT EXISTS (SELECT 1 FROM observations o "
                   "WHERE o.excerpt_sha256=versions.excerpt_sha256)")
        db.execute("DELETE FROM leads WHERE published < ?", (cutoff,))
        for name, items in snapshot.items.items():
            for row in items:
                url = row["url"]
                if not feeds.valid_link(name, url) or not cutoff <= row["date"] <= row["seen"] <= day:
                    continue
                db.execute("INSERT INTO leads VALUES (?, ?, ?, ?, ?) ON CONFLICT DO NOTHING",
                           (url, name, row["title"], row["date"], row["seen"]))
                if row["date"] >= start:
                    candidates[url] = row["date"]
        last = dict(db.execute("""
            SELECT url, MAX(day) FROM observations WHERE day >= ? AND origin='rss' GROUP BY url
        """, (start,)))
    # D'abord les pistes inédites, puis les moins récemment relues. Le budget
    # porte sur le jour entier, y compris en cas de relance ou de flux modifié.
    done = {url for url, when in last.items() if when == day}
    limit = min(sources.MAX_URLS, max(0, DAILY_LIMIT - len(done)))
    pending = sorted(candidates.keys() - done, key=lambda u: (last.get(u, ""), candidates[u], u))
    if pending and limit:
        pages = read(set(pending[:limit]))
        record(runs, today, "rss", pages)
        log(f"Archive des sources : {len(pages)} lecture(s) RSS, "
            f"{sum(p.get('verdict') != 'ok' for p in pages.values())} indisponible(s).")


def history(runs: Path, url_sha256: str) -> list[dict]:
    """Lectures par ordre d'observation, avec les deux clés de rapprochement de claims.json."""
    with private_store.database(runs) as db:
        rows = [dict(row) for row in db.execute("""
            SELECT o.*, l.source, l.title, l.published, l.seen, v.excerpt
            FROM observations o LEFT JOIN leads l USING(url)
            LEFT JOIN versions v USING(excerpt_sha256)
            WHERE o.url_sha256=? ORDER BY o.day, o.id
        """, (url_sha256,))]
        for row in rows:
            expected = claims.digest(row["excerpt"]) if row["excerpt"] else None
            if expected != row["excerpt_sha256"] or claims.digest(row["url"]) != url_sha256:
                raise ValueError("empreinte incohérente")
        return rows


def main(runs: Path) -> int:
    parser = argparse.ArgumentParser(description="Historique local d’une URL, sans texte ni titre.")
    parser.add_argument("url", help="URL publique exacte ou url_sha256 de claims.json")
    value = parser.parse_args().url
    if sources.public_url(value) and not claims.contains_private(value):
        value = claims.digest(value)
    elif not re.fullmatch("[0-9a-f]{64}", value):
        parser.error("URL ou empreinte invalide")
    try:
        for row in history(runs, value):
            print(json.dumps({k: v for k, v in row.items() if k not in ("excerpt", "title", "url")}))
    except Exception as exc:
        print(f"Archive inaccessible ({type(exc).__name__}).", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(Path(__file__).resolve().parent.parent / "runs"))
