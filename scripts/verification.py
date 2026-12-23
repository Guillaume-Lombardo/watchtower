"""Contrôle contradictoire d'un lot, commun à la publication et au rejeu éditorial."""
from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path

if __package__:
    from . import claims
    from .checkpoints import Checkpoints
    from .domain import Catalogue, Decision, DraftClaim, EditionSpec, Reference, Render
    from .edition_calendar import fr_range
else:
    import claims
    from checkpoints import Checkpoints
    from domain import Catalogue, Decision, DraftClaim, EditionSpec, Reference, Render
    from edition_calendar import fr_range


def readable(pool: Catalogue) -> Catalogue:
    return {ref: page for ref, page in pool.items() if page["state"] == "lisible"}


def project(page: Reference, weekly: bool) -> dict[str, object]:
    """Liste fermée et ordonnée des champs transmis au vérificateur."""
    data: dict[str, object] = dict(group=page["group"], date=page["date"], url=page["url"], excerpt=page["excerpt"])
    if weekly:
        data.update(previous=page.get("previous"), fresh=page.get("fresh"), pending=page.get("pending"))
    return data


def verify(ed: EditionSpec, batch: list[DraftClaim], pool: Catalogue, workdir: Path, label: str, verifier: str,
           *, render: Render, structured: Callable[[str, Path, str, str, str], dict],
           steps: Checkpoints | None = None) -> list[Decision]:
    weekly = ed.kind == "weekly"
    groups = {c["group"] for c in batch}
    # Une page non citée du même groupe peut contredire l'affirmation.
    pages = {ref: project(page, weekly) for ref, page in readable(pool).items() if page["group"] in groups}
    rules = render("verify-weekly.md" if weekly else "verify-reports.md")
    prompt = rules + render("verify.md", period=fr_range(ed.start, ed.end),
                            data=json.dumps({"claims": batch, "pages": pages}, ensure_ascii=False))
    response = steps.get(label, prompt) if steps is not None else None
    if not response:
        response = structured(prompt, workdir, label, "verification", verifier)
    audit = claims.decisions(batch, response, pool)
    if steps is not None and not claims.contains_private(response):
        steps.save(label, prompt, response)
    return audit
