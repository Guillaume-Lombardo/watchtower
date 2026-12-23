"""Transports web et sessions isolées sans outils des fournisseurs."""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

if __package__:
    from . import providers as routing
    from .providers import PipelineError
    from .run_budget import Budget, step_timeout
    from .watchtower_config import CLAUDE_EFFORT, CLAUDE_MODEL, CODEX_EFFORT, CODEX_MODEL, LEVELS_TIMEOUT
else:
    import providers as routing
    from providers import PipelineError
    from run_budget import Budget, step_timeout
    from watchtower_config import CLAUDE_EFFORT, CLAUDE_MODEL, CODEX_EFFORT, CODEX_MODEL, LEVELS_TIMEOUT


class Runner(Protocol):
    def __call__(self, prompt: str, workdir: Path, label: str, schema: Path, search: bool,
                 *, timeout: float) -> str: ...


def provider_levels(budget: Budget) -> dict[str, str]:
    timeout = budget.timeout(LEVELS_TIMEOUT)
    try:
        out = subprocess.run(["agents-usage", "--json"], capture_output=True, text=True, timeout=timeout).stdout
        return {p["provider"]: p.get("level", "unknown") for p in json.loads(out)["providers"]}
    except Exception:  # agents-usage absent ou illisible : on ne bloque pas
        return {}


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


def child_env() -> dict[str, str]:
    env = dict(os.environ)
    # Le passage peut être lancé depuis une session Claude Code : ne pas la faire hériter.
    for key in ("CLAUDECODE", "CLAUDE_CODE_ENTRYPOINT", "CLAUDE_CODE_SSE_PORT"):
        env.pop(key, None)
    return env


def run_codex(prompt: str, workdir: Path, label: str, schema: Path, search: bool, *, timeout: float) -> str:
    if not search:
        return isolated("codex", CODEX_MODEL, CODEX_EFFORT, prompt, schema, timeout)
    out = workdir / f"{label}.codex.out"
    cmd = ["codex", "exec", "-m", CODEX_MODEL,
           "-c", f'model_reasoning_effort="{CODEX_EFFORT}"',
           "-c", 'web_search="live"',
           "-s", "read-only", "--skip-git-repo-check", "--ephemeral",
           "-C", str(workdir), "-o", str(out)]
    if schema:
        cmd += ["--output-schema", str(schema)]
    cmd.append("-")
    with open(workdir / f"{label}.codex.log", "w") as logf:
        proc = subprocess.run(cmd, input=prompt, text=True, stdout=logf, stderr=subprocess.STDOUT, cwd=workdir,
                              env=child_env(), timeout=timeout)
    if proc.returncode != 0 or not out.exists() or not out.read_text().strip():
        raise PipelineError(f"codex ({label}) : code {proc.returncode}, voir {workdir.name}/{label}.codex.log")
    return out.read_text(encoding="utf-8")


def run_claude(prompt: str, workdir: Path, label: str, schema: Path, search: bool, *, timeout: float) -> str:
    if not search:
        return isolated("claude", CLAUDE_MODEL, CLAUDE_EFFORT, prompt, schema, timeout)
    cmd = ["claude", "-p", "--model", CLAUDE_MODEL, "--effort", CLAUDE_EFFORT,
           "--output-format", "json", "--no-session-persistence", "--permission-mode", "dontAsk"]
    if schema:
        cmd += ["--json-schema", schema.read_text(encoding="utf-8")]
    cmd += ["--tools", "WebSearch,WebFetch", "--allowedTools", "WebSearch,WebFetch"]
    proc = subprocess.run(cmd, input=prompt, text=True, capture_output=True, cwd=workdir, env=child_env(),
                          timeout=timeout)
    (workdir / f"{label}.claude.log").write_text(proc.stderr + "\n" + proc.stdout[-4000:])
    if proc.returncode != 0:
        raise PipelineError(f"claude ({label}) : code {proc.returncode}")
    envelope = json.loads(proc.stdout)
    if envelope.get("is_error"):
        raise PipelineError(f"claude ({label}) : échec de la requête")
    if schema and envelope.get("structured_output") is not None:
        return json.dumps(envelope["structured_output"], ensure_ascii=False)
    return envelope.get("result", "")


RUNNERS: dict[str, Runner] = {"codex": run_codex, "claude": run_claude}


@dataclass(frozen=True)
class Clients:
    """Dépendances communes aux recherches et aux appels sans outils."""

    schemas: Path
    runners: Mapping[str, Runner]
    levels: Callable[[Budget], dict[str, str]]
    available: Callable[[str], bool] = routing.installed

    def require(self, provider: str, budget: Budget) -> None:
        routing.require(provider, self.levels(budget), self.available)

    def structured(self, prompt: str, workdir: Path, label: str, schema: str, provider: str,
                   *, budget: Budget) -> dict:
        self.require(provider, budget)
        try:
            raw = self.runners[provider](prompt, workdir, label, self.schemas / f"{schema}.schema.json", False,
                                         timeout=budget.timeout(step_timeout(None, False)))
            return json.loads(raw)
        except (OSError, KeyError, ValueError, TypeError, AttributeError, RecursionError,
                subprocess.TimeoutExpired, PipelineError) as exc:
            raise PipelineError(f"{label} ({provider}) indisponible, publication bloquée ({type(exc).__name__})") from None
