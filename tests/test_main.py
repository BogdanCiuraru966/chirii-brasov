"""Rulare completă, fără rețea: colectare → filtre → dedup → mesaje → Telegram (dry-run)."""
from datetime import date
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from conftest import (
    card_list_html,
    make_cfg,
    storia_ad_html,
    storia_item,
    storia_list_html,
)

from chirii.ai import AiClient
from chirii.http import FetchError
from chirii.main import Runner, main, price_dropped, should_run
from chirii.state import DUPLICAT, RESPINS, TRIMIS, State
from chirii.telegram import Telegram

S_AG = "https://www.storia.ro/ro/rezultate/inchiriere/apartament/brasov/brasov/bartolomeu-nord"
S_TR = "https://www.storia.ro/ro/rezultate/inchiriere/apartament/brasov/brasov/tractorul"
P_TR = "https://www.publi24.ro/anunturi/imobiliare/de-inchiriat/apartamente/brasov/brasov/?q=tractorul"
OF = "https://www.storia.ro/ro/oferta/"
G_URL = "https://www.publi24.ro/anunturi/imobiliare/de-inchiriat/apartamente/anunt/garsoniera-coresi/g1.html"

SURSE = [
    {"nume": "storia", "zona": "avantgarden", "url": S_AG, "filtru_cuvinte": True},
    {"nume": "storia", "zona": "tractorul", "url": S_TR, "filtru_cuvinte": False},
    {"nume": "publi24", "zona": "tractorul", "url": P_TR, "filtru_cuvinte": True},
]


def _strip(url):
    """Scoate parametrii adăugați de parser (sortare, preț maxim, pagină), ca rutele să rămână simple."""
    p = urlsplit(url)
    q = [(k, v) for k, v in parse_qsl(p.query, keep_blank_values=True) if k not in ("priceMax", "by", "direction", "page")]
    return urlunsplit((p.scheme, p.netloc, p.path, urlencode(q), ""))


class FakeFetcher:
    """Pagina 2 întoarce aceeași pagină, ca un site care ignoră parametrul: paginarea trebuie să se oprească."""

    def __init__(self, routes):
        self.routes = {_strip(k): v for k, v in routes.items()}
        self.calls: list[str] = []

    def get(self, url, site, kind="lista"):
        self.calls.append(url)
        key = _strip(url)
        if key not in self.routes:
            raise FetchError("HTTP 404 (URL schimbat?)", url)
        return self.routes[key]

    def stats(self):
        return {"total": len(self.calls)}


def pages(price_a=420, extra_tractorul=()):
    ag = storia_list_html([
        storia_item("a-ID1", "Apartament 2 camere bloc nou", price_a),
        storia_item("b-ID2", "Apartament 2 camere", 470, private=False),
        storia_item("c-ID3", "Apartament 3 camere", 450, rooms="THREE"),
        storia_item("d-ID4", "Apartament 2 camere lux", 620),
        storia_item("e-ID5", "Garsonieră", 380, rooms="ONE", area=30, floor="FIRST"),
    ])
    tr = storia_list_html([
        storia_item("f-ID6", "Garsonieră Coresi", 350, rooms="ONE", area=32, floor="SECOND"),
        *extra_tractorul,
    ])
    return {
        S_AG: ag,
        S_TR: tr,
        P_TR: card_list_html([(G_URL, "Garsonieră Coresi, 32 mp, parcare în curte", "340 EUR")]),
        OF + "a-ID1": storia_ad_html("Apartament 2 camere bloc nou", "Bloc nou în Avantgarden 3, 55 mp, loc de parcare subteran.", price_a, area="55"),
        OF + "b-ID2": storia_ad_html("Apartament 2 camere", "Bartolomeu, lângă Kaufland, parcare. Comision 50% + TVA.", 470, advertiser="agency"),
        OF + "e-ID5": storia_ad_html("Garsonieră", "Garsonieră în Avantgarden, fără loc de parcare.", 380, rooms="1", area="30", floor="floor_1"),
        OF + "f-ID6": storia_ad_html("Garsonieră Coresi", "Garsonieră lângă Coresi, 32 mp, etaj 2, parcare în curte, mobilată.", 350, rooms="1", area="32", floor="floor_2"),
        G_URL: "<html><body><main><div class='description'>Garsonieră lângă Coresi, 32 mp, etaj 2, parcare în curte, mobilată. "
               "Direct de la proprietar.</div></main></body></html>",
    }


def run(state, routes, day, cfg=None):
    cfg = cfg or make_cfg(surse=SURSE, ai_activ=False)
    tg = Telegram(None, None, dry_run=True)
    fetcher = FakeFetcher(routes)
    stats = Runner(cfg, state, fetcher, tg, AiClient(cfg, None), day).run()
    return stats, tg, fetcher


