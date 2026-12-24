"""Storia.ro: Next.js, datele vin în <script id="__NEXT_DATA__">.

Lista:   props.pageProps.data.searchAds.items[]
Anunț:   props.pageProps.ad
Dacă structura se schimbă, cădem pe o căutare recursivă după obiecte cu `slug`
și `totalPrice` (vechiul comportament), apoi pe strategiile generice.
"""
from __future__ import annotations

import re
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from bs4 import BeautifulSoup

from ..extract import parse_date_value
from ..models import Listing
from .base import HtmlParser, clean_text, dig, next_data, soup_of


def _price(obj: Any, curs: float) -> int | None:
    """Doar `totalPrice`. ATENȚIE: `rentPrice` NU e chiria, ci o sumă lunară suplimentară
    (de regulă mult mai mică). Vechiul cod cădea pe ea când lipsea totalPrice, de aici
    prețurile prea mici. Fără totalPrice, prețul se ia de pe pagina anunțului."""
    if isinstance(obj, dict) and obj.get("hidePrice") is True:
        return None
    for key in ("totalPrice",):
        p = obj.get(key) if isinstance(obj, dict) else None
        if isinstance(p, dict) and p.get("value") not in (None, ""):
            try:
                val = float(p["value"])
            except (TypeError, ValueError):
                continue
            return round(val / curs) if str(p.get("currency", "EUR")).upper() in ("RON", "LEI") else round(val)
    return None


def _location_text(item: dict[str, Any]) -> str:
    parts: list[str] = []
    for loc in dig(item, "location", "reverseGeocoding", "locations", default=[]) or []:
        if isinstance(loc, dict) and loc.get("fullName"):
            parts.append(str(loc["fullName"]))
    street = dig(item, "location", "address", "street", "name")
    if street:
        parts.append(str(street))
    if item.get("locationLabel"):
        label = item["locationLabel"]
        parts.append(label.get("value", "") if isinstance(label, dict) else str(label))
    return " ".join(parts)


def _seller(item: dict[str, Any]) -> str | None:
    if item.get("isPrivateOwner") is True:
        return "proprietar"
    adv = str(item.get("advertiserType") or "").lower()
    if adv in ("private", "private_owner"):
        return "proprietar"
    if adv in ("agency", "business", "developer"):
        return "agentie"
    if isinstance(item.get("agency"), dict) and item["agency"]:
        return "agentie"
    if item.get("isPrivateOwner") is False:
        return "agentie"
    return None


def _posted(item: dict[str, Any]) -> str | None:
    """Data primei publicări; `pushedUpAt` e doar reactualizarea (anunțul „urcat” în listă)."""
    for key in ("createdAtFirst", "dateCreatedFirst", "dateCreated", "createdAt"):
        d = parse_date_value(item.get(key))
        if d:
            return d.isoformat()
    return None


def _set_query(url: str, **params: str) -> str:
    parts = urlsplit(url)
    q = dict(parse_qsl(parts.query, keep_blank_values=True))
    for k, v in params.items():
        q.setdefault(k, v)  # ce ai pus tu în config are prioritate
    return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(q), parts.fragment))


