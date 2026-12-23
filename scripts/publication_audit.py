"""Liaison entre l'audit public et l'édition originale, avant corrections."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass

if __package__:
    from . import claims
else:
    import claims

VERSION = 2
CORRECTION = re.compile(r"^## Correction du (\d{2}/\d{2}/\d{4})\b", re.M)


def seal(trace: dict, markdown: str) -> dict:
    """L'empreinte porte sur les valeurs JSON et le Markdown UTF-8 exact, fin de ligne comprise."""
    audit = {"version": VERSION, **trace}
    payload = json.dumps(audit, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return {**audit, "publication_sha256": claims.digest(payload + "\n" + markdown)}


def original(audit: dict, markdown: str) -> str | None:
    """Seules les corrections ajoutées après l'édition peuvent échapper à l'empreinte."""
    if match := CORRECTION.search(markdown):
        markdown = markdown[:match.start()].rstrip("\n") + "\n"
    trace = {k: v for k, v in audit.items() if k not in ("version", "publication_sha256")}
    if seal(trace, markdown) != audit:
        return None
    return markdown


@dataclass(frozen=True)
class Record:
    section: str
    text: str
    legacy_line: str | None = None


def records(audit: dict, body: str) -> list[Record]:
    """Ordre de lecture. En v2, une incohérence invalide tout le bloc, sans repli sur la v1."""
    version = audit.get("version")
    if type(version) is not int or version not in (1, VERSION):
        raise ValueError("audit incompatible")
    decisions = audit["decisions"]
    if version == 1:
        if "publication_sha256" in audit or any("text" in d or "continued" in d for d in decisions):
            raise ValueError("audit hybride")
        return legacy_lines(body)
    selected = []
    for d in decisions:
        if d.get("published_section") is None:
            if any(k in d for k in ("text", "position", "continued")):
                return []
            continue
        if (type(d.get("position")) is not int or not isinstance(d.get("text"), str)
                or type(d.get("continued", False)) is not bool or type(d.get("sensitive")) is not bool):
            return []
        selected.append(d)
    selected.sort(key=lambda d: d["position"])
    if any(d["position"] != i for i, d in enumerate(selected, 1)):
        return []
    return [Record(d["published_section"], d["text"]) for d in selected]


def legacy_lines(body: str) -> list[Record]:
    """Adaptateur v1 uniquement. Les bilans ne conservaient pas le texte de leurs phrases."""
    section = None
    lines = []
    for line in body.splitlines():
        if line == "---" or line.startswith("## Méthode"):
            break
        if line.startswith("## "):
            section = line[3:]
        if section and line.lstrip().startswith("- **"):
            text = line.partition("** : ")[2].partition(" ([")[0]
            lines.append(Record(section, text, line.lstrip()))
    return lines
