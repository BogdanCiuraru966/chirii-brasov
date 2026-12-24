"""Baza comună pentru parsere.

Fiecare site are propriul modul (parsers/<site>.py) cu selectorii lui. Strategiile,
în ordine, pentru pagina de rezultate:
  1. date structurate specifice site-ului (de ex. __NEXT_DATA__ la Storia);
  2. JSON-LD (schema.org), pe care multe portaluri îl pun pentru Google;
  3. carduri HTML: linkuri care se potrivesc cu AD_HREF, plus cel mai mic
     container din jur care conține un preț.
Parserul raportează ce strategie a mers, ca `--verifica` să arate exact ce s-a
întâmplat când un site își schimbă structura.
"""
from __future__ import annotations

import json
import logging
import re
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import date
from typing import Any
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup, Tag

from ..extract import parse_date_value, parse_loose_date, parse_posted_date, parse_price
from ..models import Listing, canonical_url

log = logging.getLogger(__name__)

_SKIP_HREF = re.compile(
    r"^(?:#|javascript:|mailto:|tel:|whatsapp:|sms:)|\.(?:jpe?g|png|gif|webp|svg|css|js|pdf|xml)(?:\?|$)", re.I
)
_PAGINATION = re.compile(r"[?&](?:page|pagina|p|pag)=\d+|/pagina-?\d+|/page/\d+|/p\d+/?$", re.I)
_SOCIAL = re.compile(r"facebook\.com|instagram\.com|twitter\.com|x\.com|youtube\.com|linkedin\.com|tiktok\.com|google\.", re.I)


@dataclass
class ParseResult:
    items: list[Listing] = field(default_factory=list)
    strategie: str = ""
    avertismente: list[str] = field(default_factory=list)
    next_url: str | None = None    # pagina următoare de rezultate, dacă am găsit-o


_NEXT_TEXT = {"urmatoarea", "pagina urmatoare", "urmatoarea pagina", "inainte", "next", "›", "»", ">", "→",
              "pagina urmatoare »", "next »", "urmatoarea »", "›› ", "»»"}
_PAGE_PARAM = re.compile(r"[?&](?:page|pagina|pag|p|pg)=(\d+)", re.I)
_PAGE_PATH = re.compile(r"(?:/|-)(?:pagina|page|p)[-/]?(\d+)/?(?:$|[?#])", re.I)


def _page_number(href: str) -> int | None:
    m = _PAGE_PARAM.search(href) or _PAGE_PATH.search(href)
    return int(m.group(1)) if m else None


def find_next_url(soup: BeautifulSoup, page_url: str, page_no: int) -> str | None:
    """Linkul spre pagina `page_no + 1`, găsit în pagină, fără să știm structura site-ului.

    Ordinea: rel="next"; un link cu textul „Următoarea” / „»” / „Next” sau aria-label
    asemănător; un link al cărui număr de pagină (page=, pag=, /pagina-N) e page_no + 1;
    un link cu textul exact „page_no + 1” pe același site.
    """
    host = urlsplit(page_url).netloc.lower()
    current = canonical_url(page_url) + "?" + urlsplit(page_url).query

    def ok(href: str | None) -> str | None:
        if not href or _SKIP_HREF.search(href):
            return None
        absu = urljoin(page_url, href).split("#")[0]
        if urlsplit(absu).netloc.lower() != host:
            return None
        if canonical_url(absu) + "?" + urlsplit(absu).query == current:
            return None
        return absu

    for tag in soup.find_all(["link", "a"], rel=True):
        rel = tag.get("rel")
        rels = rel if isinstance(rel, list) else str(rel).split()
        if "next" in [r.lower() for r in rels]:
            u = ok(tag.get("href"))
            if u:
                return u
    anchors = soup.find_all("a", href=True)
    for a in anchors:
        label = re.sub(r"\s+", " ", (a.get_text(" ", strip=True) or "")).strip()
        label_n = label.lower().translate(str.maketrans("ăâîșşțţ", "aaisstt"))
        aria = str(a.get("aria-label") or a.get("title") or "").lower().translate(str.maketrans("ăâîșşțţ", "aaisstt"))
        if label_n in _NEXT_TEXT or "urmatoare" in aria or "next" in aria:
            u = ok(a["href"])
            if u:
                return u
    for a in anchors:
        if _page_number(a["href"]) == page_no + 1:
            u = ok(a["href"])
            if u:
                return u
    for a in anchors:
        if a.get_text(strip=True) == str(page_no + 1):
            u = ok(a["href"])
            if u:
                return u
    return None


