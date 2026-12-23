"""Lecture et validation des liens fournis par les recherches."""
from __future__ import annotations

import concurrent.futures as cf
import datetime as dt
import html
import http.client
import json
import re
import socket
import ssl
import sys
import time
import urllib.parse
from collections import Counter
from collections.abc import Callable

if __package__:
    from . import event_memory as memory
    from . import sources
    from .domain import Item, Page, Topic
    from .edition_calendar import parse_day
    from .watchtower_config import BLOCKED_CODES, BUZZ_LEVELS, CATEGORIES, TREND_REASONS, TZ, USER_AGENT
else:
    import event_memory as memory
    import sources
    from domain import Item, Page, Topic
    from edition_calendar import parse_day
    from watchtower_config import BLOCKED_CODES, BUZZ_LEVELS, CATEGORIES, TREND_REASONS, TZ, USER_AGENT

X_HOSTS = memory.X_HOSTS
normalize_url = memory.normalize_url

ReadPages = Callable[[set[str]], dict[str, Page]]

# Liens X (Twitter) : l'identifiant d'un post ou d'une page tendance encode sa date (« snowflake »,
# millisecondes depuis l'époque X). Les pages tendances (/i/trending/<id>) sont des résumés générés par X :
# elles attestent qu'un sujet a fait parler, sans être une source primaire.
X_STATUS = re.compile(r"^/(?:[A-Za-z0-9_]{1,15}/status(?:es)?|i/web/status|i/trending)/(\d{6,20})(?:/|$)")
X_TRENDING = re.compile(r"^/i/trending/\d+")
# Filtre des pages tendances X : on ne garde que celles dont le titre ou le résumé (rendus par X côté serveur)
# parle d'IA. Sigles en majuscules seulement (« ai » est un mot français) ; noms propres insensibles à la casse,
# suivis ou non d'un numéro de version (Qwen4, Gemini 4 reste couvert par « gemini »).
AI_ACRONYMS = re.compile(r"\b(?:AI|IA|AGI|LLMs?|TPUs?|NPUs?)\d*\b")  # AI5, LLM…
# Termes sans ambiguïté : un seul suffit.
AI_TERMS = re.compile(
    r"\b(?:artificial intelligence|intelligence artificielle|machine learning|deep learning|neural net\w*|"
    r"large language models?|language models?|chatbots?|generative ai|ia g[ée]n[ée]rative|"
    r"open[- ]weights?|open[- ]source models?|superintelligence|ai act|"
    r"openai|chatgpt|gpt-?\d[\w.]*|anthropic|deepmind|google ai|meta ai|(?:space)?xai|"
    r"qwen|deepseek|zhipu|hugging ?face|stability ai|midjourney|elevenlabs|nvidia|cerebras|"
    r"thinking machines)(?:-?\d[\w.]*)?\b", re.I)
# Noms de produits qui ont aussi un autre sens (prénom, vent, signe, aviation…) : il en faut deux distincts,
# sauf s'ils portent une version ou un suffixe de produit (« Grok 4 », « Codex CLI »). Limite connue : un prénom
# suivi d'un nombre passe (« Claude 2 fois… ») ; les recherches ne proposent de toute façon que des tendances IA.
AI_WEAK_TERMS = re.compile(
    r"\b(claude|gemini|grok|groq|llama|mistral|sora|codex|copilot|cursor|windsurf|perplexity|kimi|"
    r"moonshot|minimax|glm|ernie|blackwell|rubin|cuda)"
    r"(\s?-?\d[\w.]*|\s(?:cli|api|code|app|pro|ultra|opus|sonnet|haiku|fable))?\b", re.I)
X_EPOCH_MS = 1288834974657


def extract_page_date(body: str) -> dt.date | None:
    if body.lstrip().startswith("{"):  # Objet isolé, sans HTML ni script voisin.
        try:
            value = json.loads(body).get("datePublished")
        except (ValueError, RecursionError):
            return None
        return sources.publication.day(value) if isinstance(value, str) else None
    return sources.extract(body)[1]


