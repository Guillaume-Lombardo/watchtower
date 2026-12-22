"""Pistes RSS quotidiennes. Les articles passent toujours par le lecteur de preuves."""
from __future__ import annotations

import datetime as dt
import json
import re
import subprocess
import sys
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import NotRequired, TypedDict
from zoneinfo import ZoneInfo

if __package__:
    from . import claims, sources, event_memory
else:
    import claims
    import sources
    import event_memory

# URL du flux et préfixe obligatoire des articles. Aucune découverte de flux ou redirection.
FEEDS = {
    "OpenAI": ("https://openai.com/news/rss.xml", "https://openai.com/index/"),
    "DeepMind": ("https://deepmind.google/blog/rss.xml", "https://deepmind.google/blog/"),
    "Microsoft Research": ("https://www.microsoft.com/en-us/research/feed/",
                           "https://www.microsoft.com/en-us/research/blog/"),
    "PyTorch": ("https://pytorch.org/blog/feed/", "https://pytorch.org/blog/"),
    "GitHub": ("https://blog.github.com/changelog/feed/", "https://blog.github.com/changelog/"),
    "CNIL": ("https://www.cnil.fr/fr/rss.xml", "https://www.cnil.fr/fr/"),
    "NIST": ("https://www.nist.gov/news-events/news/rss.xml", "https://www.nist.gov/news-events/news/"),
}
GENERAL = {"GitHub", "CNIL", "NIST"}
MAX_BYTES = 2_000_000
MAX_ITEMS = 512
MAX_LEADS = 12  # par flux et par recherche
PARIS = ZoneInfo("Europe/Paris")


class RSSBuilder(ET.TreeBuilder):
    def doctype(self, name, pubid, system):
        raise ValueError("DTD interdite")


def valid_link(name: str, url: str) -> bool:
    prefix = FEEDS[name][1]
    return (len(prefix) < len(url) <= 512 and url.startswith(prefix) and sources.public_url(url)
            and not set("?#%").intersection(url) and not {".", ".."}.intersection(url.split("/"))
            and not claims.contains_private(url))


def parse(name: str, body: bytes) -> list[dict]:
    root = ET.fromstring(body, parser=ET.XMLParser(target=RSSBuilder()))
    items = []
    for node in root.findall("./channel/item"):
        url = node.findtext("link", "").strip()
        title = " ".join(node.findtext("title", "").split())[:160]
        try:
            when = parsedate_to_datetime(node.findtext("pubDate", ""))
            if not when.tzinfo:
                continue
            day = when.astimezone(PARIS).date()
        except (ValueError, TypeError, OverflowError):
            continue
        if title and title.isprintable() and not claims.contains_private(title) and valid_link(name, url):
            items.append(dict(date=day.isoformat(), title=title, url=url))
    if not items:
        raise ValueError("aucun article daté lisible")
    return items


def conditions(headers) -> dict:
    return {target: value for key, target in (("ETag", "If-None-Match"), ("Last-Modified", "If-Modified-Since"))
            if re.fullmatch(r"[ -~]{1,256}", value := headers.get(key, ""))}


def fetch(name: str, user_agent: str, validators: dict) -> dict:
    headers = {"User-Agent": user_agent, "Accept": "application/rss+xml, application/xml, text/xml",
               **validators}
    with sources.public_response(FEEDS[name][0], headers) as response:
        if response.status != 200:
            return {"status": response.status}
        if response.headers.get_content_type() not in ("application/rss+xml", "application/xml", "text/xml"):
            raise ValueError("type inattendu")
        body = response.read(MAX_BYTES + 1)
        if len(body) > MAX_BYTES:
            raise ValueError("flux trop grand")
        return {"status": 200, "items": parse(name, body), "validators": conditions(response.headers)}


def download(name: str, user_agent: str, validators: dict) -> dict:
    # Borne aussi le DNS, le débit lent et l'analyse XML. Aucun en-tête dans les arguments.
    proc = subprocess.run([sys.executable, str(Path(__file__).resolve())],
                          input=json.dumps([name, user_agent, validators]), text=True,
                          capture_output=True, timeout=15, check=True)
    return json.loads(proc.stdout)


class FeedCache(TypedDict):
    feed: str
    items: list[dict]
    validators: dict
    checked: NotRequired[str]


