"""Lecture directe des sources publiques. Aucun proxy, cookie ou lien extrait du HTML."""
from __future__ import annotations

import datetime as dt
import http.client
import ipaddress
import re
import socket
import urllib.parse
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from html.parser import HTMLParser

if __package__:
    from . import publication
else:
    import publication

MAX_EXCERPT = 3000
MAX_URLS = 360  # 2 recherches de 45 sujets, 4 liens chacune


def public_url(url: str) -> bool:
    # Aussi utilisé pour les destinations Markdown. Pas de paramètres opaques ni d'identifiants.
    return bool(re.fullmatch(
        r"https?://(?:[A-Za-z0-9-]+\.)+[A-Za-z]{2,63}(?:/[A-Za-z0-9._~%/+,:=-]*)?"
        r"(?:\?(?:id|v|p|page|s|lang)=[\w.-]{1,64})?(?:#[\w.-]+)?", url, re.ASCII)
        and len(url) <= 1024)


@contextmanager
def public_response(url: str, headers: dict[str, str]):
    """Épingler une IPv4 publique au socket en gardant le nom pour Host et TLS."""
    if not public_url(url):
        raise ValueError("adresse non admise")
    parts = urllib.parse.urlsplit(url)
    host = parts.hostname
    assert host is not None  # public_url impose un nom de domaine.
    secure = parts.scheme == "https"
    addresses = socket.getaddrinfo(host + ".", 443 if secure else 80, socket.AF_INET, socket.SOCK_STREAM)
    address = ipaddress.IPv4Address(addresses[0][4][0])
    if not address.is_global or address.is_multicast or address.is_reserved:
        raise ValueError("destination non publique")
    connection = (http.client.HTTPSConnection if secure else http.client.HTTPConnection)(host, timeout=10)
    # Point d'injection de http.client absent des annotations de la bibliothèque standard.
    connection._create_connection = (  # ty: ignore[missing-attribute]
        lambda target, *args: socket.create_connection((str(address), target[1]), *args)
    )
    try:
        path = urllib.parse.urlunsplit(("", "", parts.path or "/", parts.query, ""))
        connection.request("GET", path, headers=headers)
        with connection.getresponse() as response:
            yield response  # http.client ne suit aucune redirection.
    finally:
        connection.close()


MAX_REDIRECTS = 3
REDIRECTS = {301, 302, 303, 307, 308}


def redirect_target(current: str, location: str) -> str | None:
    """Ne jamais publier ni journaliser la cible fournie par le serveur."""
    if (not location or len(location) > 1024 or not re.fullmatch(r"[!-~]+", location)
            or "\\" in location or location.startswith("///")):
        return None
    try:
        raw = urllib.parse.urlsplit(location)
        if (raw.scheme or location.startswith("//")) and not raw.hostname:
            return None
        target = urllib.parse.urljoin(current, location).partition("#")[0]
        before = urllib.parse.urlsplit(current)
        after = urllib.parse.urlsplit(target)
    except ValueError:
        return None
    if after.scheme != "https" or (before.path.strip("/") and not after.path.strip("/")):
        return None
    # Une redirection ne doit pas changer le post dont l'identifiant donne la date.
    if re.search(r"(?:^|\.)(?:x\.com|twitter\.com|t\.co)$", before.hostname or ""):
        return None
    crossing = before.hostname != after.hostname
    if crossing and not (before.hostname == "deepmind.google" and after.hostname == "blog.google"
                         and re.fullmatch(r"/blog/[A-Za-z0-9_-]+/?", before.path)):
        return None
    # Après le saut depuis DeepMind, rester dans la rubrique du blog.
    if crossing or (before.hostname == "blog.google" and before.path.startswith("/innovation-and-ai/")):
        if not re.fullmatch(r"/innovation-and-ai/(?:[A-Za-z0-9_-]+/)*[A-Za-z0-9_-]+/?", after.path):
            return None
        # Le flux DeepMind ajoute parfois uniquement des paramètres de suivi.
        if after.query and all(re.fullmatch(r"utm_(source|medium|campaign|content)=[^&]*", field)
                               for field in after.query.split("&")):
            target = target.partition("?")[0]
    return target if public_url(target) else None


