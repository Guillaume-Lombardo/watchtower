"""Accès transactionnel à la base privée. Le pilote reste facultatif pour la génération."""
from __future__ import annotations

import os
import stat
from contextlib import closing, contextmanager
from pathlib import Path


class InvalidArchive(ValueError):
    """Emplacement ou format de la base refusé."""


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
        raise InvalidArchive("emplacement de l’archive non privé")


@contextmanager
def database(runs: Path, *, write=False):
    """Transaction commune aux observations privées et à l’index reconstruisible."""
    # L'absence du module SQLite ne doit pas bloquer les éditions.
    import sqlite3

    directory = runs / "sources"
    path = directory / "archive.sqlite3"
    if runs.is_symlink():
        raise InvalidArchive("runs invalide")
    create = write and not directory.exists()
    if create:
        directory.mkdir(mode=0o700)
        os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
    _private(directory, directory=True)
    _private(path)
    for sidecar in directory.iterdir():
        if sidecar != path:
            if sidecar.name != path.name + "-journal":
                raise InvalidArchive("fichier inattendu dans l’archive")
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
                    or version not in (1, 2, 3)):
                raise InvalidArchive("format de l’archive inconnu")
            if write and version == 1:
                db.execute("""CREATE TABLE entries (
                    event_id TEXT, published TEXT NOT NULL, edition TEXT NOT NULL,
                    category TEXT NOT NULL, payload TEXT NOT NULL)""")
                db.execute("CREATE INDEX chronology ON entries(event_id, published)")
            if write and version < 3:
                db.execute("""CREATE TABLE fact_index (
                    id INTEGER PRIMARY KEY CHECK(id=1), revision TEXT NOT NULL, cutoff TEXT NOT NULL,
                    format INTEGER NOT NULL, editions INTEGER NOT NULL, digest TEXT NOT NULL)""")
                # Une modification des entrées hors synchronisation invalide aussi le repère.
                for action in ("INSERT", "UPDATE", "DELETE"):
                    db.execute(f"""CREATE TRIGGER invalidate_{action} AFTER {action} ON entries
                                   BEGIN DELETE FROM fact_index; END""")
                db.execute("PRAGMA user_version = 3")
            db.row_factory = sqlite3.Row
            yield db
