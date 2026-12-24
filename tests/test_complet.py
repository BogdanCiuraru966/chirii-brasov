"""Rulare completă: paginare, zone „auto”, starea comună GitHub/Mac, browser local, OLX."""
import json
from datetime import date

import pytest
from conftest import make_cfg, storia_ad_html, storia_item, storia_list_html
from test_main import FakeFetcher, run

from chirii.ai import AiClient
from chirii.browser import BrowserFetcher
from chirii.config import LocalCfg
from chirii.http import Blocked
from chirii.main import Runner
from chirii.models import Listing
from chirii.parsers import get_parser
from chirii.parsers.base import find_next_url, soup_of
from chirii.scoring import assign_zone, prefilter
from chirii.state import TRIMIS, State
from chirii.telegram import Telegram

D = date(2026, 12, 24)


# ---------------------------------------------------------------- pagina următoare

@pytest.mark.parametrize("html,expected", [
    ('<link rel="next" href="/lista?page=2">', "https://x.ro/lista?page=2"),
    ('<a href="/lista/pagina-2">Pagina urmatoare »</a>', "https://x.ro/lista/pagina-2"),
    ('<a aria-label="Pagina următoare" href="/lista?pag=2">›</a>', "https://x.ro/lista?pag=2"),
    ('<a href="/lista?page=3">3</a><a href="/lista?page=2">2</a>', "https://x.ro/lista?page=2"),
    ('<a href="https://alt-site.ro/lista?page=2">2</a>', None),
    ('<a href="/lista">1</a>', None),
])
def test_find_next_url(html, expected):
    assert find_next_url(soup_of(f"<html><body>{html}</body></html>"), "https://x.ro/lista", 1) == expected


def _card_page(prefix: str, n: int, next_href: str | None) -> str:
    cards = "".join(
        f'<div class="c"><a href="https://www.romimo.ro/anunturi/x/anunt/{prefix}-{i}.html"><h2>Garsonieră Tractorul {prefix}{i}</h2></a>'
        f'<span>{300 + i} EUR</span><p>Tractorul, Brasov, Brasov</p></div>'
        for i in range(n)
    )
    nxt = f'<a href="{next_href}">Următoarea</a>' if next_href else ""
    return f"<html><body><div class='lista'>{cards}</div>{nxt}</body></html>"


def test_crawl_urmeaza_link_urmatoarea_pana_la_capat():
    base = "https://www.romimo.ro/apartamente/inchiriere/brasov/"
    routes = {
        base: _card_page("a", 3, base + "?pag=2"),
        base + "?pag=2": _card_page("b", 3, base + "?pag=3"),
        base + "?pag=3": _card_page("c", 2, None),
    }

    class Exact(FakeFetcher):
        def __init__(self, r):
            self.routes, self.calls = r, []

        def get(self, url, site, kind="lista"):
            self.calls.append(url)
            if url in self.routes:
                return self.routes[url]
            n = len(self.calls)
            return (f"<html><main><div class='description'>Garsonieră Tractorul etajul {n}, loc de parcare, "
                    f"varianta {n}{n}{n}.</div></main></html>")

    cfg = make_cfg(ai_activ=False, surse=[{"nume": "romimo", "zona": "auto", "url": base}])
    tg = Telegram(None, None, dry_run=True)
    stats = Runner(cfg, State(), Exact(routes), tg, AiClient(cfg, None), D).run()
    assert stats.surse["romimo/auto"].anunturi == 8 and stats.surse["romimo/auto"].pagini == 3
    assert stats.trimise_ok == 8 and stats.in_asteptare == 0
    assert "romimo 8/3" in tg.log[-1]