def read_page(url: str, user_agent: str) -> tuple[int, str, str]:
    """Lire le HTML et rendre l'adresse effective pour les métadonnées de l'article."""
    headers = {"User-Agent": user_agent, "Accept": "text/html", "Accept-Language": "fr,en;q=0.8"}
    seen = set()
    while True:
        seen.add(url.partition("#")[0])
        with public_response(url, headers) as response:
            status = response.status
            if status not in REDIRECTS:
                if status != 200 or "html" not in response.headers.get("Content-Type", "").lower():
                    return status, "", url
                return status, response.read(600_000).decode("utf-8", errors="replace"), url
            locations = response.headers.get_all("Location", [])
            if len(locations) != 1 or len(seen) > MAX_REDIRECTS:
                return status, "", url
            target = redirect_target(url, locations[0])
            if not target or target in seen:
                return status, "", url
            url = target


@dataclass
class Content:
    parts: list[str] = field(default_factory=list)
    dates: set[dt.date] = field(default_factory=set)
    title: bool = False
    body: bool = False
    subheading: bool = False
    in_main: bool = False
    datelines: set[dt.date] = field(default_factory=set)

    def add_date(self, value: str):
        if date := publication.day(value):
            self.dates.add(date)

    def text(self) -> str:
        text = " ".join("".join(self.parts).split())
        return text[:MAX_EXCERPT] if len(text) >= 80 else ""


@dataclass
class Context:
    tag: str
    content: Content
    hidden: bool = False
    block: bool = False
    foreign: bool = False
    published: bool = False
    jsonld: bool = False
    link: bool = False
    dateline: int | None = None