class StoriaParser(HtmlParser):
    SITE = "storia"
    AD_HREF = re.compile(r"storia\.ro/ro/oferta/")
    DETAIL_SELECTOR = '[data-cy="adPageAdDescription"]'
    BASE = "https://www.storia.ro"

    def prepare_url(self, url: str, price_max: int) -> str:
        # Cele mai noi primele și fără anunțuri peste plafon: încap mai multe relevante pe pagina 1.
        return _set_query(url, priceMax=str(price_max), by="LATEST", direction="DESC")

    def page_url(self, url: str, page: int, base_is_page: int = 1) -> str | None:
        parts = urlsplit(url)
        q = dict(parse_qsl(parts.query, keep_blank_values=True))
        q["page"] = str(page)
        return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(q), parts.fragment))

    def _listing_from_item(self, item: dict[str, Any], zona: str) -> Listing | None:
        slug = item.get("slug")
        price = _price(item, self.curs)
        if not slug or price is None:
            return None
        title = str(item.get("title") or "")
        struct: dict[str, Any] = {
            "id": item.get("id"),
            "camere": item.get("roomsNumber"),
            "etaj": item.get("floorNumber"),
            "suprafata": item.get("areaInSquareMeters"),
            "vanzator": _seller(item),
            "agentie": dig(item, "agency", "name"),
            "reactualizat": item.get("pushedUpAt"),
        }
        lst = Listing(
            url=f"{self.BASE}/ro/oferta/{slug}",
            site=self.SITE,
            zona=zona,
            titlu=title,
            pret=price,
            text=" ".join(x for x in (title, _location_text(item), str(item.get("shortDescription") or "")) if x)[:800],
            structurat={k: v for k, v in struct.items() if v not in (None, "")},
            pret_sursa="structurat",
            publicat=_posted(item),
        )
        try:
            lst.suprafata = float(item["areaInSquareMeters"]) if item.get("areaInSquareMeters") else None
        except (TypeError, ValueError):
            pass
        return lst

    def structured_list(self, soup: BeautifulSoup, page_url: str, zona: str) -> list[Listing]:
        data = next_data(soup)
        if not data:
            return []
        items = dig(data, "props", "pageProps", "data", "searchAds", "items")
        out: list[Listing] = []
        if isinstance(items, list):
            for it in items:
                if isinstance(it, dict):
                    lst = self._listing_from_item(it, zona)
                    if lst:
                        out.append(lst)
            if out:
                return out
        # Structura s-a schimbat: căutăm recursiv obiecte care arată a anunț.
        stack: list[Any] = [data]
        while stack:
            o = stack.pop()
            if isinstance(o, dict):
                if o.get("slug") and "totalPrice" in o:
                    lst = self._listing_from_item(o, zona)
                    if lst:
                        out.append(lst)
                stack.extend(o.values())
            elif isinstance(o, list):
                stack.extend(o)
        return out

    def structured_detail(self, soup: BeautifulSoup, listing: Listing) -> None:
        data = next_data(soup)
        ad = dig(data, "props", "pageProps", "ad") if data else None
        if not isinstance(ad, dict):
            return
        desc_html = ad.get("description") or ""
        desc = clean_text(soup_of(desc_html), 6000) if desc_html else ""

        extras: list[str] = []
        for ch in ad.get("characteristics") or []:
            if not isinstance(ch, dict):
                continue
            key, val = ch.get("key"), ch.get("value")
            if key == "rooms_num":
                listing.structurat["camere"] = val
            elif key == "floor_no":
                listing.structurat["etaj"] = val
            elif key == "m" and val:
                try:
                    listing.suprafata = float(str(val).replace(",", "."))
                except ValueError:
                    pass
            elif key == "price" and val:
                try:
                    listing.pret_pagina = round(float(val))
                except ValueError:
                    pass
            label, loc_val = ch.get("label"), ch.get("localizedValue")
            if key == "rent" and loc_val:
                # Nu e chiria; o etichetăm clar ca să nu fie confundată (nici de AI).
                extras.append(f"Alte costuri lunare (nu chiria): {loc_val}")
            elif label and loc_val:
                extras.append(f"{label}: {loc_val}")

        for f in ad.get("features") or []:
            if isinstance(f, str):
                extras.append(f)
        for group in ad.get("featuresByCategory") or []:
            if isinstance(group, dict):
                extras.extend(str(v) for v in group.get("values") or [])
        target = ad.get("target") or {}
        if isinstance(target, dict):
            extras_types = target.get("Extras_types") or []
            if isinstance(extras_types, list) and "garage" in extras_types:
                extras.append("garaj/loc de parcare")

        if listing.pret_pagina is None:
            listing.pret_pagina = _price(ad, self.curs)
        if listing.publicat is None:
            listing.publicat = _posted(ad)

        seller = _seller(ad)
        if seller:
            listing.structurat["vanzator"] = seller
        agency_name = dig(ad, "agency", "name")
        if agency_name:
            listing.structurat["agentie"] = agency_name

        listing.descriere = (desc + "\n" + " | ".join(extras)).strip()[:6000]
        if ad.get("title"):
            listing.titlu = str(ad["title"])[:200]