def test_fara_amanari_cand_sunt_multe_anunturi():
    items = [storia_item(f"x-ID{i}", "Garsonieră Avantgarden 3", 350 + i, rooms="ONE") for i in range(30)]
    routes = {"https://www.storia.ro/ro/rezultate/inchiriere/apartament/brasov/brasov/bartolomeu-nord": storia_list_html(items)}
    for i in range(30):
        routes[f"https://www.storia.ro/ro/oferta/x-ID{i}"] = storia_ad_html(
            "G", f"Avantgarden 3, nr {i}, loc de parcare.", 350 + i, rooms="1", area=str(30 + i), floor=f"floor_{i}")
    cfg = make_cfg(ai_activ=False, surse=[{"nume": "storia", "zona": "avantgarden",
                                           "url": "https://www.storia.ro/ro/rezultate/inchiriere/apartament/brasov/brasov/bartolomeu-nord"}])
    stats, tg, _ = run(State(), routes, D, cfg)
    assert stats.in_asteptare == 0 and stats.trimise_ok == 30


def test_limita_de_timp_amana_si_explica():
    t = [0.0]

    def clock():
        t[0] += 1000  # fiecare apel „consumă” 1000 s
        return t[0]

    items = [storia_item(f"x-ID{i}", "Garsonieră Avantgarden 3", 350, rooms="ONE") for i in range(5)]
    url = "https://www.storia.ro/ro/rezultate/inchiriere/apartament/brasov/brasov/bartolomeu-nord"
    cfg = make_cfg(ai_activ=False, surse=[{"nume": "storia", "zona": "avantgarden", "url": url}])
    tg = Telegram(None, None, dry_run=True)
    stats = Runner(cfg, State(), FakeFetcher({url: storia_list_html(items)}), tg, AiClient(cfg, None), D,
                   clock=clock).run()
    assert stats.amanate.get("timp", 0) >= 1
    assert "limita de timp" in tg.log[-1]


# ---------------------------------------------------------------- zone

def test_zona_auto(cfg):
    a = Listing(url="https://x.ro/1", site="x", zona="", titlu="Garsonieră", descriere="Bloc nou în Avantgarden 3")
    b = Listing(url="https://x.ro/2", site="x", zona="", titlu="2 camere", text="Tractorul, Brasov, Brasov")
    c = Listing(url="https://x.ro/3", site="x", zona="", titlu="2 camere", text="Astra, Brasov")
    assert (assign_zone(a, cfg), assign_zone(b, cfg), assign_zone(c, cfg)) == ("avantgarden", "tractorul", None)


def test_alta_zona_in_titlu_sau_card(cfg):
    titlu = Listing(url="https://x.ro/1", site="x", zona="tractorul", titlu="Apartament 2 camere in Astra", pret=400)
    assert prefilter(titlu, cfg) == "alta_zona"
    card = Listing(url="https://x.ro/2", site="x", zona="", titlu="Apartament 2 camere", text="Racadau, Brasov", pret=400)
    assert prefilter(card, cfg, filtru_cuvinte=True) == "alta_zona"
    bart = Listing(url="https://x.ro/3", site="x", zona="", titlu="Apartament 2 camere", text="Bartolomeu Nord, Brasov", pret=400)
    assert prefilter(bart, cfg, filtru_cuvinte=True) is None  # Avantgarden e în Bartolomeu Nord: se verifică pagina
    ok = Listing(url="https://x.ro/4", site="x", zona="", titlu="2 camere Tractorul, lângă Astra", pret=400)
    assert prefilter(ok, cfg, filtru_cuvinte=True) is None


# ---------------------------------------------------------------- starea GitHub + Mac

def test_anunt_trimis_de_github_nu_e_retrimis_de_mac(tmp_path):
    key = "https://www.storia.ro/ro/oferta/a-ID1"
    (tmp_path / "state.json").write_text(json.dumps({"anunturi": {key: {"status": TRIMIS, "pret_notificat": 420}}}))
    st = State.load(tmp_path / "state_local.json", extern=tmp_path / "state.json")
    assert st.known(key)["status"] == TRIMIS
    assert st.get(key) is None  # starea celuilalt runner nu e scrisă în fișierul nostru


