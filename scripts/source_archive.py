"""Historique privé des lectures. Aucune page de cette base ne sert à la publication."""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import stat
import sys
from contextlib import closing, contextmanager
from pathlib import Path

if __package__:
    from . import claims, feeds, sources
else:
    import claims
    import feeds
    import sources

RETENTION = 400
WINDOW = 14
DAILY_LIMIT = 24
APPLICATION_ID = 0x57545341
SCHEMA = (
    """CREATE TABLE leads (
        url TEXT PRIMARY KEY, source TEXT NOT NULL, title TEXT NOT NULL,
        published TEXT NOT NULL, seen TEXT NOT NULL)""",
    """CREATE TABLE versions (
        excerpt_sha256 TEXT PRIMARY KEY, excerpt TEXT NOT NULL)""",
    """CREATE TABLE observations (
        id INTEGER PRIMARY KEY, day TEXT NOT NULL, origin TEXT NOT NULL,
        url TEXT NOT NULL, url_sha256 TEXT NOT NULL, host TEXT NOT NULL, page_date TEXT,
        state TEXT NOT NULL, verdict TEXT NOT NULL, status INTEGER, excerpt_sha256 TEXT REFERENCES versions)""",
    "CREATE INDEX history ON observations(url_sha256, origin, day)",
    "CREATE INDEX daily ON observations(day, origin)",
    "CREATE INDEX used ON observations(excerpt_sha256)",
)


def _private(path: Path, directory=False) -> None:
    info = path.lstat()
    valid = stat.S_ISDIR(info.st_mode) if directory else stat.S_ISREG(info.st_mode) and info.st_nlink == 1
    if not valid or info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise ValueError("emplacement de l’archive non privé")


@contextmanager
def _database(runs: Path, *, write=False):
    # L'absence du module SQLite ne doit pas bloquer les éditions.
    import sqlite3

    directory = runs / "sources"
    path = directory / "archive.sqlite3"
    if runs.is_symlink():
        raise ValueError("runs invalide")
    create = write and not directory.exists()
    if create:
        directory.mkdir(mode=0o700)
        os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
    _private(directory, directory=True)
    _private(path)
    for sidecar in directory.iterdir():
        if sidecar != path:
            if sidecar.name != path.name + "-journal":
                raise ValueError("fichier inattendu dans l’archive")
            _private(sidecar)
    mode = "rw" if write else "ro"
    with closing(sqlite3.connect(f"{path.absolute().as_uri()}?mode={mode}", uri=True, timeout=1)) as db:
        db.execute("PRAGMA trusted_schema = OFF")
        db.execute("PRAGMA foreign_keys = ON")
        db.execute("PRAGMA temp_store = MEMORY")
        with db:
            db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            if create:
                for statement in SCHEMA:
                    db.execute(statement)
                db.execute(f"PRAGMA application_id = {APPLICATION_ID}")
                db.execute("PRAGMA user_version = 1")
            # Ne migrer qu'une version connue dans cette transaction. Même une base
            # existante vide peut résulter d'une troncature et ne doit pas être recréée.
            version, = db.execute("PRAGMA user_version").fetchone()
            if (db.execute("PRAGMA application_id").fetchone() != (APPLICATION_ID,)
                    or version not in (1, 2)):
                raise ValueError("format de l’archive inconnu")
            if write and version == 1:
                db.execute("""CREATE TABLE entries (
                    event_id TEXT, published TEXT NOT NULL, edition TEXT NOT NULL,
                    category TEXT NOT NULL, payload TEXT NOT NULL)""")
                db.execute("CREATE INDEX chronology ON entries(event_id, published)")
                db.execute("PRAGMA user_version = 2")
            db.row_factory = sqlite3.Row
            yield db


def attempt(log, operation, *args) -> None:
    try:
        operation(*args)
    except Exception as exc:
        # Ni message du serveur, ni chemin, ni données de la base dans le journal.
        log(f"Alerte archive des sources ({type(exc).__name__}).")


def record(runs: Path, day: dt.date, origin: str, pages: dict) -> None:
    """Un lot fraîchement lu, y compris les échecs. Conserver les transitions A → B → A."""
    with _database(runs, write=True) as db:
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
    with _database(runs, write=True) as db:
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
    with _database(runs) as db:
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
