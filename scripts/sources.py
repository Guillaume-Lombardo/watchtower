"""Lecture directe des sources publiques. Aucun proxy, cookie ou lien extrait du HTML."""
from __future__ import annotations

import http.client
import ipaddress
import re
import socket
import urllib.parse
from contextlib import contextmanager
from html.parser import HTMLParser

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
    secure = parts.scheme == "https"
    addresses = socket.getaddrinfo(host + ".", 443 if secure else 80, socket.AF_INET, socket.SOCK_STREAM)
    address = ipaddress.IPv4Address(addresses[0][4][0])
    if not address.is_global or address.is_multicast or address.is_reserved:
        raise ValueError("destination non publique")
    connection = (http.client.HTTPSConnection if secure else http.client.HTTPConnection)(host, timeout=10)
    connection._create_connection = lambda target, *args: socket.create_connection((str(address), target[1]), *args)
    try:
        path = urllib.parse.urlunsplit(("", "", parts.path or "/", parts.query, ""))
        connection.request("GET", path, headers=headers)
        with connection.getresponse() as response:
            yield response  # http.client ne suit aucune redirection.
    finally:
        connection.close()


def read_page(url: str, user_agent: str) -> tuple[int, str]:
    headers = {"User-Agent": user_agent, "Accept": "text/html", "Accept-Language": "fr,en;q=0.8"}
    with public_response(url, headers) as response:
        if response.status != 200 or "html" not in response.headers.get("Content-Type", "").lower():
            return response.status, ""
        return response.status, response.read(600_000).decode("utf-8", errors="replace")


class Article(HTMLParser):
    """Exclure les scripts, métadonnées et menus. Préférer le corps de l'article."""
    skip = {"script", "style", "noscript", "svg", "nav", "footer", "aside", "template", "head"}
    blocks = {"p", "h1", "h2", "h3", "li", "blockquote", "td", "th", "abstract"}

    def __init__(self):
        super().__init__()
        self.parts = []
        self.article = []
        self.inside = False
        self.hidden = []
        self.block = None

    def handle_starttag(self, tag, attrs):
        if tag == "body" and "head" in self.hidden:
            self.handle_endtag("head")
        if tag in self.skip:
            self.hidden.append(tag)
        elif self.hidden:
            return
        elif tag == "article":
            self.inside = True
        elif tag in self.blocks:
            self.block = tag
            self.handle_data(" ")
        elif tag == "br":
            self.handle_data(" ")

    def handle_endtag(self, tag):
        if self.hidden:
            if tag in self.skip and tag in self.hidden:
                del self.hidden[len(self.hidden) - 1 - self.hidden[::-1].index(tag):]
            return
        if tag == "article":
            self.inside = False
        if tag == self.block:
            self.block = None

    def handle_data(self, data):
        if self.block and not self.hidden:
            self.parts.append(data)
            if self.inside:
                self.article.append(data)


def excerpt(body: str) -> str:
    page = Article()
    try:
        page.feed(body)
        page.close()
    except (ValueError, AssertionError):
        return ""
    for parts in (page.article, page.parts):
        text = " ".join("".join(parts).split())
        if len(text) >= 80:
            return text[:MAX_EXCERPT]
    return ""