def x_post_date(url: str) -> dt.date | None:
    """Date (heure de Paris) d'un post ou d'une page tendance X, tirée de son identifiant ; sinon None."""
    try:
        path = urllib.parse.urlsplit(url).path
    except ValueError:
        return None
    if host_of(url) not in X_HOSTS or not (m := X_STATUS.match(path)):
        return None
    ms = (int(m.group(1)) >> 22) + X_EPOCH_MS
    return dt.datetime.fromtimestamp(ms / 1000, dt.timezone.utc).astimezone(TZ).date()


def meta_content(body: str, name: str) -> str:
    for tag in re.finditer(r"<meta[^>]+>", body):
        if re.search(rf"""(?:property|name)\s*=\s*["']{re.escape(name)}["']""", tag.group(0), re.I):
            if (m := re.search(r'content\s*=\s*"([^"]*)"', tag.group(0)) or
                    re.search(r"content\s*=\s*'([^']*)'", tag.group(0))):
                return html.unescape(m.group(1)).strip()
    return ""


def x_trend_text(body: str) -> dict:
    """Titre et résumé d'une page tendance X, tels que X les rend côté serveur."""
    return {"title": meta_content(body, "og:title"),
            "description": meta_content(body, "og:description") or meta_content(body, "description")}


def is_ai_related(text: str) -> bool:
    if AI_ACRONYMS.search(text) or AI_TERMS.search(text):
        return True
    weak = list(AI_WEAK_TERMS.finditer(text))
    return any(m.group(2) for m in weak) or len({m.group(1).lower() for m in weak}) >= 2


def check_url(url: str) -> Page:
    """ok : page lue ; unverifiable : le site bloque les robots ou ne répond pas ; dead : absente."""
    res: Page = {"url": url, "status": None, "verdict": "dead", "reason": "", "page_date": None}
    if not re.match(r"^https?://[^/\s]+\.[^/\s]+", url or ""):
        res["reason"] = "URL invalide"
        return res
    if host_of(url) in X_HOSTS or host_of(url) == "t.co":
        # Seuls les posts et les pages tendances datées sont acceptés : un profil ou une recherche ne datent rien.
        day = x_post_date(url)
        if day is None:
            res["reason"] = "lien X qui n'est ni un post ni une page tendance (profil, recherche, lien raccourci)"
            return res
        res["page_date"] = day.isoformat()
        trending = is_x_trending(url)
    else:
        trending = False
    for attempt in (1, 2):
        try:
            status, body, effective_url = sources.read_page(url, USER_AGENT)
            res["status"] = status
            if status != 200:
                if status in BLOCKED_CODES or status >= 500 or 300 <= status < 400:
                    res["verdict"] = "unverifiable"
                res["reason"] = f"HTTP {status}"
                return res
            res["verdict"], res["reason"] = "ok", ""
            res["excerpt"], published = sources.extract(body, effective_url)
            if trending:
                res["x_trend"] = x_trend_text(body)
            if not res["page_date"] and published:
                res["page_date"] = published.isoformat()
            return res
        except socket.gaierror as exc:
            if exc.errno == socket.EAI_NONAME:
                res["reason"] = "domaine introuvable"
                return res
            res["verdict"], res["reason"] = "unverifiable", "DNS"
        except (TimeoutError, socket.timeout, ssl.SSLError, ConnectionError, OSError,
                http.client.HTTPException) as exc:
            res["verdict"], res["reason"] = "unverifiable", f"connexion : {exc.__class__.__name__}"
        except ValueError:
            res["verdict"], res["reason"] = "dead", "URL invalide ou non publique"
            return res
        if attempt == 1:
            time.sleep(3)
    return res


def read_batch() -> None:
    ordered = json.load(sys.stdin)
    with cf.ThreadPoolExecutor(max_workers=12) as pool:
        json.dump(dict(zip(ordered, pool.map(check_url, ordered))), sys.stdout)


def host_of(url: str) -> str:
    try:
        host = (urllib.parse.urlsplit(url).hostname or "").lower()
    except ValueError:
        return ""
    return host[4:] if host.startswith("www.") else host


def importance(value) -> int:
    try:
        return max(1, min(5, int(value)))
    except (TypeError, ValueError):
        return 3


def is_x_trending(url: str) -> bool:
    try:
        return host_of(url) in X_HOSTS and bool(X_TRENDING.match(urllib.parse.urlsplit(url).path))
    except ValueError:
        return False


def buzz(value) -> str:
    return value if value in BUZZ_LEVELS else "inconnu"


