"""Teste pentru parsere.

1. Teste pe HTML sintetic (mereu rulate): verifică strategiile și logica.
2. Teste pe HTML REAL (rulate automat când există fișierele): pune în tests/fixtures/
   <site>_lista.html și <site>_anunt.html, salvate cu view-source + Ctrl+S.
"""
import json
from pathlib import Path

import pytest
from conftest import (
    FIXTURES,
    card_list_html,
    storia_ad_html,
    storia_item,
    storia_list_html,
)

from chirii.models import Listing
from chirii.parsers import PARSERS, get_parser, site_for_url
from chirii.parsers.base import HtmlParser
from chirii.parsers.publi24 import Publi24Parser
from chirii.parsers.storia import StoriaParser

LIST_URL = "https://www.storia.ro/ro/rezultate/inchiriere/apartament/brasov/brasov/bartolomeu-nord"


def test_storia_lista_structurata():
    html = storia_list_html([
        storia_item("ap-2-camere-ag3-ID1", "Apartament 2 camere Avantgarden 3", 420),
        storia_item("garsoniera-ID2", "Garsonieră", 1500, rooms="ONE", currency="RON", private=False),
    ])
    res = StoriaParser(5.0).parse_list(html, LIST_URL, "avantgarden")
    assert res.strategie == "structurat"
    assert [i.url for i in res.items] == [
        "https://www.storia.ro/ro/oferta/ap-2-camere-ag3-ID1",
        "https://www.storia.ro/ro/oferta/garsoniera-ID2",
    ]
    a, b = res.items
    assert (a.pret, a.suprafata, a.structurat["camere"], a.structurat["vanzator"]) == (420, 52, "TWO", "proprietar")
    assert b.pret == 300 and b.structurat["vanzator"] == "agentie"
    assert "Bartolomeu Nord" in a.text


def test_storia_lista_cade_pe_cautare_recursiva_daca_structura_se_schimba():
    data = {"props": {"pageProps": {"altceva": {"lista": [{"slug": "x-ID9", "title": "2 camere", "totalPrice": {"value": 400}}]}}}}
    html = f'<script id="__NEXT_DATA__" type="application/json">{json.dumps(data)}</script>'
    res = StoriaParser().parse_list(html, LIST_URL, "avantgarden")
    assert [i.pret for i in res.items] == [400]


def test_storia_detaliu():
    lst = Listing(url="https://www.storia.ro/ro/oferta/x", site="storia", zona="avantgarden")
    html = storia_ad_html("Ap. 2 camere AG3", "Bloc nou în Avantgarden 3, loc de parcare subteran.", 430,
                          features=["balcon", "garaj/loc de parcare"])
    StoriaParser().parse_detail(html, lst)
    assert lst.detalii_ok
    assert lst.pret_pagina == 430 and lst.pret is None and lst.suprafata == 52.0
    assert lst.structurat["camere"] == "2" and lst.structurat["etaj"] == "floor_3"
    assert lst.structurat["vanzator"] == "proprietar"
    assert "Avantgarden 3" in lst.descriere and "garaj/loc de parcare" in lst.descriere
    assert lst.titlu == "Ap. 2 camere AG3"


def test_carduri_html_cu_regex_dedicat():
    base = "https://www.publi24.ro"
    html = card_list_html([
        (f"{base}/anunturi/imobiliare/de-inchiriat/apartamente/anunt/ap-2-camere/abc123.html", "Apartament 2 camere Tractorul", "420 EUR"),
        (f"{base}/anunturi/imobiliare/de-inchiriat/apartamente/anunt/garsoniera/def456.html", "Garsonieră Coresi", "300 €"),
    ])
    res = Publi24Parser().parse_list(html, f"{base}/anunturi/imobiliare/de-inchiriat/apartamente/brasov/brasov/?q=tractorul", "tractorul")
    assert res.strategie == "carduri"
    assert sorted(i.pret for i in res.items) == [300, 420]
    titles = {i.titlu for i in res.items}
    assert "Apartament 2 camere Tractorul" in titles
    assert all("/contact" not in i.url and "pag=2" not in i.url for i in res.items)


def test_regex_nepotrivit_cade_pe_detectie_automata_cu_avertisment():
    base = "https://www.publi24.ro"
    html = card_list_html([(f"{base}/oferte/ap-nou-777", "Apartament 2 camere", "410 EUR")])
    res = Publi24Parser().parse_list(html, f"{base}/lista", "tractorul")
    assert res.strategie == "carduri-fara-regex"
    assert res.items and res.items[0].pret == 410
    assert any("AD_HREF" in w for w in res.avertismente)


def test_json_ld():
    ld = {"@context": "https://schema.org", "@type": "ItemList", "itemListElement": [
        {"@type": "ListItem", "item": {"@type": "Offer", "name": "Garsonieră Tractorul",
                                        "url": "https://www.romimo.ro/anunt/garsoniera-123.html",
                                        "price": "1750", "priceCurrency": "RON"}},
    ]}
    html = f'<html><script type="application/ld+json">{json.dumps(ld)}</script></html>'
    res = get_parser("romimo", 5.0).parse_list(html, "https://www.romimo.ro/apartamente/", "tractorul")
    assert res.strategie == "json-ld"
    assert res.items[0].pret == 350


def test_detaliu_generic_scoate_meniurile():
    html = """<html><body><nav>Meniu Contact Login</nav><main><h1>Garsonieră</h1>
    <div class="description">Garsonieră 30 mp, etaj 2, loc de parcare.</div></main><footer>Copyright</footer></body></html>"""
    lst = Listing(url="https://www.blitz.ro/x-1234", site="blitz", zona="tractorul")
    get_parser("blitz").parse_detail(html, lst)
    assert "loc de parcare" in lst.descriere
    assert "Copyright" not in lst.descriere


def test_registru_si_rutare_dupa_domeniu():
    assert isinstance(get_parser("storia"), StoriaParser)
    nou = get_parser("site-nou")
    assert type(nou) is HtmlParser and nou.SITE == "site-nou"
    assert site_for_url("https://www.storia.ro/ro/oferta/x", "imoradar24") == "storia"
    assert site_for_url("https://exemplu.ro/x", "imoradar24") == "imoradar24"


# ---------------------------------------------------------------- HTML real

def _real(kind: str) -> list[Path]:
    return sorted(p for p in FIXTURES.glob(f"*_{kind}.html") if p.stem.rsplit("_", 1)[0] in PARSERS)


@pytest.mark.parametrize("path", _real("lista"), ids=lambda p: p.name)
def test_lista_reala(path: Path):
    site = path.stem.rsplit("_", 1)[0]
    res = get_parser(site).parse_list(path.read_text(encoding="utf-8", errors="replace"),
                                      f"https://{site}.invalid/lista", "avantgarden")
    assert res.items, f"{site}: 0 anunțuri; avertismente: {res.avertismente}"
    assert res.strategie != "carduri-fara-regex", f"{site}: AD_HREF trebuie actualizat"
    for it in res.items:
        assert it.url.startswith("http") and it.pret and 50 <= it.pret <= 5000


@pytest.mark.parametrize("path", _real("anunt"), ids=lambda p: p.name)
def test_anunt_real(path: Path):
    site = path.stem.rsplit("_", 1)[0]
    lst = Listing(url=f"https://{site}.invalid/anunt", site=site, zona="avantgarden")
    get_parser(site).parse_detail(path.read_text(encoding="utf-8", errors="replace"), lst)
    assert lst.detalii_ok and len(lst.descriere) > 80
