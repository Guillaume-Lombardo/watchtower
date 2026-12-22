"""Installation et publication des éditions attestées, y compris après une panne Git."""
from __future__ import annotations

import datetime as dt
import fcntl
import hashlib
import json
import os
import re
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol, TextIO

if __package__:
    from .edition_calendar import parse_day
    from .git_repository import Repository
    from .providers import PipelineError
else:
    from edition_calendar import parse_day
    from git_repository import Repository
    from providers import PipelineError


class Edition(Protocol):
    """Seules les informations nécessaires à la publication, sans dépendance au pipeline."""

    root: Path
    kind: str
    published: dt.date
    files: dict[str, str]

    @property
    def name(self) -> str: ...

    @property
    def path(self) -> Path: ...

    @property
    def raw_dir(self) -> Path: ...


def ensure_runs(runs: Path) -> None:
    if runs.is_symlink():
        raise PipelineError("runs est un lien symbolique")
    runs.mkdir(exist_ok=True, mode=0o700)


def lock_runs(runs: Path) -> TextIO | None:
    """L’appelant garde le verrou jusqu’à la fin des collectes et de la publication."""
    ensure_runs(runs)
    lock = os.fdopen(os.open(runs / ".lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600), "r+")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        lock.close()
        return None
    return lock


def write_atomic(path: Path, text: str) -> None:
    """Écrit puis renomme : un passage interrompu ne laisse pas de fichier tronqué à publier."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = tempfile.NamedTemporaryFile(dir=path.parent, mode="w", encoding="utf-8", delete=False)
    try:
        with tmp:
            tmp.write(text)
        os.replace(tmp.name, path)
    finally:
        Path(tmp.name).unlink(missing_ok=True)


def write_generated(ed: Edition, runs: Path, path: Path, text: str) -> None:
    # L'inventaire vient des écritures du générateur, jamais du contenu trouvé sur disque.
    if any(parent.is_symlink() for parent in path.parents if parent.is_relative_to(runs)):
        raise PipelineError("lien symbolique dans le dossier de travail")
    write_atomic(path, text)
    ed.files[path.relative_to(ed.root).as_posix()] = hashlib.sha256(text.encode()).hexdigest()


@dataclass(frozen=True)
class Publisher:
    repo: Repository
    runs: Path
    repo_url: str
    edition: Callable[[str, dt.date], Edition]
    log: Callable[[str], None]

    def on_remote(self, ed: Edition) -> bool:
        rel = ed.path.relative_to(self.repo.root).as_posix()
        return self.repo.git("ls-tree", "origin/main", "--", rel).startswith("100644 blob ")

    def resume_receipt(self, ed: Edition, *, push: bool) -> Path | None:
        name = f"resume-{'publish' if push else 'draft'}-{ed.kind}-{ed.published}"
        receipt = self.repo.git_path(name)
        return self.repo.root / receipt if receipt else None

    def manifest_paths(self, ed: Edition) -> tuple[Path, Path]:
        ensure_runs(self.runs)
        name = f"publish-{ed.kind}-{ed.published}"
        # Le témoin privé du checkout reste hors de l'arbre de travail. Modifier runs/ seul
        # (même en recalculant tous les SHA-256 du manifeste) ne permet pas de publier.
        return self.runs / f"{name}.json", self.repo.root / self.repo.git_path(name)

    def _check_parents(self, ed: Edition) -> None:
        for directory in (ed.path.parent, ed.raw_dir.parent.parent, ed.raw_dir.parent):
            if directory.is_symlink() or (directory.exists() and not directory.is_dir()):
                raise PipelineError(f"répertoire de publication invalide : {directory.relative_to(self.repo.root)}")

    def inventory(self, ed: Edition) -> dict[str, str] | None:
        self._check_parents(ed)
        if ed.raw_dir.is_symlink() or not ed.raw_dir.is_dir():
            return None
        files = {}
        for path in [ed.path, *ed.raw_dir.iterdir()]:
            if path.is_symlink() or not path.is_file():
                return None
            files[path.relative_to(ed.root).as_posix()] = hashlib.sha256(path.read_bytes()).hexdigest()
        return files if len(files) > 1 else None

    def attested(self, ed: Edition) -> dict[str, str] | None:
        manifest, receipt = self.manifest_paths(ed)
        if any(p.is_symlink() or not p.is_file() for p in (manifest, receipt)):
            return None
        try:
            data = manifest.read_bytes()
            if receipt.read_bytes() != hashlib.sha256(data).hexdigest().encode():
                return None
            files = self.inventory(ed)
            if (files and f"raw/{ed.kind}/{ed.published}/claims.json" in files
                    and json.loads(data) == {"edition": str(ed), "files": files}):
                return files
        except (OSError, ValueError, RecursionError):
            pass
        return None

    def quarantine(self, ed: Edition) -> None:
        """Ne déplace jamais un fichier de l'index ou de HEAD, même supprimé localement."""
        self._check_parents(ed)
        manifest, _ = self.manifest_paths(ed)
        scope = (ed.path, ed.raw_dir, manifest)
        paths = [str(p.relative_to(self.repo.root)) for p in scope]
        if self.repo.git("ls-files", "-z", "--", *paths) or self.repo.git("ls-tree", "-z", "HEAD", "--", *paths):
            raise PipelineError(f"{ed} : fichiers suivis sans attestation valide, publication refusée")
        residues = [p for p in scope if p.is_symlink() or p.exists()]
        if residues:
            dest = Path(tempfile.mkdtemp(prefix="quarantine-", dir=self.runs))
            for path in residues:
                path.rename(dest / path.name)
                self.log(f"mis de côté : {path.relative_to(self.repo.root)} dans runs/{dest.name}")

    def install(self, ed: Edition, built: Edition) -> None:
        if (f"raw/{ed.kind}/{ed.published}/claims.json" not in built.files
                or self.inventory(built) != built.files):
            raise PipelineError("fichiers produits incomplets ou altérés")
        self.quarantine(ed)
        for src, dst in ((built.raw_dir, ed.raw_dir), (built.path, ed.path)):
            dst.parent.mkdir(parents=True, exist_ok=True)
            src.rename(dst)
        manifest, receipt = self.manifest_paths(ed)
        text = json.dumps({"edition": str(ed), "files": built.files}, sort_keys=True)
        write_atomic(manifest, text)
        write_atomic(receipt, hashlib.sha256(text.encode()).hexdigest())

    def check_outgoing(self, head: str) -> None:
        """Chaque commit, y compris une reprise antérieure, doit ajouter exactement une édition attestée."""
        git = self.repo.git
        parent = git("rev-parse", "origin/main")
        for commit in git("rev-list", "--reverse", f"{parent}..{head}").splitlines():
            if git("show", "-s", "--format=%P", commit) != parent:
                raise PipelineError("historique sortant non linéaire")
            subject = git("show", "-s", "--format=%B", commit)
            m = re.fullmatch(r"docs\((weekly|monthly|yearly)\): ai-\1 (\d{4}-\d{2}-\d{2})", subject)
            if not m or not (day := parse_day(m[2])):
                raise PipelineError("commit local étranger, publication refusée")
            files = self.attested(self.edition(m[1], day))
            if not files:
                raise PipelineError("commit sans attestation valide, publication refusée")
            # Lire les blobs du commit lui-même : l'index, un filtre Git ou un hook peut
            # avoir changé les octets. Vérifier aussi les modes et refuser tout retrait.
            records = git("diff-tree", "-r", "--raw", "--no-abbrev", "--no-renames", "-z", parent, commit).split("\0")
            for meta, path in zip(records[::2], records[1::2]):
                _, mode, _, blob, status = meta.split()
                if (mode != "100644" or status != "A" or path not in files
                        or hashlib.sha256(git("cat-file", "blob", blob, binary=True)).hexdigest() != files[path]):
                    raise PipelineError("ajout non attesté, publication refusée")
            if set(records[1::2]) != set(files):
                raise PipelineError("commit incomplet, publication refusée")
            parent = commit
        if parent != head:
            raise PipelineError("branche locale en retard")

    def resume(self, ed: Edition) -> bool:
        """Reprendre avant toute recherche, ou mettre les résidus non suivis de côté."""
        if not self.attested(ed):
            self.quarantine(ed)
            return False
        self.log(f"reprise de {ed}")
        self.publish(ed)
        return True

    def publish(self, ed: Edition) -> None:
        files = self.attested(ed)
        if not files:
            raise PipelineError(f"{ed} : attestation invalide")
        self.repo.git("add", "--", *files)
        if self.repo.git("diff", "--cached", "--name-only", "--", *files):
            self.repo.git("commit", "-m", f"docs({ed.kind}): {ed.name} {ed.published}", "--", *files)
        self.repo.pull_rebase()
        head = self.repo.git("rev-parse", "HEAD")
        self.check_outgoing(head)
        if not self.on_remote(ed):
            if not self.repo.git("ls-tree", head, "--", str(ed.path.relative_to(self.repo.root))):
                raise PipelineError("édition absente du commit")
            self.repo.git("push", "--no-follow-tags", "origin", f"{head}:main")
        self.log(f"publié : {self.repo_url}/blob/main/{ed.path.relative_to(self.repo.root)}")
