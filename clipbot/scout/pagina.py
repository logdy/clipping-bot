"""Transforma un fisier .html sau .txt in linii de text si linkuri."""
from html.parser import HTMLParser
from pathlib import Path
from typing import List, Tuple
from urllib.parse import urljoin

BLOC = {"p", "div", "li", "br", "h1", "h2", "h3", "h4", "tr", "td", "section", "button", "a"}
IGNORA = {"script", "style", "noscript", "template", "svg"}


class _Extractor(HTMLParser):
    def __init__(self, baza: str):
        super().__init__(convert_charrefs=True)
        self.baza, self.text, self.linkuri = baza, [], []
        self._ignora, self._href, self._eticheta = 0, None, []

    def handle_starttag(self, tag, attrs):
        if tag in IGNORA:
            self._ignora += 1
        if tag in BLOC:
            self.text.append("\n")
        if tag == "a":
            self._href, self._eticheta = dict(attrs).get("href"), []

    def handle_endtag(self, tag):
        if tag in IGNORA and self._ignora:
            self._ignora -= 1
        if tag == "a" and self._href:
            url = urljoin(self.baza, self._href)
            eticheta = " ".join(" ".join(self._eticheta).split())
            if url.startswith(("http://", "https://")) and eticheta:
                self.linkuri.append((eticheta, url))
            self._href = None
        if tag in BLOC:
            self.text.append("\n")

    def handle_data(self, data):
        if self._ignora:
            return
        self.text.append(data)
        if self._href:
            self._eticheta.append(data)


def linii_din_text(text: str) -> List[str]:
    return [l for l in (" ".join(x.split()) for x in text.splitlines()) if l]


def din_html(html: str, baza: str = "") -> Tuple[List[str], list]:
    e = _Extractor(baza)
    e.feed(html)
    e.close()
    return linii_din_text("".join(e.text)), e.linkuri


def din_fisier(cale: Path) -> Tuple[List[str], list]:
    continut = cale.read_text(encoding="utf-8-sig", errors="replace")
    if cale.suffix.lower() in {".html", ".htm"}:
        return din_html(continut)
    return linii_din_text(continut), []
