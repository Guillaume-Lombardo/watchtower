"""Registre public par édition. Les seules entrées sont les sujets validés et les éditions publiées."""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import re
import urllib.parse
from collections import defaultdict
from typing import Literal

if __package__:
    from .domain import Event, EventReport, Item, Observation
else:
    from domain import Event, EventReport, Item, Observation

RESEARCH = re.compile(r"events\.json|(?:research|gap[0-9]+)\.(?:validated|claude|codex)\.json")
X_HOSTS = {"x.com", "twitter.com", "mobile.twitter.com", "mobile.x.com"}
TRACKING_PARAMS = re.compile(r"^(utm_|fbclid$|gclid$|mc_|ref$|ref_src$|cmpid$|ocid$|guccounter$)")


def normalize_url(url: str) -> str:
    try:
        p = urllib.parse.urlsplit(url.strip())
    except ValueError:
        return url.strip()
    host = (p.netloc.rsplit("@", 1)[-1] or "").lower()
    if host.startswith("www."):
        host = host[4:]
    query = urllib.parse.urlencode(
        [(k, v) for k, v in urllib.parse.parse_qsl(p.query, keep_blank_values=True) if not TRACKING_PARAMS.match(k)])
    path = p.path.rstrip("/") or "/"
    if host in X_HOSTS:  # ?s=20, ?t=… : paramètres de partage, même post
        host, query = "x.com", ""
    return urllib.parse.urlunsplit(("https", host, path, query, ""))


def article(url: str) -> str:
    """Clé de rapprochement seulement. Ne modifie jamais un lien à citer."""
    return re.sub(r"^(https://mistral\.ai)/fr/news/", r"\1/news/", normalize_url(url))


def specific(url: str) -> bool:
    p = urllib.parse.urlsplit(url)
    return p.path.rstrip("/").split("/")[-1] not in {
        "", "news", "blog", "changelog", "releases", "release-notes", "updates", "pricing", "docs"}


def source_key(url: str, title: str) -> str:
    key = article(url)
    return key if specific(key) else key + "#" + title.casefold()


def words(title: str) -> set[str]:
    return set(re.findall(r"\b\w{4,}\b", title.casefold())) - {
        "dans", "pour", "avec", "cette", "nouveau", "nouvelle", "annonce", "lance", "publie",
        "modèle", "modèles", "dévoile", "présente", "poids", "ouverts", "open", "weights"}


def related(a: str, b: str) -> bool:
    versions = r"\b([a-z]+)[ ‑-]?(\d+\.\d+)\b"
    left, right = (set(re.findall(versions, title.lower())) for title in (a, b))
    if left and right:
        return bool(left & right)
    return len(words(a) & words(b)) >= 2


def launch(title: str) -> tuple | None:
    """Signature restreinte aux lancements de poids ouverts avec acteur et produit nommés."""
    if not re.search(r"\b(?:open[- ]weights?|poids)\b", title, re.I):
        return None
    match = re.match(r"^([A-Z][\w.-]+) (?:ouvre|publie|dévoile|lance|présente) "
                     r"(?:les poids (?:de |d['’]))?([A-Z][\w.-]+(?: [A-Z][\w.-]+)*"
                     r"(?:[- ]\d+(?:\.\d+)*(?: [A-Z][\w.-]+)*)?)", title)
    return tuple(g.casefold() for g in match.groups()) if match else None


def evidence(item: Item | Observation) -> set[str]:
    return {article(u) for u in [item["url"], *item["other_urls"]]
            if specific(u) and urllib.parse.urlsplit(normalize_url(u)).hostname != "x.com"}


def observation(item: dict, provider: str, main: str, others: list[str]) -> Observation:
    def text(key: str) -> str:
        return str(item.get(key) or "").strip()

    return {"provider": provider, "url": main, "other_urls": others,
            "title": text("title"), "summary": text("summary"), "date": text("date"), "kind": text("kind"),
            "prior_event_id": text("prior_event_id"), "development": text("development"),
            "follow_up": text("follow_up"), "due_date": text("due_date")}


def restore(items: list[dict], originals: dict[str, list[dict]]) -> None:
    """Récupérer les variantes historiques sans réintroduire de lien écarté."""
    for item in items:
        if "observations" in item:
            continue
        variants = []
        allowed = {normalize_url(u) for u in [item["url"], *item["other_urls"]]}
        for provider in sorted(item["found_by"]):
            matches = [v for v in originals.get(provider, [])
                       if normalize_url(str(v.get("url", ""))) == normalize_url(item["url"])]
            if len(matches) == 1:
                variant = matches[0]
                others = [u for u in variant.get("other_urls", []) if normalize_url(u) in allowed]
                variants.append(observation(variant, provider, variant["url"], others))
            else:
                variants.append(observation(item, provider, item["url"], []))
        item["observations"] = variants