def soup_of(html: str) -> BeautifulSoup:
    try:
        return BeautifulSoup(html, "lxml")
    except Exception:  # lxml lipsă: html.parser e mai lent, dar merge
        return BeautifulSoup(html, "html.parser")


def clean_text(node: Tag | BeautifulSoup, limit: int = 8000) -> str:
    return re.sub(r"\s+", " ", node.get_text(" ", strip=True))[:limit]


def price_text(node: Tag | BeautifulSoup, limit: int = 8000) -> str:
    """Textul pentru citirea prețului: elementele separate cu „¦”, ca „etaj 1” urmat de
    „450 €” să nu devină „1 450 €” (spațiul e și separator de mii)."""
    return re.sub(r"\s+", " ", node.get_text(" ¦ ", strip=True))[:limit]


def next_data(soup: BeautifulSoup) -> dict[str, Any] | None:
    tag = soup.find("script", id="__NEXT_DATA__")
    if not tag or not tag.string:
        return None
    try:
        return json.loads(tag.string)
    except json.JSONDecodeError:
        return None


def dig(obj: Any, *path: str | int, default: Any = None) -> Any:
    """dig(d, 'a', 'b', 0) == d['a']['b'][0], dar fără excepții."""
    cur = obj
    for p in path:
        if isinstance(p, int) and isinstance(cur, list) and -len(cur) <= p < len(cur):
            cur = cur[p]
        elif isinstance(p, str) and isinstance(cur, dict) and p in cur:
            cur = cur[p]
        else:
            return default
    return cur


def jsonld_objects(soup: BeautifulSoup, flatten_lists: bool = True) -> Iterator[dict[str, Any]]:
    """Toate obiectele JSON-LD, cu @graph despachetat; ItemList doar dacă `flatten_lists`.

    Pe pagina unui anunț NU despachetăm listele: acolo sunt de obicei „anunțuri similare”,
    iar prețul lor nu are ce căuta în anunțul curent.
    """
    for tag in soup.find_all("script", type="application/ld+json"):
        try:
            data = json.loads(tag.string or "")
        except (json.JSONDecodeError, TypeError):
            continue
        stack = data if isinstance(data, list) else [data]
        while stack:
            o = stack.pop(0)
            if not isinstance(o, dict):
                continue
            yield o
            for key in ("@graph", "itemListElement") if flatten_lists else ("@graph",):
                v = o.get(key)
                if isinstance(v, list):
                    stack.extend(v)
            item = o.get("item")
            if flatten_lists and isinstance(item, dict):
                stack.append(item)


def _jsonld_price(o: dict[str, Any]) -> tuple[float | None, str]:
    offers = o.get("offers")
    if isinstance(offers, list) and offers:
        offers = offers[0]
    for src in (offers, o):
        if isinstance(src, dict):
            p = src.get("price") or dig(src, "priceSpecification", "price")
            if p not in (None, ""):
                try:
                    return float(str(p).replace(",", ".")), str(src.get("priceCurrency") or "EUR")
                except ValueError:
                    pass
    return None, ""


