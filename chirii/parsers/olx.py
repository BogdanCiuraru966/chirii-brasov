"""OLX.ro: rulat doar local, în browser (python -m chirii --local).

Lista:  window.__PRERENDERED_STATE__ (JSON), apoi cardurile [data-cy="l-card"].
        Linkurile: https://www.olx.ro/d/oferta/<slug>-ID....html; unele anunțuri OLX duc pe storia.ro.
        Data: „Brasov - Reactualizat la 21 decembrie 2026” / „Brasov - 30 noiembrie 2026”.
Anunț:  JSON-LD (preț), descrierea [data-cy="ad_description"], parametrii
        (Persoana fizica / Firma, suprafață, etaj).
Structura JSON nu e verificată pe o pagină salvată; dacă lipsește, rămân cardurile.
"""
from __future__ import annotations

import json
import re
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from bs4 import BeautifulSoup

from ..extract import parse_date_value
from ..models import Listing
from .base import HtmlParser, clean_text, dig

_STATE = re.compile(r'window\.__PRERENDERED_STATE__\s*=\s*("(?:\\.|[^"\\])*")')


class OlxParser(HtmlParser):
    SITE = "olx"
    AD_HREF = re.compile(r"olx\.ro/d/oferta/|storia\.ro/ro/oferta/")
    CARD_SELECTOR = '[data-cy="l-card"]'
    TITLE_SELECTOR = 'h4, h6, [data-cy="ad-card-title"]'
    PRICE_SELECTOR = '[data-testid="ad-price"]'
    DATE_SELECTOR = '[data-testid="location-date"]'
    DETAIL_SELECTOR = '[data-cy="ad_description"], [data-testid="ad_description"]'
    DETAIL_PRICE_SELECTOR = '[data-testid="ad-price-container"]'
    ALLOW_EXTERNAL = True

    def page_url(self, url: str, page: int, base_is_page: int = 1) -> str | None:
        parts = urlsplit(url)
        q = dict(parse_qsl(parts.query, keep_blank_values=True))
        q["page"] = str(page)
        return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(q), ""))

    def structured_list(self, soup: BeautifulSoup, page_url: str, zona: str) -> list[Listing]:
        tag = soup.find("script", string=_STATE)
        if not tag:
            return []
        m = _STATE.search(tag.string or "")
        try:
            state = json.loads(json.loads(m.group(1))) if m else None
        except (json.JSONDecodeError, TypeError):
            return []
        ads = dig(state, "listing", "listing", "ads") or []
        return [x for x in (self._from_state(ad, zona) for ad in (ads if isinstance(ads, list) else [])) if x]

    def _from_state(self, ad: Any, zona: str) -> Listing | None:
        if not isinstance(ad, dict) or not ad.get("url"):
            return None
        reg = dig(ad, "price", "regularPrice") or {}
        try:
            val = float(reg.get("value"))
        except (TypeError, ValueError):
            return None
        cur = str(reg.get("currencyCode") or "EUR").upper()
        price = round(val / self.curs) if cur in ("RON", "LEI") else round(val)
        params = " | ".join(
            f"{p.get('name')}: {p.get('value') or p.get('normalizedValue')}"
            for p in ad.get("params") or [] if isinstance(p, dict)
        )
        loc = " ".join(str(x) for x in (dig(ad, "location", "cityName"), dig(ad, "location", "districtName")) if x)
        posted = parse_date_value(ad.get("createdTime"))
        struct: dict[str, Any] = {}
        if ad.get("isBusiness") is True:
            struct["vanzator"] = "agentie"
        elif ad.get("isBusiness") is False:
            struct["vanzator"] = "proprietar"
        title = str(ad.get("title") or "")
        return Listing(url=str(ad["url"]), site=self.SITE, zona=zona, titlu=title, pret=price,
                       text=f"{title} {loc} {params} {str(ad.get('description') or '')[:400]}"[:800],
                       structurat=struct, pret_sursa="structurat",
                       publicat=posted.isoformat() if posted else None)

    def structured_detail(self, soup: BeautifulSoup, listing: Listing) -> None:
        box = soup.select_one('[data-testid="ad-parameters-container"]')
        if box is None:
            return
        params = clean_text(box, 1500)
        low = params.lower()
        if "persoana fizica" in low or "persoană fizică" in low:
            listing.structurat["vanzator"] = "proprietar"
        elif re.search(r"\bfirm[aă]\b", low):
            listing.structurat["vanzator"] = "agentie"
        desc = soup.select_one(self.DETAIL_SELECTOR or "")
        listing.descriere = f"{clean_text(desc, 6000) if desc else ''}\n{params}".strip()