def conflicts(variants: list[Observation]) -> dict[str, list[str]]:
    result = {}
    for key in ("date", "kind", "due_date"):
        values = sorted({v[key] for v in variants if v.get(key)})
        if len(values) > 1:
            result[key] = values
    return result


def classify(prior: list[Event], group: list[Item]) -> Literal["update", "repeat"]:
    # Toute page examinée est connue, même après un rejet. Seules les suites
    # publiées complètent en revanche les faits du signalement initial.
    known = {u for e in prior for i in e["items"] for u in evidence(i)}
    old = [v for e in prior if e["status"] == "new" or e.get("coverage")
           for i in e["items"] for v in i["observations"]]
    summaries = {v["summary"] for v in old}
    developments = {v["development"] for v in old}
    confirmed = any(v["kind"] == "fait" for v in old)
    for item in group:
        for variant in item["observations"]:
            if not evidence(variant) - known:
                continue
            # Repli pour les anciens relevés, sans champ development.
            measured = re.search(r"\b(?:banc d.essai|benchmark|mesure|évalue)\b", variant["summary"], re.I)
            if (variant["development"] and variant["development"] not in developments
                    or not confirmed and variant["kind"] == "fait"
                    or measured and variant["summary"] not in summaries):
                return "update"
    return "repeat"


def previous(history: list[Event]) -> dict:
    """Dernière mention publiée, à défaut dernière piste. Ne jamais en faire une preuve."""
    event = next((e for e in reversed(history) if e.get("coverage")), history[-1])
    item = event["items"][0]
    return {"published": event["published"], "title": item["title"], "kind": item["kind"],
            "coverage": [c["text"] for c in event.get("coverage", [])]}


class Registry:
    """Index jetable. Une ligne d'historique par événement et édition, sans copie des antécédents."""

    def __init__(self):
        self.history: defaultdict[str, list[Event]] = defaultdict(list)
        self.sources = {}
        self.articles = defaultdict(set)
        self.launches = defaultdict(set)

    def index(self, event_id: str, item: Item) -> None:
        self.sources.setdefault(source_key(item["url"], item["title"]), event_id)
        for url in evidence(item):
            self.articles[(item["date"], url)].add((event_id, item["title"]))
        key = launch(item["title"])
        if key:
            self.launches[key].add((event_id, item["date"]))

    def remember(self, events: list[Event]) -> None:
        for event in events:
            self.history[event["event_id"]].append(event)
            for item in event["items"]:
                self.index(event["event_id"], item)

    def matching_launch(self, item: Item | dict) -> set[str]:
        day = dt.date.fromisoformat(item["date"])
        return {eid for eid, when in self.launches.get(launch(item["title"]), ())
                if abs((day - dt.date.fromisoformat(when)).days) <= 14}

    def identify(self, item: Item) -> str | None:
        key = source_key(item["url"], item["title"])
        if key in self.sources:
            return self.sources[key]
        # Même article précis, le même jour, avec des termes communs dans les deux titres.
        candidates = {eid for url in evidence(item)
                      for eid, title in self.articles.get((item["date"], url), ())
                      if related(title, item["title"])}
        candidates.update(self.matching_launch(item))
        for variant in item["observations"]:
            prior = variant.get("prior_event_id")
            if prior and variant["development"] and any(
                    related(variant["title"], i["title"])
                    for e in self.history.get(prior, ()) for i in e["items"]):
                candidates.add(prior)
        return candidates.pop() if len(candidates) == 1 else None

    def record(self, edition: str, published: str, items: list[Item], trends: list[dict]) -> EventReport:
        groups: defaultdict[str, list[Item]] = defaultdict(list)
        ordered = sorted(items, key=lambda x: (article(x["url"]), x["url"], x["title"], x["date"]))
        # Ancrer les suites dans l'historique avant de créer les identifiants de cette édition.
        matches = [(self.identify(item), item) for item in ordered]
        for eid, item in matches:
            if eid:
                self.index(eid, item)
        for eid, item in matches:
            if not eid:
                key = source_key(item["url"], item["title"])
                eid = self.identify(item) or "E-" + hashlib.sha256(key.encode()).hexdigest()[:20]
                self.index(eid, item)
            groups[eid].append(item)
        events: list[Event] = []
        for eid, group in groups.items():
            prior = self.history.get(eid, [])
            variants = [v for i in group for v in i["observations"]]
            status = classify(prior, group) if prior else "new"
            if status == "repeat":
                variants.extend(v for e in prior for i in e["items"] for v in i["observations"])
            event: Event = {
                "event_id": eid, "edition": edition, "published": published, "status": status,
                "previous": next((e["published"] for e in reversed(prior) if e["status"] != "repeat"), None),
                "conflicts": conflicts(variants), "items": group,
                "providers": sorted({p for i in group for p in i["found_by"]}),
                "primary_source_count": len({article(i["url"]) for i in group}),
                "independence": "unknown",
            }
            events.append(event)
        echoes = []
        for trend in trends:
            matches = self.matching_launch(trend)
            if len(matches) == 1:
                echoes.append({"event_id": matches.pop(), "url": trend["url"], "date": trend["date"]})
        for event in events:
            self.history[event["event_id"]].append(event)
        return {"version": 1, "edition": edition, "published": published, "events": events, "echoes": echoes}

    def timeline(self, start: dt.date, end: dt.date) -> list[dict]:
        """Une chronologie compacte, pas les textes complets des rapports de chaque semaine."""
        rows = []
        for eid, history in self.history.items():
            for event in history:
                items = [i for i in event["items"] if start.isoformat() <= i["date"] <= end.isoformat()]
                if not items:
                    continue
                item = min(items, key=lambda i: (i["link_check"] != "ok", -i["importance"], i["url"]))
                rows.append({"event_id": eid, "published": event["published"],
                             "status": event["status"], "conflicts": event["conflicts"],
                             "date": item["date"], "title": item["title"], "url": item["url"],
                             "importance": item["importance"], "kind": item["kind"]})
        return sorted(rows, key=lambda r: (r["date"], r["event_id"], r["url"]))

    def leads(self, start: dt.date, end: dt.date, weekly: bool = False) -> list[dict]:
        leads = []
        since = (start - dt.timedelta(days=28)).isoformat()
        for eid, history in self.history.items():
            past = [e for e in history if e["published"] <= start.isoformat() and e["status"] != "repeat"]
            if not past:
                continue
            latest = past[-1]
            # Une proposition rejetée au contrôle ne solde pas un engagement publié.
            if weekly:
                covered = next((e for e in reversed(past) if e.get("coverage")), None)
                if covered and covered.get("watch"):
                    latest = covered
            item = latest["items"][0]
            pending = [{"follow_up": v["follow_up"], "due_date": v["due_date"]}
                       for i in latest["items"] for v in i["observations"] if v.get("follow_up")
                       and (latest["published"] >= since or since <= v["due_date"] <= end.isoformat())]
            watch = latest.get("watch") if weekly else None
            if watch:
                pending = [watch] if latest["published"] >= since or since <= watch["due_date"] <= end.isoformat() else []
            if pending or latest["published"] >= since:
                due = any(p["due_date"] and p["due_date"] <= end.isoformat() for p in pending)
                leads.append({"event_id": eid, "title": item["title"], "date": item["date"],
                              "kind": item["kind"], "conflicts": latest["conflicts"], "pending": pending,
                              "due": due, "recheck": weekly and (due or bool(watch)),
                              "coverage": previous(past)["coverage"] if weekly else []})
        return sorted(leads, key=lambda row: (row["due"], row["recheck"], bool(row["pending"]),
                                              row["date"], row["event_id"]),
                      reverse=True)[:120]


