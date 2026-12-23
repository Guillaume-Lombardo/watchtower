"""Routage par rôle et disponibilité des fournisseurs."""
from __future__ import annotations

import argparse
from collections.abc import Callable
from shutil import which
from typing import NamedTuple

PROVIDERS = ("codex", "claude")


class PipelineError(RuntimeError):
    pass


class Roles(NamedTuple):
    writer: str = "claude"
    verifier: str = "claude"


def choose(allowed: list[str], researchers: list[str] | None = None, writer: str | None = None,
           verifier: str | None = None, cross_check: bool = False) -> tuple[list[str], Roles]:
    """La sélection explicite fait foi, même si un fournisseur est ensuite indisponible."""
    if researchers is None:
        researchers = allowed
    for names in (allowed, researchers):
        if not names or len(set(names)) != len(names) or not set(names) <= set(PROVIDERS):
            raise PipelineError("liste de fournisseurs vide, inconnue ou en double")
    writer = writer or ("claude" if "claude" in allowed else "codex")
    if cross_check and verifier is None:
        verifier = "codex" if writer == "claude" else "claude"
    roles = Roles(writer, verifier or writer)
    if not set((*researchers, *roles)) <= set(allowed):
        raise PipelineError("fournisseur exclu par --providers")
    if cross_check and roles.writer == roles.verifier:
        raise PipelineError("--cross-check exige deux fournisseurs distincts")
    return researchers, roles


def add_options(parser: argparse.ArgumentParser) -> None:
    def names(value: str) -> list[str]:
        return [name.strip() for name in value.split(",")]

    parser.add_argument("--providers", type=names, default=list(PROVIDERS), help="fournisseurs autorisés")
    parser.add_argument("--researchers", type=names, help="recherche (par défaut tous les fournisseurs autorisés)")
    parser.add_argument("--writer", choices=PROVIDERS, help="rédaction (par défaut claude si autorisé)")
    parser.add_argument("--verifier", choices=PROVIDERS, help="contrôle (par défaut le rédacteur)")
    parser.add_argument("--cross-check", action="store_true", help="exiger un contrôle par l’autre fournisseur")


def installed(provider: str) -> bool:
    return which(provider) is not None


def unavailable(provider: str, levels: dict[str, str], available: Callable[[str], bool]) -> str:
    if provider not in PROVIDERS:
        raise PipelineError("fournisseur inconnu")
    if levels.get(provider) == "red":
        return f"{provider} (budget red dans agents-usage)"
    if not available(provider):
        return f"{provider} (CLI absente)"
    return ""


def require(provider: str, levels: dict[str, str], available: Callable[[str], bool] = installed) -> None:
    if reason := unavailable(provider, levels, available):
        raise PipelineError(f"fournisseur indisponible : {reason}")


def pick_providers(researchers: list[str], roles: Roles,
                   levels: dict[str, str], available: Callable[[str], bool] = installed) -> tuple[list[str], list[str]]:
    for provider in roles:
        require(provider, levels, available)
    reasons = {p: unavailable(p, levels, available) for p in researchers}
    usable = [p for p in researchers if not reasons[p]]
    missing = [reason for reason in reasons.values() if reason]
    if not usable:
        raise PipelineError("recherche indisponible : " + ", ".join(missing))
    return usable, missing
