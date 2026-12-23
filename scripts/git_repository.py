"""Commandes Git du checkout et lecture des éditions publiées sur origin/main."""
from __future__ import annotations

import subprocess
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from functools import cached_property
from pathlib import Path
from typing import Literal, overload

if __package__:
    from .providers import PipelineError
else:
    from providers import PipelineError


@dataclass(frozen=True)
class Repository:
    root: Path
    timeout: int

    @overload
    def git(self, *args: str, check: bool = True, binary: Literal[False] = False) -> str: ...

    @overload
    def git(self, *args: str, check: bool = True, binary: Literal[True]) -> bytes: ...

    def git(self, *args: str, check: bool = True, binary: bool = False) -> str | bytes:
        try:
            proc = subprocess.run(["git", "--no-replace-objects", *args], cwd=self.root, capture_output=True,
                                  text=not binary, timeout=self.timeout)
        except subprocess.TimeoutExpired:
            raise PipelineError(f"git {' '.join(args)} : délai dépassé") from None
        if check and proc.returncode != 0:
            raise PipelineError(f"git {' '.join(args)} : {proc.stderr.strip()}")
        return proc.stdout if binary else proc.stdout.strip()

    def pull_rebase(self) -> None:
        try:
            self.git("pull", "--rebase", "--autostash", "origin", "main")
        except PipelineError:
            self.git("rebase", "--abort", check=False)
            raise

    def revision(self) -> str:
        return self.git("rev-parse", "--short", "HEAD", check=False) or "inconnue"

    def git_path(self, name: str) -> str:
        return self.git("rev-parse", "--git-path", name)

    def history(self) -> History:
        return History(self.git)


@dataclass
class History:
    """Un arbre par tentative, partagé entre registre, faits et bilans. Aucun fichier local."""

    git: Callable
    _texts: dict[str, str] = field(default_factory=dict, init=False)

    def origin(self) -> str:
        return self.git("rev-parse", "--verify", "refs/remotes/origin/main^{commit}")

    @cached_property
    def commit(self) -> str:
        return self.origin()

    @cached_property
    def blobs(self) -> dict[str, str]:
        tree = self.git("ls-tree", "-r", "-z", self.commit, "--", "weekly", "monthly", "yearly", "raw")
        blobs = {}
        for entry in tree.split("\0"):
            if entry.startswith("100644 blob "):
                header, path = entry.split("\t", 1)
                blobs[path] = header.split()[-1]
        return blobs

    def read(self, blob: str) -> str:
        """Préserver les octets du Markdown scellé, y compris les fins de ligne."""
        if blob not in self._texts:
            self._texts[blob] = self.git("cat-file", "blob", blob, binary=True).decode("utf-8")
        return self._texts[blob]

    def archive_paths(self, pattern: str) -> Iterator[Path]:
        for name in self.blobs:
            if name.count("/") == pattern.count("/") and Path(name).match(pattern):
                yield Path(name)

    def archive_text(self, path: Path) -> str:
        return self.read(self.blobs[path.as_posix()]).strip().replace("\r\n", "\n")