def in_window(day: dt.date, start: dt.date, end: dt.date, before: int, after: int) -> bool:
    return start - dt.timedelta(days=before) <= day <= end + dt.timedelta(days=after)


def date_check(check: Page, start: dt.date, end: dt.date) -> str:
    if check["verdict"] != "ok":
        return "unread"
    day = parse_day(check.get("page_date") or "")
    if not day:
        return "undated"
    return "in_period" if start <= day <= end else "margin"


def trend_failures(checks: dict[str, Page]) -> dict[str, str]:
    failures = {}
    for url, c in checks.items():
        if not is_x_trending(url):
            continue
        trend = c.get("x_trend") or {}
        text = f"{trend.get('title', '')} {trend.get('description', '')}".strip()
        if c["verdict"] != "ok":
            failures[url] = "unavailable"
        elif not text:
            failures[url] = "no_metadata"
        elif not is_ai_related(text):
            failures[url] = "off_topic"
    return failures


def trend_counts(failures: dict[str, str]) -> dict:
    counts = Counter(failures.values())
    return {f"x_trends_{code}": counts[code] for code in TREND_REASONS}


def validate_items(results: dict[str, dict], start: dt.date, end: dt.date,
                   *, read: ReadPages) -> tuple[list[Item], list[dict], dict]:
    """Vérifie et fusionne les sujets des recherches. Rend (retenus, écartés, statistiques)."""
    raw = [(provider, item) for provider, data in results.items() for item in data.get("items", [])
           if isinstance(item, dict)]
    urls = set()
    for _, item in raw:
        urls.add(str(item.get("url", "")).strip())
        urls.update(str(u).strip() for u in item.get("other_urls", []) or [])
    checks = read({u for u in urls if u})

    failures = trend_failures(checks)

    def usable(url: str) -> bool:
        c = checks.get(url)
        if not c or c["verdict"] == "dead":
            return False
        day = parse_day(c["page_date"] or "")
        return url not in failures and (day is None or in_window(day, start, end, before=3, after=1))

    merged: dict[str, Item] = {}
    rejected = []
    for provider, item in sorted(raw, key=lambda pair: (pair[0], json.dumps(pair[1], sort_keys=True))):
        url = str(item.get("url", "")).strip()
        others = [str(u).strip() for u in item.get("other_urls", []) or [] if str(u).strip()]
        candidates = [u for u in [url, *others] if u and usable(u)]
        # Une page tendance X complète une source, elle ne la remplace pas.
        candidates.sort(key=is_x_trending)
        claimed = parse_day(str(item.get("date", "")))
        reason = detail = None
        if candidates and is_x_trending(candidates[0]):
            reason = "seule source : une page tendance X"
        elif not candidates:
            first = url or next(iter(others), "")
            c = checks.get(first, {})
            if first in failures:
                reason = TREND_REASONS[failures[first]]
            elif c.get("verdict") == "dead":
                reason, detail = "lien mort ou invalide", c.get("reason")
            elif c:
                reason, detail = "page hors période", c.get("page_date")
            else:
                reason = "aucun lien"
        elif not claimed:
            reason, detail = "date annoncée illisible", item.get("date")
        elif not in_window(claimed, start, end, before=0, after=1):
            reason, detail = "date annoncée hors période", claimed.isoformat()
        if reason:
            rejected.append({"found_by": provider, "title": item.get("title"), "url": url,
                             "reason": reason, "detail": detail})
            continue
        assert claimed is not None
        main, extra = candidates[0], candidates[1:]
        level, notes = buzz(item.get("x_buzz")), str(item.get("x_buzz_notes") or "").strip()
        # Le buzz s'appuyait sur des liens X tous écartés : il n'est plus étayé.
        if (any(host_of(u) in X_HOSTS | {"t.co"} for u in [url, *others])
                and not any(host_of(u) in X_HOSTS for u in candidates)):
            level, notes = "inconnu", ""
        variant = memory.observation(item, provider, main, extra.copy())
        key = normalize_url(main)
        if not memory.specific(key):
            key = memory.source_key(main, variant["title"])
        variant["date"] = claimed.isoformat()
        due = parse_day(variant["due_date"])
        variant["due_date"] = due.isoformat() if due and due >= claimed else ""
        entry = merged.get(key)
        if entry is None:
            category = item.get("category") if item.get("category") in CATEGORIES else "usages"
            merged[key] = {
                "title": variant["title"],
                "summary": variant["summary"],
                "category": category,
                "kind": item.get("kind", "fait"),
                "importance": importance(item.get("importance")),
                "date": claimed.isoformat(),
                # Le nom de l'éditeur ne vaut que pour `url` ; si un autre lien le remplace, son domaine.
                "source": item.get("source", "") if main == url else host_of(main),
                "url": main,
                "other_urls": extra,
                "observations": [variant],
                "found_by": [provider],
                "link_check": checks[main]["verdict"],
                "x_buzz": level,
                "x_buzz_notes": notes,
            }
        else:
            if provider not in entry["found_by"]:
                entry["found_by"].append(provider)
            entry["observations"].append(variant)
            entry["importance"] = max(entry["importance"], importance(item.get("importance")))
            if BUZZ_LEVELS.index(level) > BUZZ_LEVELS.index(entry["x_buzz"]):
                entry["x_buzz"] = level
            if len(notes) > len(entry["x_buzz_notes"]):
                entry["x_buzz_notes"] = notes
            for u in extra:
                if normalize_url(u) not in {normalize_url(x) for x in [entry["url"], *entry["other_urls"]]}:
                    entry["other_urls"].append(u)
    kept = sorted(merged.values(), key=lambda e: (-len(e["found_by"]), -e["importance"], e["category"]))
    for entry in kept:
        entry["conflicts"] = memory.conflicts(entry["observations"])
        entry["date_check"] = date_check(checks[entry["url"]], start, end)
        entry["other_date_checks"] = [date_check(checks[u], start, end) for u in entry["other_urls"]]
        # Titre et résumé des pages tendances, lus par le script : la synthèse s'appuie dessus pour décrire le buzz.
        entry["x_trends"] = [{"url": u, **checks[u]["x_trend"]} for u in [entry["url"], *entry["other_urls"]]
                             if is_x_trending(u) and checks.get(u, {}).get("x_trend")]
    for i, entry in enumerate(kept, 1):
        entry["id"] = f"S{i}"
    stats = {
        "per_provider": {p: len(d.get("items", [])) for p, d in results.items()},
        "kept": len(kept),
        "both": sum(1 for e in kept if len(e["found_by"]) > 1),
        "unverifiable": sum(1 for e in kept if e["link_check"] == "unverifiable"),
        "rejected": len(rejected),
        "x_buzz": sum(1 for e in kept if e["x_buzz"] == "fort"),
        "x_posts": sum(1 for e in kept if any(host_of(u) in X_HOSTS for u in [e["url"], *e["other_urls"]])),
        "x_trends": len({t["url"] for e in kept for t in e["x_trends"]}),
        "date_checks": dict(Counter(state for e in kept for state in [e["date_check"], *e["other_date_checks"]])),
        "reasons": dict(Counter(r["reason"] for r in rejected)),
        "x_trend_failures": failures,
        **trend_counts(failures),
    }
    return kept, rejected, stats