def test_rulare_completa_scadere_pret_si_duplicate():
    state = State()

    # ---- ziua 1
    stats, tg, _ = run(state, pages(), date(2026, 12, 21))
    alerts = tg.log[:-1]
    summary = tg.log[-1]
    assert len(alerts) == 2, alerts
    a_alert = next(m for m in alerts if "a-ID1" in m)
    assert "[OK] 420 EUR" in a_alert and "Avantgarden 3" in a_alert and "Proprietar, fără comision" in a_alert
    g_alert = next(m for m in alerts if "g1.html" in m)
    assert "340 EUR" in g_alert and "Apare și pe: storia (350 EUR)" in g_alert
    assert "Mesaj propus" not in g_alert and "Bună ziua" not in g_alert  # implicit fără mesaj
    assert stats.respinse == {"tip": 1, "pret": 1, "zona": 1, "parcare": 1}
    assert stats.trimise_ok == 2 and stats.duplicate == 1
    assert "Rezumat 21.12.2026" in summary and "Noi trimise: 2" in summary
    assert state.get(OF + "a-ID1")["status"] == TRIMIS
    assert state.get(OF + "f-ID6")["status"] == DUPLICAT
    assert state.get(OF + "b-ID2")["motiv"] == "zona"

    # ---- ziua 2: A se ieftinește; detaliile vin din cache, fără cereri noi pe anunțuri
    stats, tg, fetcher = run(state, pages(price_a=400), date(2026, 12, 22))
    alerts = tg.log[:-1]
    assert len(alerts) == 1 and "[SCĂDERE PREȚ] 420 → 400 EUR" in alerts[0]
    # doar pagina anunțului ieftinit e descărcată din nou (pentru verificarea prețului)
    assert [u for u in fetcher.calls if "/oferta/" in u] == [OF + "a-ID1"]
    assert "Preț verificat pe pagina anunțului" in alerts[0]
    assert state.get(OF + "a-ID1")["pret_notificat"] == 400
    assert state.get(OF + "a-ID1")["istoric_pret"] == [["2026-12-21", 420], ["2026-12-22", 400]]

    # ---- ziua 3: aceeași garsonieră repostată pe Storia cu alt link și 5 EUR mai ieftin => duplicat tăcut
    repost = storia_item("f-repost-ID7", "Garsonieră Coresi", 345, rooms="ONE", area=32, floor="SECOND")
    routes = pages(price_a=400, extra_tractorul=[repost])
    routes[OF + "f-repost-ID7"] = routes[OF + "f-ID6"]
    stats, tg, _ = run(state, routes, date(2026, 12, 23))
    assert tg.log[:-1] == []
    assert state.get(OF + "f-repost-ID7")["status"] == DUPLICAT
    assert stats.duplicate == 1


def test_respins_pentru_pret_e_reevaluat_cand_scade():
    state = State()
    cfg = make_cfg(surse=SURSE[:1], ai_activ=False, mesaj_propus=True)
    routes = pages(price_a=520)
    routes[OF + "a-ID1"] = storia_ad_html("Ap", "Avantgarden 3, loc de parcare.", 520)
    run(state, routes, date(2026, 12, 21), cfg)
    assert state.get(OF + "a-ID1")["status"] == RESPINS

    routes = pages(price_a=490)
    _, tg, _ = run(state, routes, date(2026, 12, 22), cfg)
    assert any("[NEGOCIABIL] 490 EUR" in m for m in tg.log)
    msg = next(m for m in tg.log if "490 EUR" in m)
    assert "430 de euro" in msg  # contraofertă politicoasă


def test_sursa_cu_eroare_apare_in_rezumat():
    state = State()
    routes = pages()
    del routes[P_TR]
    stats, tg, _ = run(state, routes, date(2026, 12, 21))
    assert stats.surse["publi24/tractorul"].eroare.startswith("HTTP 404")
    assert "publi24/tractorul" in tg.log[-1]


def test_buget_detalii_amana_restul_si_explica_in_rezumat():
    state = State()
    raw_cfg = make_cfg(surse=SURSE[:1], ai_activ=False)
    from dataclasses import replace
    cfg = replace(raw_cfg, http=replace(raw_cfg.http, max_detalii_per_site=1))
    stats, tg, _ = run(state, pages(), date(2026, 12, 21), cfg)
    assert stats.in_asteptare == 2  # 3 candidați după prefiltru, 1 detaliu permis
    assert "Amânate pe rularea următoare: 2" in tg.log[-1] and "limita de 1 pagini" in tg.log[-1]