class HtmlParser:
    """Parser configurabil. Subclasele setează doar atributele de clasă."""

    SITE: str = "generic"
    AD_HREF: re.Pattern[str] | None = None      # regex pe URL-ul absolut al anunțului
    CARD_SELECTOR: str | None = None            # CSS pentru cardul unui anunț în listă
    TITLE_SELECTOR: str | None = None           # CSS în card
    PRICE_SELECTOR: str | None = None           # CSS în card
    DETAIL_SELECTOR: str | None = None          # CSS pentru descrierea din pagina anunțului
    DETAIL_PRICE_SELECTOR: str | None = None    # CSS pentru prețul din pagina anunțului
    DATE_SELECTOR: str | None = None            # CSS în card pentru data publicării/reactualizării
    ALLOW_EXTERNAL: bool = False                # agregatoarele pot lega spre alte portaluri
    VERIFICAT: bool = False                     # True după ce există fixture real în tests/fixtures

    def __init__(self, curs_eur_ron: float = 5.0):
        self.curs = curs_eur_ron

    # ---------- URL-uri
    def prepare_url(self, url: str, price_max: int) -> str:
        """Hook: parametri de sortare / preț maxim adăugați URL-ului din config."""
        return url

    def page_url(self, url: str, page: int, base_is_page: int = 1) -> str | None:
        """URL-ul paginii `page` (2, 3, …), dacă parserul știe paginarea site-ului.

        None = o caută automat în pagină (find_next_url). `base_is_page` = pagina pe care
        se află deja `url`."""
        return None

    # ---------- pagina de listă
    def parse_list(self, html: str, page_url: str, zona: str, page_no: int = 1) -> ParseResult:
        soup = soup_of(html)
        res = ParseResult()
        res.next_url = self.page_url(page_url, page_no + 1, base_is_page=page_no) or find_next_url(soup, page_url, page_no)
        strategies = [("structurat", self.structured_list), ("json-ld", self.jsonld_list), ("carduri", self.card_list)]
        if self.AD_HREF is not None:
            # Dacă regex-ul de link nu se mai potrivește (site schimbat), mai încercăm o dată fără el.
            strategies.append(("carduri-fara-regex", self._card_list_relaxed))
        for name, fn in strategies:
            try:
                items = fn(soup, page_url, zona)
            except Exception as e:  # un parser stricat nu trebuie să oprească restul
                res.avertismente.append(f"strategia {name} a aruncat {type(e).__name__}: {e}")
                log.exception("%s: strategia %s a eșuat", self.SITE, name)
                continue
            items = [i for i in items if i.pret]
            if items:
                for it in items:
                    it.pret_sursa = it.pret_sursa or ("text" if name.startswith("carduri") else "structurat")
                res.items = self._dedupe(items)
                res.strategie = name
                if name == "carduri-fara-regex":
                    res.avertismente.append(f"AD_HREF din parsers/{self.SITE}.py nu se mai potrivește; verifică selectorii")
                return res
        return res

    def _card_list_relaxed(self, soup: BeautifulSoup, page_url: str, zona: str) -> list[Listing]:
        self._relaxed = True
        try:
            return self._cards_from_links(soup, page_url, zona)
        finally:
            self._relaxed = False

    def structured_list(self, soup: BeautifulSoup, page_url: str, zona: str) -> list[Listing]:
        return []

    def jsonld_list(self, soup: BeautifulSoup, page_url: str, zona: str) -> list[Listing]:
        out: list[Listing] = []
        for o in jsonld_objects(soup):
            url = o.get("url") or o.get("@id")
            if not isinstance(url, str) or not url.startswith("http"):
                continue
            if not self._accept_href(url, page_url):
                continue
            price, cur = _jsonld_price(o)
            if price is None:
                continue
            eur = round(price / self.curs) if cur.upper() in ("RON", "LEI") else round(price)
            title = str(o.get("name") or "")
            posted = parse_date_value(o.get("datePosted") or o.get("datePublished"))
            out.append(Listing(url=url, site=self.SITE, zona=zona, titlu=title, pret=eur,
                               text=f"{title} {o.get('description') or ''}"[:800],
                               publicat=posted.isoformat() if posted else None))
        return out

    def _accept_href(self, href: str, page_url: str) -> bool:
        if _SOCIAL.search(href) or _PAGINATION.search(href):
            return False
        if canonical_url(href) == canonical_url(page_url):
            return False
        same_host = urlsplit(href).netloc.lower() == urlsplit(page_url).netloc.lower()
        if not same_host and not self.ALLOW_EXTERNAL:
            return False
        if self.AD_HREF is not None and not getattr(self, "_relaxed", False):
            return bool(self.AD_HREF.search(href))
        # fără regex: cel puțin două segmente în cale (exclude meniuri de tip /contact)
        return len([p for p in urlsplit(href).path.split("/") if p]) >= 2

    def card_list(self, soup: BeautifulSoup, page_url: str, zona: str) -> list[Listing]:
        if self.CARD_SELECTOR:
            cards = soup.select(self.CARD_SELECTOR)
            out = [x for x in (self._from_card(c, page_url, zona) for c in cards) if x]
            if out:
                return out
            log.warning("%s: CARD_SELECTOR %r nu a găsit nimic; încerc detecția automată", self.SITE, self.CARD_SELECTOR)
        return self._cards_from_links(soup, page_url, zona)

    def _from_card(self, card: Tag, page_url: str, zona: str) -> Listing | None:
        link = None
        for a in card.find_all("a", href=True):
            href = urljoin(page_url, a["href"])
            if not _SKIP_HREF.search(a["href"]) and self._accept_href(href, page_url):
                link = href
                break
        if not link:
            return None
        text = clean_text(card, 800)
        title_el = card.select_one(self.TITLE_SELECTOR) if self.TITLE_SELECTOR else card.find(["h2", "h3", "h4"])
        price_el = card.select_one(self.PRICE_SELECTOR) if self.PRICE_SELECTOR else None
        price = parse_price(price_text(price_el) if price_el else price_text(card, 800), self.curs)
        date_el = card.select_one(self.DATE_SELECTOR) if self.DATE_SELECTOR else None
        posted = (parse_loose_date(clean_text(date_el, 120), date.today()) if date_el is not None
                  else parse_posted_date(text, date.today()))
        return Listing(url=link.split("#")[0], site=self.SITE, zona=zona,
                       titlu=clean_text(title_el, 200) if title_el else "", pret=price, text=text,
                       publicat=posted.isoformat() if posted else None)

    def _cards_from_links(self, soup: BeautifulSoup, page_url: str, zona: str) -> list[Listing]:
        anchors: list[tuple[Tag, str]] = []
        for a in soup.find_all("a", href=True):
            raw = a["href"].strip()
            if _SKIP_HREF.search(raw):
                continue
            href = urljoin(page_url, raw).split("#")[0]
            if self._accept_href(href, page_url):
                anchors.append((a, href))
        keys_by_node: dict[int, set[str]] = {}

        def ad_keys(node: Tag) -> set[str]:
            nid = id(node)
            if nid not in keys_by_node:
                ks = set()
                for a in node.find_all("a", href=True):
                    h = urljoin(page_url, a["href"].strip()).split("#")[0]
                    if self._accept_href(h, page_url):
                        ks.add(canonical_url(h))
                keys_by_node[nid] = ks
            return keys_by_node[nid]

        out: list[Listing] = []
        for a, href in anchors:
            key = canonical_url(href)
            card: Tag = a
            best: Tag | None = None
            for _ in range(7):
                parent = card.parent
                if not isinstance(parent, Tag) or parent.name in ("body", "html"):
                    break
                if len(ad_keys(parent) - {key}) > 0:
                    break  # am urcat în containerul listei
                card = parent
                if parse_price(price_text(card, 600), self.curs):
                    best = card
            if best is None:
                continue
            text = clean_text(best, 800)
            heading = best.find(["h2", "h3", "h4"])
            title = clean_text(heading, 200) if heading else a.get_text(" ", strip=True)[:200]
            posted = parse_posted_date(text, date.today())
            out.append(Listing(url=href, site=self.SITE, zona=zona, titlu=title,
                               pret=parse_price(price_text(best, 800), self.curs), text=text,
                               publicat=posted.isoformat() if posted else None))
        return out

    @staticmethod
    def _dedupe(items: list[Listing]) -> list[Listing]:
        seen: dict[str, Listing] = {}
        for it in items:
            prev = seen.get(it.key)
            if prev is None:
                seen[it.key] = it
            else:  # același anunț apare ca link pe imagine și pe titlu: păstrăm titlul mai lung
                if len(it.titlu) > len(prev.titlu):
                    prev.titlu = it.titlu
                if len(it.text) > len(prev.text):
                    prev.text = it.text
        return list(seen.values())

    # ---------- pagina de anunț
    def parse_detail(self, html: str, listing: Listing) -> None:
        """Completează `listing` cu descrierea, prețul de pe pagină și data publicării."""
        soup = soup_of(html)
        self.structured_detail(soup, listing)
        for o in jsonld_objects(soup, flatten_lists=False):
            if listing.suprafata is None:
                fs = o.get("floorSize")
                val = fs.get("value") if isinstance(fs, dict) else fs
                try:
                    area = float(str(val).replace(",", ".")) if val else None
                    listing.suprafata = area if area and 12 <= area <= 250 else None
                except ValueError:
                    pass
            rooms = o.get("numberOfRooms")
            if rooms and "camere" not in listing.structurat:
                listing.structurat["camere"] = rooms
            if not listing.descriere and isinstance(o.get("description"), str):
                listing.descriere = o["description"][:6000]
            if listing.pret_pagina is None:
                url = o.get("url")
                if not url or canonical_url(str(url)) == listing.key:
                    price, cur = _jsonld_price(o)
                    if price:
                        listing.pret_pagina = round(price / self.curs) if cur.upper() in ("RON", "LEI") else round(price)
            if listing.publicat is None:
                d = parse_date_value(o.get("datePosted") or o.get("datePublished"))
                listing.publicat = d.isoformat() if d else None

        if listing.pret_pagina is None:
            listing.pret_pagina = self._meta_price(soup)

        main = soup.select_one(self.DETAIL_SELECTOR) if self.DETAIL_SELECTOR else None
        if listing.pret_pagina is None and self.DETAIL_PRICE_SELECTOR:
            el = soup.select_one(self.DETAIL_PRICE_SELECTOR)
            if el is not None:
                listing.pret_pagina = parse_price(el.get("content") or clean_text(el, 200), self.curs)

        # Textul paginii, fără meniuri/subsol (și fără blocurile de „anunțuri similare” din <aside>).
        for bad in soup(["script", "style", "noscript", "nav", "footer", "header", "aside", "form", "svg"]):
            bad.decompose()
        page_node = soup.find("main") or soup.body or soup
        page_text = clean_text(page_node, 12000)
        page_price_text = price_text(page_node, 12000)

        if not listing.descriere:
            node = main if main is not None else page_node
            listing.descriere = clean_text(node, 6000)
        if listing.pret_pagina is None:
            # Doar sume etichetate („Preț: …”, „Chirie: …”) din prima parte a paginii.
            listing.pret_pagina = parse_price(page_price_text[:4000], self.curs, doar_etichetat=True)
        if listing.publicat is None:
            d = parse_posted_date(page_text, date.today())
            listing.publicat = d.isoformat() if d else None
        if not listing.titlu:
            og = soup.find("meta", property="og:title")
            if og and og.get("content"):
                listing.titlu = str(og["content"])[:200]
        listing.detalii_ok = bool(listing.descriere)

    def _meta_price(self, soup: BeautifulSoup) -> int | None:
        for prop in ("product:price:amount", "og:price:amount"):
            el = soup.find("meta", attrs={"property": prop})
            if el and el.get("content"):
                cur_el = soup.find("meta", attrs={"property": prop.replace("amount", "currency")})
                cur = str(cur_el.get("content", "EUR")) if cur_el else "EUR"
                try:
                    val = float(str(el["content"]).replace(",", "."))
                except ValueError:
                    continue
                return round(val / self.curs) if cur.upper() in ("RON", "LEI") else round(val)
        return None

    def structured_detail(self, soup: BeautifulSoup, listing: Listing) -> None:
        """Hook pentru site-urile cu date structurate în pagina anunțului."""
        return None
