"""Utilitare comune pentru teste: config, pagini Storia sintetice, sesiuni HTTP false."""
from __future__ import annotations

import copy
import json
import sys
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from chirii.config import Config, from_dict  # noqa: E402

FIXTURES = ROOT / "tests" / "fixtures"


def raw_config() -> dict[str, Any]:
    return json.loads((ROOT / "config.json").read_text(encoding="utf-8"))


def make_cfg(**overrides: Any) -> Config:
    raw = copy.deepcopy(raw_config())
    for k, v in overrides.items():
        raw[k] = v
    return from_dict(raw)


@pytest.fixture
def cfg(monkeypatch: pytest.MonkeyPatch) -> Config:
    monkeypatch.delenv("PRICE_ALERT_MAX", raising=False)
    monkeypatch.delenv("PRICE_NEGOTIABLE_MAX", raising=False)
    return make_cfg()


# ---------------------------------------------------------------- Storia sintetic
# Structură modelată după __NEXT_DATA__ de pe Storia. NU e o pagină reală:
# testele pe HTML real se adaugă automat când pui fișiere în tests/fixtures/.

def storia_item(slug: str, title: str, price: int, rooms: str = "TWO", area: float | None = 52,
                floor: str | None = "THIRD", private: bool | None = True, short: str = "",
                currency: str = "EUR") -> dict[str, Any]:
    return {
        "id": abs(hash(slug)) % 10**8,
        "slug": slug,
        "title": title,
        "totalPrice": {"value": price, "currency": currency},
        "roomsNumber": rooms,
        "areaInSquareMeters": area,
        "floorNumber": floor,
        "isPrivateOwner": private,
        "agency": None if private else {"name": "Agenția Test SRL"},
        "shortDescription": short,
        "location": {
            "address": {"street": {"name": "Str. Lunii"}, "city": {"name": "Brașov"}},
            "reverseGeocoding": {"locations": [{"fullName": "Bartolomeu Nord, Brașov"}]},
        },
    }


def storia_list_html(items: list[dict[str, Any]]) -> str:
    data = {"props": {"pageProps": {"data": {"searchAds": {"items": items}}}}}
    return (
        "<!DOCTYPE html><html><head><title>Storia</title></head><body><div id='__next'></div>"
        f'<script id="__NEXT_DATA__" type="application/json">{json.dumps(data, ensure_ascii=False)}</script>'
        "</body></html>"
    )


def storia_ad_html(title: str, description: str, price: int, rooms: str = "2", area: str = "52",
                   floor: str = "floor_3", advertiser: str = "private", features: list[str] | None = None) -> str:
    ad = {
        "title": title,
        "description": f"<p>{description}</p>",
        "advertiserType": advertiser,
        "characteristics": [
            {"key": "price", "value": str(price), "label": "Preț", "localizedValue": f"{price} €"},
            {"key": "m", "value": area, "label": "Suprafață utilă", "localizedValue": f"{area} m²"},
            {"key": "rooms_num", "value": rooms, "label": "Număr camere", "localizedValue": rooms},
            {"key": "floor_no", "value": floor, "label": "Etaj", "localizedValue": floor},
        ],
        "features": features or [],
    }
    data = {"props": {"pageProps": {"ad": ad}}}
    return (
        f"<html><head><meta property='og:title' content='{title}'></head><body>"
        f'<script id="__NEXT_DATA__" type="application/json">{json.dumps(data, ensure_ascii=False)}</script>'
        "</body></html>"
    )


def card_list_html(cards: list[tuple[str, str, str]], base: str = "https://www.publi24.ro") -> str:
    """Pagină de listă cu carduri HTML obișnuite: (href, titlu, preț)."""
    body = "".join(
        f'<div class="card"><a href="{href}"><img src="x.jpg"></a>'
        f'<h2><a href="{href}">{title}</a></h2><span class="price">{price}</span>'
        f"<p>Brașov, Tractorul</p></div>"
        for href, title, price in cards
    )
    return (
        f"<html><body><nav><a href='{base}/contact'>Contact</a><a href='{base}/anunturi/imobiliare/'>Imobiliare</a></nav>"
        f"<main><div class='lista'>{body}</div>"
        f"<a href='{base}/anunturi/imobiliare/de-inchiriat/apartamente/brasov/?pag=2'>Pagina 2</a></main>"
        "</body></html>"
    )


class FakeResponse:
    def __init__(self, status: int = 200, text: str = "", headers: dict[str, str] | None = None,
                 payload: Any = None):
        self.status_code = status
        self.text = text
        self.headers = headers or {}
        self._payload = payload
        self.ok = 200 <= status < 300

    def json(self) -> Any:
        if self._payload is not None:
            return self._payload
        return json.loads(self.text)


class FakeSession:
    """Sesiune `requests` falsă: URL -> răspuns sau listă de răspunsuri succesive."""

    def __init__(self, routes: dict[str, Any] | None = None, default: FakeResponse | None = None):
        self.routes = routes or {}
        self.default = default or FakeResponse(404, "not found")
        self.headers: dict[str, str] = {}
        self.calls: list[tuple[str, str]] = []
        self.posts: list[dict[str, Any]] = []

    def _resolve(self, url: str) -> FakeResponse:
        r = self.routes.get(url, self.default)
        if isinstance(r, list):
            return r.pop(0) if len(r) > 1 else r[0]
        if isinstance(r, Exception):
            raise r
        return r

    def get(self, url: str, **kw: Any) -> FakeResponse:
        self.calls.append(("GET", url))
        return self._resolve(url)

    def post(self, url: str, **kw: Any) -> FakeResponse:
        self.calls.append(("POST", url))
        self.posts.append(kw)
        return self._resolve(url)