class Article(HTMLParser):
    """Séparer le corps principal, les articles voisins et les métadonnées."""
    skip = {"style", "noscript", "svg", "nav", "footer", "aside", "template", "textarea", "button", "dialog"}
    blocks = {"p", "h1", "h2", "h3", "li", "blockquote", "td", "th", "abstract"}
    void = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param",
            "source", "track", "wbr"}

    def __init__(self, url: str):
        super().__init__()
        self.url = url
        self.host = urllib.parse.urlsplit(url).hostname
        self.page = Content()
        self.main = Content(in_main=True)
        self.articles = []
        self.stack = [Context("", self.page)]
        self.meta = Content()
        self.structured = set()

    def handle_starttag(self, tag, attrs):
        if tag == "body":
            self.handle_endtag("head")
        if len(self.stack) >= 256:
            raise ValueError("HTML trop imbriqué")
        attr = {k: v or "" for k, v in attrs}
        kind = attr.get("itemtype", "").rsplit("/", 1)[-1]
        prop = attr.get("itemprop", "").lower()
        parent = self.stack[-1]
        article = tag == "article" or (tag not in {"html", "body", "main"} and kind in publication.ARTICLES)
        nested = parent.content is not self.main and parent.content is not self.page
        # Un article sans schéma propre peut prolonger le conteneur de ses métadonnées.
        if nested and tag == "article" and not kind and "itemscope" not in attr:
            wrapper = (not prop and parent.tag == "div" and parent.content.dates and not parent.content.parts
                       and not any(frame.tag == "article" for frame in self.stack))
            if prop == "articlebody" or wrapper:
                article = False
        parent.dateline = None  # Un libellé, lien ou autre balise invalide la date en texte seul.
        ctx = replace(parent, tag=tag)
        if tag not in self.void:
            self.stack.append(ctx)
        # Une carte peut placer son titre dans le lien dont on exclut le texte.
        if tag in ("h2", "h3", "h4", "h5", "h6") and not parent.hidden:
            parent.content.subheading = True
        if (parent.hidden or tag in self.skip or "hidden" in attr or attr.get("aria-hidden") == "true"
                or (article and nested and (parent.content.title or parent.content.body or parent.content.dates))
                or (parent.link and (tag in self.blocks or article))):
            ctx.hidden = True
            return
        if article:
            ctx.content = Content(in_main=parent.content.in_main)
            self.articles.append(ctx.content)
        elif tag == "main" and parent.content is self.page:
            ctx.content = self.main

        ctx.link |= tag == "a"
        if (tag in {"a", "blockquote", "figure"} or prop == "datemodified"
                or (kind and kind != "WebPage" and kind not in publication.ARTICLES)):
            ctx.foreign = True
        if not ctx.foreign:
            self.metadata(ctx, attr, prop)

        if prop in ("mainentity", "articlebody") and not ctx.foreign:
            ctx.content.body = True
        if tag in self.blocks or prop == "articlebody":
            ctx.block = True
            ctx.content.parts.append(" ")
        elif tag in ("br", "div") and ctx.block:
            ctx.content.parts.append(" ")
        if tag == "h1":
            ctx.content.title = True
        if (tag == "p" and not ctx.foreign and not ctx.content.title and "text-meta" in attr.get("class", "").split()
                and ((self.host == "openai.com" and self.articles and ctx.content is self.articles[-1])
                     or (self.host == "deploymentsafety.openai.com" and ctx.content is self.main))):
            ctx.dateline = len(ctx.content.parts)

    def metadata(self, ctx, attr, prop):
        if ctx.tag == "meta":
            keys = {attr.get(k, "").lower() for k in ("property", "name", "itemprop")}
            if keys & publication.META:
                if all(frame.tag in ("", "html", "head") for frame in self.stack):
                    self.meta.add_date(attr.get("content", ""))
                elif prop == "datepublished":
                    ctx.content.add_date(attr.get("content", ""))
        elif ctx.tag == "link" and "mainentityofpage" in prop.split() and self.url and attr.get("href") == self.url:
            ctx.content.body = True
        elif ctx.tag == "script":
            ctx.jsonld = attr.get("type", "").lower() == "application/ld+json"
        elif ctx.tag == "time" and (prop == "datepublished" or ctx.published or "pubdate" in attr):
            ctx.content.add_date(attr.get("datetime", ""))
        elif prop == "datepublished":
            ctx.published = True

    def handle_endtag(self, tag):
        for i in range(len(self.stack) - 1, 0, -1):
            ctx = self.stack[i]
            if ctx.tag == tag:
                if ctx.dateline is not None:
                    text = "".join(ctx.content.parts[ctx.dateline:]).strip()
                    if date := publication.openai_day(self.host, text):
                        ctx.content.datelines.add(date)
                del self.stack[i:]
                return

    def handle_data(self, data):
        ctx = self.stack[-1]
        if ctx.hidden:
            return
        if ctx.jsonld:
            dates = self.structured if ctx.content is self.page else ctx.content.dates
            dates.update(publication.structured_dates(data, self.url))
        elif ctx.block and ctx.tag != "script" and not any(f.tag == "head" for f in self.stack):
            ctx.content.parts.append(data)

    def result(self) -> tuple[str, dt.date | None]:
        # Un titre ou un corps balisé désigne l'article. Il peut aussi suivre le titre de main.
        main = self.main if self.main.parts or any(a.in_main for a in self.articles) else self.page
        articles = [a for a in self.articles if a.in_main]
        if not articles and main is self.page:
            articles = self.articles
        marked = [a for a in articles if a.title or a.body]
        primary = marked[0] if len(marked) == 1 else None
        text = main.text()
        dates = self.structured | main.dates
        if main.title:
            dates.update(main.datelines)
        if not marked and articles:
            # La longueur aide à sélectionner du texte, jamais à attribuer une date.
            first = articles[0]
            if len(articles) == 1 and not main.title and not text:
                primary = first
            elif not first.dates and len(first.text()) > len(text):
                text = first.text()
            elif (len(articles) == 1 and main.title and not text and not first.subheading
                  and len(first.dates) == 1 and first.dates == self.meta.dates):
                text = first.text()
        if primary:
            article_text = primary.text()
            if article_text or not text:
                dates.update(primary.dates)
                if primary.title:
                    dates.update(primary.datelines)
            text = article_text or text
        if len(articles) == 1 and main is self.page and not articles[0].text():
            text = Content(articles[0].parts + self.page.parts).text()
        dates = self.meta.dates or dates
        return text, next(iter(dates)) if len(dates) == 1 else None


def extract(body: str, url: str = "") -> tuple[str, dt.date | None]:
    page = Article(url)
    try:
        page.feed(body)
        page.close()
    except (ValueError, AssertionError):
        return "", None
    return page.result()


def excerpt(body: str) -> str:
    return extract(body)[0]
