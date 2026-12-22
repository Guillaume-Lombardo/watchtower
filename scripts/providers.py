"""Choix par rôle et sessions sans outils pour les extraits non fiables."""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path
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


def add_options(parser) -> None:
    def names(value):
        return [name.strip() for name in value.split(",")]

    parser.add_argument("--providers", type=names, default=list(PROVIDERS), help="fournisseurs autorisés")
    parser.add_argument("--researchers", type=names, help="recherche (par défaut tous les fournisseurs autorisés)")
    parser.add_argument("--writer", choices=PROVIDERS, help="rédaction (par défaut claude si autorisé)")
    parser.add_argument("--verifier", choices=PROVIDERS, help="contrôle (par défaut le rédacteur)")
    parser.add_argument("--cross-check", action="store_true", help="exiger un contrôle par l’autre fournisseur")


def unavailable(provider: str, levels: dict[str, str]) -> str:
    if provider not in PROVIDERS:
        raise PipelineError("fournisseur inconnu")
    if levels.get(provider) == "red":
        return f"{provider} (budget red dans agents-usage)"
    if not which(provider):
        return f"{provider} (CLI absente)"
    return ""


def require(provider: str, levels: dict[str, str]) -> None:
    if reason := unavailable(provider, levels):
        raise PipelineError(f"fournisseur indisponible : {reason}")


def isolated(provider: str, model: str, effort: str, prompt: str, schema: Path, timeout: float) -> str:
    """Aucun fichier de travail, journal, contexte de recherche ou environnement de la session."""
    shape = schema.read_text(encoding="utf-8")
    if provider == "codex":
        # Le transport sans environnement utilise uniquement la session standard.
        if os.environ.get("CODEX_HOME") and Path(os.environ["CODEX_HOME"]) != Path.home() / ".codex":
            raise PipelineError("stockage de session personnalisé non pris en charge")
        # Isoler aussi le transport authentifié et borner la durée totale du flux.
        cmd = [sys.executable, "-I", "-S", str(Path(__file__).with_name("codex_response.py").resolve())]
        payload = json.dumps(dict(model=model, effort=effort, prompt=prompt, schema=json.loads(shape)))
        env = {}
    elif provider == "claude":
        # --json-schema ajouterait l’outil StructuredOutput, même avec --tools "".
        cmd = ["claude", "-p", "--model", model, "--effort", effort, "--tools", "",
               "--strict-mcp-config", "--restricted", "--safe-mode", "--disable-slash-commands",
               "--permission-mode", "dontAsk", "--no-session-persistence", "--setting-sources", "",
               "--settings", '{"disableAllHooks":true}', "--output-format", "stream-json", "--verbose",
               "--system-prompt", "Rends uniquement du JSON brut conforme à ce schéma.\n" + shape]
        # Ne pas laisser la CLI interpréter de références @fichier dans les données JSON.
        payload = prompt.replace("@", r"\u0040")
        env = {key: os.environ[key] for key in ("HOME", "PATH")}
    else:
        raise PipelineError("fournisseur inconnu")
    with tempfile.TemporaryDirectory() as directory:
        proc = subprocess.run(cmd, input=payload, text=True, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                              cwd=directory, env=env, timeout=timeout)
    if proc.returncode:
        raise PipelineError(f"{provider} : appel sans outils impossible")
    if provider == "codex":
        return proc.stdout
    return claude_text(proc.stdout, model)


def claude_text(stream: str, model: str) -> str:
    events = [json.loads(line) for line in stream.splitlines()]
    init, *messages, result = events
    if (init["type"] != "system" or init["subtype"] != "init" or init["model"] != model
            or init["tools"] != [] or init["mcp_servers"] != [] or result["type"] != "result"
            or result["subtype"] != "success" or result["is_error"] is not False
            or result["stop_reason"] != "end_turn" or set(result["modelUsage"]) != {model}):
        raise PipelineError("session sans outils non confirmée")
    texts = []
    for event in messages:
        if event["type"] == "rate_limit_event" or (
                event["type"] == "system" and event["subtype"] in ("thinking_tokens", "api_retry")):
            continue
        if (event["type"] != "assistant" or event["message"]["model"] != model or
                any(block["type"] not in ("text", "thinking", "redacted_thinking")
                    for block in event["message"]["content"])):
            raise PipelineError("action inattendue pendant la session")
        texts.extend(block["text"] for block in event["message"]["content"] if block["type"] == "text")
    if texts != [result["result"]]:
        raise PipelineError("réponse incomplète")
    text = result["result"].strip()
    fence = re.fullmatch(r"```(?:json)?\s*(.*?)\s*```", text, re.S)
    return fence[1] if fence else text