def read_front_matter(text: str) -> tuple[dict, str]:
    m = re.match(r"^<!--\n(.*?)\n-->\n(.*)$", text, re.S)
    if not m:
        m = re.match(r"^---\n(.*?)\n---\n(.*)$", text, re.S)
    if not m:
        return {}, text
    meta = {}
    for line in m.group(1).splitlines():
        if ":" in line:
            k, v = line.split(":", 1)
            meta[k.strip()] = v.strip()
    return meta, m.group(2)


def replay(registry: Registry, kind: str, day: str, files: dict, read) -> list[Event]:
    """Occurrences du registre publié ou reconstruction depuis les anciennes recherches."""
    if "events.json" in files:
        report = json.loads(read(files["events.json"]))
        if report["version"] != 1 or (report["published"], report["edition"]) != (day, kind):
            raise ValueError(f"registre incompatible : {kind} {day}")
        for event in report["events"]:
            if (event["published"], event["edition"]) != (day, kind) or any(
                    i["date"] > day or any(v["date"] > day for v in i["observations"])
                    for i in event["items"]):
                raise ValueError(f"événement hors édition : {kind} {day}")
        registry.remember(report["events"])
        return report["events"]
    items, trends = [], []
    for name in sorted(files):
        if not name.endswith(".validated.json"):
            continue
        data = json.loads(read(files[name]))
        label = name.split(".")[0]
        kept = [item for item in data["kept"] if item["date"] <= day]
        originals = {}
        for provider in sorted({p for item in kept for p in item["found_by"]}):
            source = files.get(f"{label}.{provider}.json")
            if source:
                originals[provider] = [v for v in json.loads(read(source))["items"]
                                       if isinstance(v, dict) and str(v.get("date", "")) <= day]
        restore(kept, originals)
        items.extend(kept)
        trends.extend(data.get("trends_uncovered", []))
    return registry.record(kind, day, items, trends)["events"]