def test_pret_notificat_minim_din_ambele_stari(tmp_path):
    key = "https://x.ro/a"
    (tmp_path / "state.json").write_text(json.dumps({"anunturi": {key: {"status": TRIMIS, "pret_notificat": 400}}}))
    st = State.load(tmp_path / "state_local.json", extern=tmp_path / "state.json")
    st.mark(key, TRIMIS, pret_notificat=450)
    assert st.known(key)["pret_notificat"] == 400


# ---------------------------------------------------------------- browser local

class FakeMouse:
    def wheel(self, x, y):
        pass


class FakeResp:
    def __init__(self, status):
        self.status = status


class FakePage:
    def __init__(self, pages, status=200):
        self.pages = list(pages)   # conținuturi succesive întoarse de content()
        self.status = status
        self.url = ""
        self.mouse = FakeMouse()
        self.visited = []

    def goto(self, url, **kw):
        self.url = url
        self.visited.append(url)
        return FakeResp(self.status)

    def wait_for_timeout(self, ms):
        pass

    def content(self):
        return self.pages.pop(0) if len(self.pages) > 1 else self.pages[0]


BIG = "<html>" + "x" * 40000 + "</html>"
CHALLENGE = "<html><title>Just a moment...</title>captcha</html>"


def _bf(page, minutes=1):
    t = [0.0]

    def clock():
        return t[0]

    def sleep(s):
        t[0] += s

    notes = []
    bf = BrowserFetcher(LocalCfg(pauza_min=6, pauza_max=6, asteptare_verificare_minute=minutes), page=page,
                        sleep=sleep, clock=clock, notify=lambda a, b: notes.append(b))
    return bf, notes, t


def test_browser_pagina_normala_si_pauza():
    bf, notes, t = _bf(FakePage([BIG]))
    bf.get("https://www.olx.ro/a", "olx")
    bf.get("https://www.olx.ro/b", "olx")
    assert t[0] == 6 and not notes and bf.stats() == {"www.olx.ro": 2}


def test_browser_asteapta_omul_sa_rezolve_verificarea():
    page = FakePage([CHALLENGE, CHALLENGE, CHALLENGE, BIG])
    bf, notes, _ = _bf(page)
    assert bf.get("https://www.olx.ro/a", "olx") == BIG
    assert notes and "verificare" in notes[0]


def test_browser_verificare_nerezolvata_opreste_site_ul():
    bf, notes, _ = _bf(FakePage([CHALLENGE]), minutes=0.5)
    with pytest.raises(Blocked):
        bf.get("https://www.olx.ro/a", "olx")
    with pytest.raises(Blocked):
        bf.get("https://www.olx.ro/b", "olx")


# ---------------------------------------------------------------- parsere

def test_olx_carduri():
    html = """<html><body>
      <div data-cy="l-card"><a href="/d/oferta/apartament-2-camere-tractorul-IDaaa.html"><h4>Apartament 2 camere Tractorul</h4></a>
        <p data-testid="ad-price">410 €</p><p data-testid="location-date">Brasov - 30 noiembrie 2026</p></div>
      <div data-cy="l-card"><a href="https://www.storia.ro/ro/oferta/garsoniera-IDbbb"><h4>Garsonieră Coresi</h4></a>
        <p data-testid="ad-price">340 €Prețul e negociabil</p><p data-testid="location-date">Brasov - Reactualizat la 17 decembrie 2026</p></div>
    </body></html>"""
    res = get_parser("olx").parse_list(html, "https://www.olx.ro/imobiliare/x/brasov/q-tractorul/", "tractorul")
    assert res.strategie == "carduri"
    got = {(i.url, i.pret, i.publicat) for i in res.items}
    assert ("https://www.olx.ro/d/oferta/apartament-2-camere-tractorul-IDaaa.html", 410, "2026-11-30") in got
    assert ("https://www.storia.ro/ro/oferta/garsoniera-IDbbb", 340, "2026-12-17") in got
    assert "page=2" in res.next_url


