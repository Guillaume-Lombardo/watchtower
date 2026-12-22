"""Indices explicites de publication d'une page, sans inférence depuis son URL."""
from __future__ import annotations

import datetime as dt
import json
import re
from collections.abc import Sequence
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

PARIS = ZoneInfo("Europe/Paris")
META = {"article:published_time", "og:published_time", "published_time", "datepublished",
        "pubdate", "pub_date", "publish-date", "publish_date", "parsely-pub-date",
        "dc.date.issued", "dcterms.issued", "citation_publication_date", "citation_date"}
ARTICLES = {"Article", "NewsArticle", "BlogPosting", "TechArticle", "ScholarlyArticle"}
MONTHS: Sequence[str] = "January February March April May June July August September October November December".split()


def day(value: str) -> dt.date | None:
    """Ne pas récupérer le préfixe d'un horodatage invalide ni une date dans une phrase."""
    value = value.strip()
    try:
        if re.fullmatch(r"[0-9]{4}/[0-9]{2}/[0-9]{2}", value):
            return dt.date.fromisoformat(value.replace("/", "-"))
        if re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}"
                        r"([T ][0-2]\d:[0-5]\d(:[0-5]\d([.,]\d+)?)?(Z|[+-][0-2]\d:?[0-5]\d)?)?", value):
            stamp = dt.datetime.fromisoformat(value)
            return (stamp.astimezone(PARIS) if stamp.tzinfo else stamp).date()
    except (ValueError, OverflowError):
        pass
    return None


def openai_day(host: str | None, text: str) -> dt.date | None:
    """Deux en-têtes observés avant le titre, en anglais quelle que soit la locale du processus."""
    if host == "deploymentsafety.openai.com":
        if not text.startswith("Published "):
            return None
        text = text.removeprefix("Published ")
    match = re.fullmatch(r"([A-Za-z]+) ([0-9]{1,2}), ([0-9]{4})", text)
    if match and match[1] in MONTHS:
        return day(f"{match[3]}-{MONTHS.index(match[1]) + 1:02}-{int(match[2]):02}")
    return None


def structured_dates(data: str, url: str) -> set[dt.date]:
    """Seulement les articles de premier niveau ou du graphe, jamais les objets imbriqués."""
    try:
        root = json.loads(data)
    except (ValueError, RecursionError):
        return set()
    nodes = root.get("@graph", [root]) if isinstance(root, dict) else root
    if not isinstance(nodes, list):
        return set()
    dates = set()
    for node in nodes:
        if not isinstance(node, dict):
            continue
        kind = node.get("@type")
        kinds = kind if isinstance(kind, list) else [kind]
        same_page = kind == "WebPage" and url and node.get("url") == url
        if not same_page and not any(isinstance(k, str) and k in ARTICLES for k in kinds):
            continue
        target = node.get("url") or node.get("mainEntityOfPage") or node.get("@id")
        if isinstance(target, dict):
            target = target.get("@id")
        if url and target and not (isinstance(target, str) and target.startswith("#")):
            if not isinstance(target, str):
                continue
            try:
                link = urlsplit(target)
                page = urlsplit(url)
                if (link.hostname, link.path.rstrip("/"), link.query) != (
                        page.hostname, page.path.rstrip("/"), page.query):
                    continue
            except ValueError:
                continue
        value = node.get("datePublished")
        if isinstance(value, str) and (date := day(value)):
            dates.add(date)
    return dates