def validate_impact(results: dict[str, dict], start: dt.date, end: dt.date,
                    archived: dict[str, str] | None = None,
                    *, read: ReadPages) -> tuple[list[Topic], list[dict], dict]:
    """Vérifie les preuves de la recherche d'impact ; un sujet sans preuve valide est écarté."""
    def dicts(values) -> list[dict]:
        return [v for v in values if isinstance(v, dict)] if isinstance(values, list) else []

    urls = {str(ev.get("url", "")).strip() for data in results.values()
            for t in dicts(data.get("topics")) for ev in dicts(t.get("evidence"))}
    checks = read({u for u in urls if u})
    failures = trend_failures({url: c for url, c in checks.items()
                               if not parse_day((archived or {}).get(normalize_url(url), ""))})
    kept, rejected = [], []
    for provider, data in results.items():
        for topic in dicts(data.get("topics")):
            evidence = []
            for ev in dicts(topic.get("evidence")):
                url = str(ev.get("url", "")).strip()
                c = checks.get(url)
                claimed = parse_day(str(ev.get("date", "")))
                # Une page tendance X atteste le bruit d'une époque, jamais l'impact. Elle doit parler d'IA :
                # archivée par un passage précédent (déjà filtrée), ou relue maintenant.
                if is_x_trending(url):
                    if ev.get("role") != "perception":
                        continue
                    day = parse_day((archived or {}).get(normalize_url(url), ""))
                    if day:
                        if claimed and in_window(day, start, end, before=60, after=1):
                            evidence.append({**ev, "url": url, "date": day.isoformat(), "link_check": "archived",
                                             "date_check": "archived"})
                        continue
                    if url in failures:
                        continue
                day = parse_day((c or {}).get("page_date") or "")
                if (c and c["verdict"] != "dead" and claimed
                        and (day is None or in_window(day, start, end, before=60, after=1))
                        and in_window(claimed, start, end, before=60, after=1)):
                    evidence.append({**ev, "url": url, "date": claimed.isoformat(), "link_check": c["verdict"],
                                     "date_check": date_check(c, start, end)})
            # Un verdict d'impact sans preuve d'impact valide n'est pas étayé.
            if any(ev.get("role") == "impact" for ev in evidence):
                kept.append({**topic, "evidence": evidence, "found_by": provider})
            else:
                rejected.append({"found_by": provider, "topic": topic.get("topic"),
                                 "reason": "aucune preuve d'impact valide"})
    # Fixer les rangs avant l'archivage, indépendamment de l'ordre de fin des recherches.
    kept.sort(key=lambda t: (t.get("topic", ""), t["found_by"]))
    for rank, topic in enumerate(kept, 1):
        topic["group"] = f"I{rank}"
    stats = {
        "per_provider": {p: len(d.get("topics", [])) for p, d in results.items()},
        "kept": len(kept),
        "both": 0,
        "unverifiable": sum(1 for t in kept for ev in t["evidence"] if ev["link_check"] == "unverifiable"),
        "rejected": len(rejected),
        "reasons": dict(Counter(r["reason"] for r in rejected)),
        "date_checks": dict(Counter(ev["date_check"] for t in kept for ev in t["evidence"])),
        "x_trend_failures": failures,
        **trend_counts(failures),
    }
    return kept, rejected, stats


