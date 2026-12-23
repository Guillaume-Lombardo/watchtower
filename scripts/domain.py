"""Contrats internes des éditions et des données après validation.

Les TypedDict décrivent les champs utilisés par le pipeline. Ils ne valident
ni les réponses des fournisseurs ni les archives lors de leur lecture.
"""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, NotRequired, Protocol, TypedDict


class Render(Protocol):
    def __call__(self, template_name: str, **values: str) -> str: ...


@dataclass(frozen=True)
class EditionSpec:
    kind: str
    published: dt.date
    start: dt.date
    end: dt.date
    root: Path

    @property
    def name(self) -> str:
        return {"weekly": "ai-weekly", "monthly": "ai-monthly", "yearly": "ai-yearly"}[self.kind]

    @property
    def path(self) -> Path:
        return self.root / self.kind / f"{self.published.isoformat()}_{self.name}.md"

    @property
    def raw_dir(self) -> Path:
        return self.root / "raw" / self.kind / self.published.isoformat()

    def __repr__(self) -> str:
        return f"{self.name} {self.published} ({self.start} → {self.end})"


@dataclass(frozen=True)
class BuildResult:
    edition: EditionSpec
    files: dict[str, str]


class Page(TypedDict):
    verdict: Literal["ok", "dead", "unverifiable"]
    page_date: str | None
    url: NotRequired[str]
    status: NotRequired[int | None]
    reason: NotRequired[str]
    excerpt: NotRequired[str]
    x_trend: NotRequired[dict[str, str]]


class Observation(TypedDict):
    provider: str
    url: str
    other_urls: list[str]
    title: str
    summary: str
    date: str
    kind: str
    prior_event_id: str
    development: str
    follow_up: str
    due_date: str


class Item(TypedDict):
    title: str
    summary: str
    category: str
    kind: str
    importance: int
    date: str
    source: str
    url: str
    other_urls: list[str]
    observations: list[Observation]
    found_by: list[str]
    link_check: str
    x_buzz: str
    x_buzz_notes: str
    conflicts: NotRequired[dict[str, list[str]]]
    date_check: NotRequired[str]
    other_date_checks: NotRequired[list[str]]
    x_trends: NotRequired[list[dict[str, str]]]
    id: NotRequired[str]


class Event(TypedDict):
    event_id: str
    edition: str
    published: str
    status: Literal["new", "update", "repeat"]
    previous: str | None
    conflicts: dict[str, list[str]]
    items: list[Item]
    providers: list[str]
    primary_source_count: int
    independence: str
    coverage: NotRequired[list[dict[str, str]]]
    watch: NotRequired[dict[str, str]]


class EventReport(TypedDict):
    version: int
    edition: str
    published: str
    events: list[Event]
    echoes: list[dict[str, str]]
    timeline: NotRequired[list[dict]]


class ImpactEvidence(TypedDict):
    url: str
    date: str
    role: NotRequired[str]
    link_check: str
    date_check: str


class Topic(TypedDict):
    group: str
    topic: NotRequired[str]
    evidence: list[ImpactEvidence]
    found_by: str


class Source(TypedDict):
    group: str
    origin: str
    role: str
    url: str
    hint: NotRequired[str]
    conflicts: NotRequired[list[str]]
    importance: NotRequired[int]
    previous: NotRequired[dict | None]
    development: NotRequired[list[str]]
    fresh: NotRequired[bool]
    pending: NotRequired[dict[str, str] | None]


class PageInfo(TypedDict):
    state: str
    date: str | None
    excerpt: str
    host: str


class Reference(Source, PageInfo):
    """Entrée du catalogue courant, y compris les pages illisibles."""


Catalogue = dict[str, Reference]


def citation_date(page: Reference) -> str:
    """Seules les références lisibles et datées passent le contrôle des affirmations."""
    day = page["date"]
    assert day is not None
    return day


ClaimKind = Literal["fait", "annonce", "perception", "impact"]


class Claim(TypedDict):
    text: str
    kind: ClaimKind
    section: str
    group: str
    refs: list[str]


class DraftClaim(Claim):
    id: str
    continued: NotRequired[bool]


class Decision(TypedDict):
    id: str
    group: str
    kind: ClaimKind
    refs: list[str]
    section: str
    text_sha256: str
    verdict: Literal["appuyé", "contredit", "insuffisant", "rumeur", "hors_période",
                     "passage_introuvable", "chiffre_absent", "corroboration_absente", "plusieurs_phrases"]
    sensitive: bool
    roles: dict[str, str]
    passages_sha256: dict[str, str]
    published_section: NotRequired[str | None]
    position: NotRequired[int]
    text: NotRequired[str]
    continued: NotRequired[bool]
