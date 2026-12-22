"""Reprise des appels coûteux. Seul le témoin privé du checkout fait foi."""
from __future__ import annotations

import hashlib
import json
import os
import stat
import tempfile
import time
from pathlib import Path

VERSION = 1
MAX_AGE = 12 * 3600
MAX_BYTES = 16 * 1024 * 1024


def fingerprint(value) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def files(directory: Path, pattern: str) -> dict:
    return {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in directory.glob(pattern)}


def read_private(path: Path, limit: int) -> bytes:
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_mode & 0o077 or info.st_size > limit:
            raise ValueError("point de reprise invalide")
        return stream.read(limit + 1)


class Checkpoints:
    """Deux fichiers alternés. Le remplacement atomique du témoin valide une génération."""

    def __init__(self):
        self.steps = {}
        self.slot = 0
        self.created = time.time()
        self.receipt = None

    def open(self, runs: Path, receipt: Path, context: dict, write, log) -> None:
        self.receipt, self.write, self.log = receipt, write, log
        self.paths = [runs / f"{receipt.name}-{slot}.json" for slot in (0, 1)]
        for path in self.paths:
            if not path.is_symlink() and path.is_dir():
                dest = Path(tempfile.mkdtemp(prefix="quarantine-", dir=runs))
                path.rename(dest / path.name)
                log(f"répertoire de reprise inattendu mis de côté dans runs/{dest.name}")
        self.context = fingerprint([VERSION, receipt.name, context])
        try:
            witness = read_private(receipt, 65)
            if len(witness) != 65 or witness[:1] not in (b"0", b"1"):
                return
            self.slot = int(witness[:1])
            raw = read_private(self.paths[self.slot], MAX_BYTES)
            if hashlib.sha256(raw).hexdigest().encode() != witness[1:]:
                return
            data = json.loads(raw)
            if (data["context"] == self.context and 0 <= self.created - data["created"] < MAX_AGE
                    and isinstance(data["steps"], dict)):
                self.created, self.steps = data["created"], data["steps"]
        except (OSError, ValueError, RecursionError, KeyError, TypeError):
            return

    def get(self, label: str, inputs) -> dict | None:
        step = self.steps.get(label)
        if step and step["key"] == fingerprint(inputs):
            self.log(f"reprise de l’appel {label}")
            return step["response"]
        return None

    def save(self, label: str, inputs, response: dict) -> None:
        if self.receipt is None:
            return
        step = dict(key=fingerprint(inputs), response=response)
        if self.steps.get(label) != step:
            self.steps[label] = step
            self._commit()

    def forget(self, label: str) -> None:
        if self.steps.pop(label, None) is not None:
            self._commit()

    def _commit(self) -> None:
        text = json.dumps(dict(context=self.context, created=self.created, steps=self.steps))
        if len(text) > MAX_BYTES:
            self.log("reprise ignorée : volume trop important")
            return
        slot = 1 - self.slot
        self.write(self.paths[slot], text)
        self.write(self.receipt, str(slot) + hashlib.sha256(text.encode()).hexdigest())
        self.slot = slot

    def clear(self) -> None:
        if self.receipt is not None:
            self.receipt.unlink(missing_ok=True)
            for path in self.paths:
                path.unlink(missing_ok=True)