def test_prima_rulare_are_buget_mai_mare():
    state = State()
    raw_cfg = make_cfg(surse=SURSE[:1], ai_activ=False)
    from dataclasses import replace
    cfg = replace(raw_cfg, http=replace(raw_cfg.http, max_detalii_per_site=1, max_detalii_prima_rulare=10))
    tg = Telegram(None, None, dry_run=True)
    stats = Runner(cfg, state, FakeFetcher(pages()), tg, AiClient(cfg, None), date(2026, 12, 21), first_run=True).run()
    assert stats.in_asteptare == 0 and "Prima rulare" in tg.log[-1]


def test_price_dropped():
    cfg = make_cfg()
    assert price_dropped(450, 440, cfg)
    assert not price_dropped(450, 445, cfg)     # sub pragul de 10 EUR
    assert not price_dropped(None, 400, cfg)


def test_main_offline_dry_run(tmp_path, capsys):
    (tmp_path / "storia_lista.html").write_text(pages()[S_AG], encoding="utf-8")
    (tmp_path / "storia_anunt.html").write_text(pages()[OF + "a-ID1"], encoding="utf-8")
    rc = main(["--offline", str(tmp_path), "--dry-run", "--doar", "storia", "--state", str(tmp_path / "state.json")])
    out = capsys.readouterr().out
    assert rc == 0 and "TELEGRAM (dry-run)" in out and "Rezumat" in out
    assert not (tmp_path / "state.json").exists()


