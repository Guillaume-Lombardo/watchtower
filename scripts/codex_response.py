"""Transport Responses sans agent. Processus éphémère, entrée et sortie JSON privées."""
import http.client
import json
import os
import stat
import sys
from pathlib import Path


def headers() -> dict:
    # Seul le transport accède à la session locale, sans copie ni renouvellement.
    path = Path.home() / ".codex" / "auth.json"
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
            raise ValueError
        tokens = json.load(stream)["tokens"]
    return {"Content-Type": "application/json", "Accept": "text/event-stream",
            "Authorization": "Bearer " + tokens["access_token"], "ChatGPT-Account-Id": tokens["account_id"]}


def complete(model: str, effort: str, prompt: str, schema: dict) -> str:
    body = dict(model=model, store=False, stream=True, tools=[], tool_choice="none",
                reasoning={"effort": effort}, instructions="Rends uniquement le JSON demandé.",
                input=[{"role": "user", "content": prompt}],
                text={"format": dict(type="json_schema", name="result", strict=True, schema=schema)})
    # Destination fixe, TLS, aucun proxy ni suivi des redirections.
    conn = http.client.HTTPSConnection("chatgpt.com")
    try:
        conn.request("POST", "/backend-api/codex/responses", json.dumps(body).encode(), headers())
        response = conn.getresponse()
        if response.status != 200:
            raise ValueError
        for line in response:
            if not line.startswith(b"data: "):
                continue
            event = json.loads(line[6:])
            if event["type"] in ("error", "response.failed", "response.incomplete"):
                raise ValueError
            if event["type"] == "response.completed":
                return validated(event["response"], model, effort)
        raise ValueError
    finally:
        conn.close()


def validated(response: dict, model: str, effort: str) -> str:
    if (response["model"] != model or response["status"] != "completed" or response["store"] is not False
            or response["tools"] != [] or response["tool_choice"] != "none"
            or response["reasoning"]["effort"] != effort):
        raise ValueError
    message, = [item for item in response["output"] if item["type"] != "reasoning"]
    if message["type"] != "message" or message["role"] != "assistant" or message["status"] != "completed":
        raise ValueError
    part, = message["content"]
    if part["type"] != "output_text":
        raise ValueError
    return part["text"]


if __name__ == "__main__":
    try:
        sys.stdout.write(complete(**json.load(sys.stdin)))
    except Exception:
        # Aucune exception du transport (en-têtes, réponse, chemin) ne sort du processus.
        sys.exit(1)