def load(path: Path, name: str) -> FeedCache:
    if path.is_symlink() or not path.is_file() or path.stat().st_size > MAX_BYTES:
        raise ValueError
    data = json.loads(path.read_bytes())
    if (data.keys() != {"feed", "checked", "items", "validators"} or data["feed"] != FEEDS[name][0]
            or not isinstance(data["items"], list) or len(data["items"]) > MAX_ITEMS):
        raise ValueError
    if dt.date.fromisoformat(data["checked"]).isoformat() != data["checked"]:
        raise ValueError
    for row in data["items"]:
        if (row.keys() != {"url", "title", "date", "seen"} or not valid_link(name, row["url"])
                or not 0 < len(row["title"]) <= 160 or not row["title"].isprintable()
                or claims.contains_private(row["title"])):
            raise ValueError
        for key in ("date", "seen"):
            if dt.date.fromisoformat(row[key]).isoformat() != row[key]:
                raise ValueError
        if not row["date"] <= row["seen"] <= data["checked"]:
            raise ValueError
    if any(key not in {"If-None-Match", "If-Modified-Since"} or not re.fullmatch(r"[ -~]{1,256}", value)
           for key, value in data["validators"].items()):
        raise ValueError
    return data


@dataclass
class Snapshot:
    items: dict[str, list[dict]] = field(default_factory=dict)
    alerts: list[str] = field(default_factory=list)

    def select(self, start: dt.date, end: dt.date, published: dt.date) -> list[dict]:
        leads = []
        for name, items in self.items.items():
            rows = [r for r in items if start.isoformat() <= r["date"] <= end.isoformat()
                    and r["seen"] <= published.isoformat()]
            if len(rows) > MAX_LEADS:
                # Répartir les pistes sur toute la période, même pour la rétrospective.
                rows = [rows[i * (len(rows) - 1) // (MAX_LEADS - 1)] for i in range(MAX_LEADS)]
            leads.extend(dict(source=name, **row) for row in rows)
        return sorted(leads, key=lambda r: (r["date"], r["source"], r["url"]))


def collect(directory: Path, today: dt.date, user_agent: str, log, related, write=None, refresh=True) -> Snapshot:
    snapshot = Snapshot()
    cutoff = (today - dt.timedelta(days=400)).isoformat()

    def eligible(name, row):
        return (cutoff <= row["date"] <= today.isoformat()
                and (name not in GENERAL or related(row["title"])
                     or re.search(r"\b(copilot|deepfakes?)\b", row["title"], re.I)))

    def alert(name, reason):
        snapshot.alerts.append(f"{name} ({reason})")
        log(f"Alerte flux RSS : {snapshot.alerts[-1]}.")

    for name, (url, _) in FEEDS.items():
        path = directory / f"rss-{name.lower().replace(' ', '-')}.json"
        data: FeedCache = {"feed": url, "items": [], "validators": {}}
        try:
            if path.exists() or path.is_symlink():
                data = load(path, name)
        except Exception:
            alert(name, "cache illisible")
        items = {event_memory.normalize_url(r["url"]): r for r in data["items"]
                 if eligible(name, r) and r["seen"] <= today.isoformat()}
        updated = False
        if refresh:
            try:
                result = download(name, user_agent, data["validators"])
                status = result.get("status")
                if status == 200:
                    for row in result["items"]:
                        if eligible(name, row):
                            # Garder la première version observée, même après modification du flux.
                            items.setdefault(event_memory.normalize_url(row["url"]), dict(row, seen=today.isoformat()))
                    data["validators"] = result["validators"]
                    if any(r["date"] > today.isoformat() for r in result["items"]):
                        data["validators"] = {}  # retenter les publications anticipées
                if status == 200 or (status == 304 and data["validators"]):
                    updated = True
                    data["checked"] = today.isoformat()
                    log(f"RSS {name} : HTTP {status}, {min(len(items), MAX_ITEMS)} piste(s) en mémoire.")
                else:
                    alert(name, result.get("error", f"HTTP {status}"))
            except Exception as exc:
                alert(name, type(exc).__name__)
        rows = sorted(items.values(), key=lambda r: (r["date"], r["url"]))[-MAX_ITEMS:]
        snapshot.items[name] = rows
        if write and updated:
            try:
                if not path.is_symlink():
                    write(path, json.dumps(dict(data, items=rows), ensure_ascii=False))
            except OSError:
                alert(name, "écriture impossible")
    return snapshot


if __name__ == "__main__":
    import resource

    # Limiter aussi l'expansion en mémoire du XML, y compris les espaces de noms.
    resource.setrlimit(resource.RLIMIT_AS, (256 * 1024**2, 256 * 1024**2))
    try:
        result = fetch(*json.load(sys.stdin))
    except Exception as exc:
        result = {"error": type(exc).__name__}  # aucun texte du serveur dans le journal
    json.dump(result, sys.stdout)