def test_main_verifica(tmp_path, capsys):
    (tmp_path / "storia_lista.html").write_text(pages()[S_AG], encoding="utf-8")
    (tmp_path / "storia_anunt.html").write_text(pages()[OF + "a-ID1"], encoding="utf-8")
    assert main(["--verifica", str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert "anunțuri: 5 · strategie: structurat" in out
    assert "parcare: da" in out


def test_programare_ora_romaniei_iarna_si_vara():
    from datetime import datetime
    from zoneinfo import ZoneInfo

    cfg = make_cfg()
    tz = ZoneInfo("Europe/Bucharest")
    utc = ZoneInfo("UTC")

    def local(y, m, d, h, mi):
        return datetime(y, m, d, h, mi, tzinfo=utc).astimezone(tz)

    st = State()
    # iarnă (UTC+2): 04:07 UTC = 06:07 => prea devreme; 05:07 UTC = 07:07 => rulează
    assert not should_run(local(2026, 12, 21, 4, 7), st, cfg, False)[0]
    assert should_run(local(2026, 12, 21, 5, 7), st, cfg, False)[0]
    # vară (UTC+3): 04:07 UTC = 07:07 => rulează; după rulare, 05:07 UTC nu mai rulează
    assert should_run(local(2027, 7, 1, 4, 7), st, cfg, False)[0]
    st.ultima_rulare = "2027-07-01"
    assert not should_run(local(2027, 7, 1, 5, 7), st, cfg, False)[0]
    assert should_run(local(2027, 7, 1, 5, 7), st, cfg, True)[0]  # manual: mereu


def test_imoradar24_carduri_cu_link_oferta():
    lista = "https://www.imoradar24.ro/apartamente-de-inchiriat/judetul-brasov/brasov/tractorul"
    ad = "https://www.imoradar24.ro/oferta/garsoniera-de-inchiriat-brasov-tractorul-mobilata-43-mp-2736687"
    html = card_list_html([(ad, "Garsonieră, mobilată în Tractorul, loc de parcare", "370 EUR")],
                          base="https://www.imoradar24.ro")
    cfg = make_cfg(ai_activ=False, surse=[{"nume": "imoradar24", "zona": "tractorul", "url": lista,
                                           "filtru_cuvinte": False}])
    routes = {lista: html, ad: "<html><main><div class='description'>Garsonieră 43 mp, loc de parcare.</div></main></html>"}
    stats, tg, _ = run(State(), routes, date(2026, 12, 21), cfg)
    assert stats.surse["imoradar24/tractorul"].strategie == "carduri"
    assert stats.trimise_ok == 1


def test_domeniu_exclus_pe_github_nu_primeste_cereri_de_detalii():
    lista = "https://www.olx.ro/imobiliare/apartamente-garsoniere-de-inchiriat/brasov/q-tractorul/"
    ad = "https://www.olx.ro/d/oferta/garsoniera-tractorul-IDabc.html"
    html = ('<html><body><div data-cy="l-card"><a href="' + ad + '"><h4>Garsonieră Tractorul, loc de parcare</h4></a>'
            '<p data-testid="ad-price">380 €</p><p data-testid="location-date">Brasov - 30 noiembrie 2026</p></div></body></html>')
    cfg = make_cfg(ai_activ=False, surse=[{"nume": "olx", "zona": "tractorul", "url": lista, "filtru_cuvinte": False}])
    stats, tg, fetcher = run(State(), {lista: html}, date(2026, 12, 21), cfg)
    assert not any("/d/oferta/" in u for u in fetcher.calls)  # doar paginile de listă
    assert stats.trimise_ok == 1 and "Publicat: 30.11.2026" in tg.log[0]
    assert "NEVERIFICAT" in tg.log[0]


# ---------------------------------------------------------------- preț verificat

def _one_source_run(list_price, page_price, day=date(2026, 12, 21), state=None, publicat=None):
    item = storia_item("a-ID1", "Apartament 2 camere", list_price)
    if publicat:
        item["createdAtFirst"] = publicat
    routes = {
        S_AG: storia_list_html([item]),
        OF + "a-ID1": storia_ad_html("Apartament 2 camere", "Avantgarden 3, loc de parcare.", page_price),
    }
    cfg = make_cfg(surse=SURSE[:1], ai_activ=False)
    state = state or State()
    return (*run(state, routes, day, cfg), state)


def test_pretul_din_pagina_corecteaza_lista():
    stats, tg, _, state = _one_source_run(list_price=380, page_price=420)
    alert = tg.log[0]
    assert "[OK] 420 EUR" in alert and "lista arăta 380 EUR" in alert
    assert stats.preturi_corectate == {"storia": 1}
    assert "Prețuri corectate după pagina anunțului: storia 1" in tg.log[-1]
    assert state.get(OF + "a-ID1")["pret"] == 420


def test_pret_mic_in_lista_dar_mare_pe_pagina_e_respins():
    stats, tg, _, state = _one_source_run(list_price=300, page_price=650)
    assert len(tg.log) == 1  # doar rezumatul
    assert state.get(OF + "a-ID1")["motiv"] == "pret" and state.get(OF + "a-ID1")["pret_respins"] == 650


def test_scadere_neconfirmata_pe_pagina_nu_trimite_alerta():
    _, _, _, state = _one_source_run(list_price=450, page_price=450)
    _, tg, _, _ = _one_source_run(list_price=400, page_price=450, day=date(2026, 12, 22), state=state)
    assert len(tg.log) == 1
    assert state.get(OF + "a-ID1")["pret_notificat"] == 450


def test_storia_rentprice_nu_e_luat_drept_chirie():
    from chirii.parsers.storia import StoriaParser
    item = storia_item("x-ID1", "Ap", 450)
    item.pop("totalPrice")
    item["rentPrice"] = {"value": 80, "currency": "EUR"}
    res = StoriaParser().parse_list(storia_list_html([item]), S_AG, "avantgarden")
    assert res.items == []


def test_data_publicarii_in_alerta_si_rezumat():
    stats, tg, _, _ = _one_source_run(420, 420, publicat="2026-12-01 09:00:00")
    assert "Publicat: 01.12.2026 (acum 20 zile)" in tg.log[0]
    assert stats.noi_dar_vechi == 1 and "publicate de mai mult de 3 zile" in tg.log[-1]


def test_paginare_storia_citeste_pagina_2():
    p1 = storia_list_html([storia_item("a-ID1", "Apartament 2 camere", 420)])
    p2 = storia_list_html([storia_item("z-ID9", "Apartament 2 camere vechi", 410)])

    class PagedFetcher(FakeFetcher):
        def get(self, url, site, kind="lista"):
            if "page=2" in url:
                self.calls.append(url)
                return p2
            if "page=3" in url:
                self.calls.append(url)
                return p2  # identică cu 2 => ne oprim
            return super().get(url, site, kind)

    routes = {S_AG: p1, OF + "a-ID1": storia_ad_html("A", "Avantgarden 3, parcare.", 420),
              OF + "z-ID9": storia_ad_html("Z", "Avantgarden 3, parcare.", 410)}
    surse = [dict(SURSE[0], pagini=3)]
    cfg = make_cfg(surse=surse, ai_activ=False)
    tg = Telegram(None, None, dry_run=True)
    f = PagedFetcher(routes)
    stats = Runner(cfg, State(), f, tg, AiClient(cfg, None), date(2026, 12, 21)).run()
    assert stats.surse["storia/avantgarden"].anunturi == 2
    assert any("by=LATEST" in u and "priceMax=500" in u for u in f.calls)
    assert sum("page=" in u for u in f.calls) == 2
