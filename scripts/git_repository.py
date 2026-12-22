"""Commandes Git du checkout et lecture des éditions publiées sur origin/main."""
from __future__ import annotations

import subprocess
from collections.abc import Iterator
from dataclasses import dataclass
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

    def archive_paths(self, pattern: str) -> Iterator[Path]:
        directory = pattern.split("/")[0]
        for name in self.git("ls-tree", "-r", "--name-only", "-z", "origin/main", "--", directory).split("\0"):
            if name and Path(name).match(pattern):
                yield self.root / name

    def archive_text(self, path: Path) -> str:
        """Lire les octets publiés, sans inclure les brouillons ni les résidus locaux."""
        return self.git("show", f"origin/main:{path.relative_to(self.root)}")