def validate_trends(results: dict[str, dict], start: dt.date, end: dt.date,
                    *, read: ReadPages) -> tuple[list[dict], list[dict], dict]:
    """Garde les pages tendances X existantes, datées de la période et qui parlent d'IA."""
    proposed: dict[str, dict] = {}
    for provider, data in results.items():
        for t in data.get("trends", []):
            if not isinstance(t, dict):
                continue
            url = str(t.get("url", "")).strip()
            entry = proposed.setdefault(normalize_url(url), {"url": url, "subject": "", "found_by": []})
            entry["subject"] = entry["subject"] or str(t.get("subject", "")).strip()
            if provider not in entry["found_by"]:
                entry["found_by"].append(provider)
    candidates = {k: e for k, e in proposed.items() if is_x_trending(e["url"])}
    checks = read({e["url"] for e in candidates.values()})
    kept, rejected = [], []
    failures = trend_failures(checks)
    for key, e in proposed.items():
        c = checks.get(e["url"], {})
        trend = c.get("x_trend") or {}
        day = x_post_date(e["url"])
        reason = None
        if key not in candidates:
            reason = "pas une page tendance X"
        elif e["url"] in failures:
            reason = TREND_REASONS[failures[e["url"]]]
        elif not day or not in_window(day, start, end, before=0, after=0):
            reason = "tendance hors période ou non datée"
        if reason:
            rejected.append({**e, "reason": reason, "status": c.get("status"), "detail": c.get("reason")})
            continue
        assert day is not None
        kept.append({"url": e["url"], "date": day.isoformat(), "title": trend.get("title", ""),
                     "description": trend.get("description", ""), "found_by": e["found_by"]})
    kept.sort(key=lambda t: (t["date"], t["url"]))
    for i, t in enumerate(kept, 1):
        t["id"] = f"T{i}"
    stats = {"per_provider": {p: len(d.get("trends", [])) for p, d in results.items()},
             "kept": len(kept), "rejected": len(rejected), **trend_counts(failures),
             "reasons": dict(Counter(r["reason"] for r in rejected))}
    return kept, rejected, stats