def test_olx_stare_prerandata():
    state = {"listing": {"listing": {"ads": [{
        "url": "https://www.olx.ro/d/oferta/x-IDccc.html", "title": "Garsonieră Avantgarden",
        "price": {"regularPrice": {"value": 1750, "currencyCode": "RON"}}, "isBusiness": False,
        "createdTime": "2026-12-01T10:00:00+02:00", "location": {"cityName": "Brasov"},
        "params": [{"name": "Suprafata utila", "value": "32 m²"}]}]}}}
    blob = json.dumps(json.dumps(state))
    html = f"<html><script>window.__PRERENDERED_STATE__= {blob};</script></html>"
    res = get_parser("olx", 5.0).parse_list(html, "https://www.olx.ro/x/", "avantgarden")
    assert res.strategie == "structurat"
    it = res.items[0]
    assert (it.pret, it.publicat, it.structurat["vanzator"]) == (350, "2026-12-01", "proprietar")


@pytest.mark.parametrize("site,url,ok", [
    ("blitz", "https://www.blitz.ro/brasov/garsoniera-inchiriat-tractorul-blitz213398ai", True),
    ("blitz", "https://www.blitz.ro/brasov/inchirieri-apartamente/tractorul", False),
    ("titania", "https://www.titania.group/apartament-2-camere-de-inchiriat-tractorul-brasov-cp3591615/", True),
    ("estimob", "https://www.estimob.ro/studio-de-inchiriat-mobilat-in-avantgarden3-brasov-3052", True),
    ("estimob", "https://www.estimob.ro/apartamente-de-inchiriat-brasov-avantgarden/pagina-2", False),
    ("imoradar24", "https://www.imoradar24.ro/oferta/garsoniera-de-inchiriat-brasov-tractorul-2-mp-2746743", True),
    ("lajumate", "https://lajumate.ro/ad/de-inchiriat-apartament-3-camere-70-mp-zona-tractorul-17113504", True),
])
def test_regex_linkuri_verificate(site, url, ok):
    assert bool(get_parser(site).AD_HREF.search(url)) == ok


def test_stare_salvata_pe_parcurs():
    saves = []
    items = [storia_item(f"x-ID{i}", "Garsonieră Avantgarden 3", 350, rooms="ONE") for i in range(3)]
    url = "https://www.storia.ro/ro/rezultate/inchiriere/apartament/brasov/brasov/bartolomeu-nord"
    routes = {url: storia_list_html(items)}
    for i in range(3):
        routes[f"https://www.storia.ro/ro/oferta/x-ID{i}"] = storia_ad_html(
            "G", f"Avantgarden 3 nr {i}, loc de parcare.", 350, rooms="1", floor=f"floor_{i}")
    cfg = make_cfg(ai_activ=False, surse=[{"nume": "storia", "zona": "avantgarden", "url": url}])
    tg = Telegram(None, None, dry_run=True)
    Runner(cfg, State(), FakeFetcher(routes), tg, AiClient(cfg, None), D, checkpoint=lambda: saves.append(1)).run()
    assert len(saves) >= 5  # după colectare, după detalii și după fiecare alertă


def test_intrerupere_salveaza_starea(tmp_path, monkeypatch):
    from chirii import main as M

    (tmp_path / "storia_lista.html").write_text(storia_list_html([storia_item("a-ID1", "Ap 2 camere", 420)]))

    def boom(self):
        self.state.mark("https://x.ro/k", "trimis", pret_notificat=1)
        raise KeyboardInterrupt

    monkeypatch.setattr(M.Runner, "run", boom)
    st = tmp_path / "state.json"
    rc = M.main(["--offline", str(tmp_path), "--state", str(st), "--doar", "storia"])
    assert rc == 130 and "https://x.ro/k" in st.read_text()
