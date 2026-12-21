import json
from datetime import date

import pytest
import requests
from conftest import FakeResponse, FakeSession, make_cfg

from chirii.ai import AiClient
from chirii.config import ConfigError, HttpCfg
from chirii.http import (
    Blocked,
    BudgetExceeded,
    DomainExcluded,
    FetchError,
    PoliteFetcher,
    RobotsDisallowed,
)
from chirii.models import Listing, canonical_url
from chirii.state import RESPINS, TRIMIS, VECHI, State
from chirii.telegram import Telegram, chunks, esc

D1, D2 = date(2026, 12, 21), date(2026, 12, 22)


# ---------------------------------------------------------------- stare

def test_migrare_din_seen_json(tmp_path):
    seen = tmp_path / "seen.json"
    seen.write_text(json.dumps(["https://www.storia.ro/ro/oferta/a/", "https://x.ro/b?utm=1"]))
    st = State.load(tmp_path / "state.json", legacy_seen=seen)
    assert set(st.anunturi) == {"https://www.storia.ro/ro/oferta/a", "https://x.ro/b"}
    assert all(e["status"] == VECHI for e in st.anunturi.values())


def test_seen_json_gol_nu_strica_nimic(tmp_path):
    (tmp_path / "seen.json").write_text("")
    assert State.load(tmp_path / "state.json", legacy_seen=tmp_path / "seen.json").anunturi == {}


def test_istoric_pret_si_salvare(tmp_path):
    st = State()
    lst = Listing(url="https://x.ro/a", site="x", zona="tractorul", pret=480, titlu="T")
    assert st.observe(lst, D1).vechi is None
    lst.pret = 450
    ch = st.observe(lst, D2)
    assert ch.scazut and (ch.vechi, ch.nou) == (480, 450)
    st.mark(lst.key, TRIMIS, pret_notificat=450)
    path = tmp_path / "state.json"
    st.save(path)
    again = State.load(path)
    e = again.get(lst.key)
    assert e["istoric_pret"] == [["2026-12-21", 480], ["2026-12-22", 450]]
    assert e["status"] == TRIMIS and e["pret_notificat"] == 450


def test_state_corupt_e_pastrat_ca_backup(tmp_path):
    path = tmp_path / "state.json"
    path.write_text("{nu e json")
    st = State.load(path)
    assert st.anunturi == {}
    assert (tmp_path / "state.corupt.json").exists()


def test_curatare(tmp_path):
    st = State()
    st.anunturi = {"a": {"ultima_data": "2026-01-01"}, "b": {"ultima_data": "2026-12-20"}}
    assert st.prune(D1, 90) == 1 and list(st.anunturi) == ["b"]


def test_mark_scoate_motivul_vechi():
    st = State()
    st.mark("k", RESPINS, "pret", pret_respins=520)
    st.mark("k", TRIMIS, pret_notificat=490, pret_respins=None)
    assert "motiv" not in st.anunturi["k"] and "pret_respins" not in st.anunturi["k"]


def test_canonical_url():
    assert canonical_url("HTTPS://WWW.Storia.ro/ro/oferta/x/?a=1#poze") == "https://www.storia.ro/ro/oferta/x"


# ---------------------------------------------------------------- config

def test_config_preturi_incoerente():
    with pytest.raises(ConfigError, match="prețuri incoerente"):
        make_cfg(price_alert_max=600)


def test_config_suprascriere_din_env(monkeypatch):
    monkeypatch.setenv("PRICE_ALERT_MAX", "400")
    assert make_cfg().price_alert_max == 400


def test_config_tip_necunoscut():
    with pytest.raises(ConfigError, match="tip necunoscut"):
        make_cfg(tipuri=["2 camere"])


# ---------------------------------------------------------------- HTTP

class Clock:
    def __init__(self):
        self.t = 0.0
        self.sleeps: list[float] = []

    def __call__(self) -> float:
        return self.t

    def sleep(self, s: float) -> None:
        self.sleeps.append(s)
        self.t += s


def fetcher(routes, **cfg_kw):
    clock = Clock()
    cfg = HttpCfg(**{"pauza_min": 5, "pauza_max": 5, "max_cereri_per_site": 4, **cfg_kw})
    return PoliteFetcher(cfg, session=FakeSession(routes), sleep=clock.sleep, clock=clock), clock


ROBOTS_OK = FakeResponse(200, "User-agent: *\nDisallow: /admin\n")


def test_pauza_intre_cereri_si_robots():
    f, clock = fetcher({"https://a.ro/robots.txt": ROBOTS_OK, "https://a.ro/x": FakeResponse(200, "<html>" + "x" * 40000)})
    f.get("https://a.ro/x", "a")
    f.get("https://a.ro/x", "a")
    assert f.stats() == {"a.ro": 3}  # robots + 2
    assert clock.sleeps == [5, 5]


def test_robots_interzice():
    f, _ = fetcher({"https://a.ro/robots.txt": ROBOTS_OK})
    with pytest.raises(RobotsDisallowed):
        f.get("https://a.ro/admin/lista", "a")


def test_verificare_antibot_opreste_site_ul():
    f, _ = fetcher({
        "https://a.ro/robots.txt": ROBOTS_OK,
        "https://a.ro/x": FakeResponse(403, "<title>Just a moment...</title>"),
    })
    with pytest.raises(Blocked):
        f.get("https://a.ro/x", "a")
    with pytest.raises(Blocked, match="oprit"):
        f.get("https://a.ro/y", "a")  # nicio cerere nouă după blocare
    assert f.stats()["a.ro"] == 2


def test_captcha_pe_pagina_200():
    f, _ = fetcher({"https://a.ro/robots.txt": ROBOTS_OK,
                    "https://a.ro/x": FakeResponse(200, "<html>Please complete the captcha</html>")})
    with pytest.raises(Blocked):
        f.get("https://a.ro/x", "a")


def test_buget_de_cereri():
    big = FakeResponse(200, "<html>" + "x" * 40000)
    f, _ = fetcher({"https://a.ro/robots.txt": ROBOTS_OK}, max_cereri_per_site=2)
    f.session.default = big
    f.get("https://a.ro/1", "a")
    with pytest.raises(BudgetExceeded):
        f.get("https://a.ro/2", "a")


def test_domeniu_exclus_nu_primeste_nicio_cerere():
    f, _ = fetcher({}, domenii_fara_cereri=("imobiliare.ro",))
    with pytest.raises(DomainExcluded):
        f.get("https://www.imobiliare.ro/oferta/x", "imoradar24", "anunt")
    assert f.session.calls == []


def test_reincearca_o_data_la_eroare_de_server():
    ok = FakeResponse(200, "<html>" + "x" * 40000)
    f, _ = fetcher({"https://a.ro/robots.txt": ROBOTS_OK, "https://a.ro/x": [FakeResponse(502, ""), ok]})
    assert f.get("https://a.ro/x", "a").startswith("<html>")


def test_404():
    f, _ = fetcher({"https://a.ro/robots.txt": ROBOTS_OK})
    with pytest.raises(FetchError, match="404"):
        f.get("https://a.ro/disparut", "a")


# ---------------------------------------------------------------- AI

API = "https://api.anthropic.com/v1/messages"


def ai_reply(**kw):
    data = {"scor": 8, "motive": "Bun.", "camere": "2-camere", "parcare": "da", "vanzator": "proprietar",
            "comision": "0", "probleme": "", "mesaj": ""}
    data.update(kw)
    return FakeResponse(200, payload={"content": [{"type": "text", "text": json.dumps(data, ensure_ascii=False)}]})


GOOD = ("Bună ziua, am văzut apartamentul de pe strada Lunii și aș vrea să-l văd. Lucrez de acasă ca programator "
        "și caut pe termen lung, cu contract de minim 12 luni și 2 chirii garanție. Locul de parcare e inclus? "
        "Când ar fi posibilă o vizionare? Mulțumesc, Bogdan")


def ai_client(responses, mesaj_propus=True):
    cfg = make_cfg(ai_activ=True, mesaj_propus=mesaj_propus)
    return AiClient(cfg, "cheie", session=FakeSession({API: responses}), sleep=lambda s: None)


def test_ai_fara_mesaj_propus_doar_evalueaza():
    lst = Listing(url="https://x.ro/a", site="x", zona="avantgarden", pret=480)
    client = ai_client([ai_reply(mesaj="orice")], mesaj_propus=False)
    res = client.evaluate(lst)
    assert res.scor == 8 and res.mesaj == "" and client.apeluri == 1
    body = client.session.posts[0]["json"]
    assert '"mesaj"' not in body["system"] and "Reguli pentru mesaj" not in body["messages"][0]["content"]


def test_ai_mesaj_bun():
    lst = Listing(url="https://x.ro/a", site="x", zona="avantgarden", pret=420)
    res = ai_client([ai_reply(mesaj=GOOD)]).evaluate(lst)
    assert res.scor == 8 and res.mesaj == GOOD and res.vanzator == "proprietar"


def test_ai_mesaj_cu_clisee_e_corectat_apoi_inlocuit_cu_sablon():
    lst = Listing(url="https://x.ro/a", site="x", zona="avantgarden", pret=420)
    bad = "Bună ziua! Sper că acest mesaj vă găsește bine 😊. Mulțumesc anticipat, Bogdan"
    client = ai_client([ai_reply(mesaj=bad), ai_reply(mesaj=bad)])
    res = client.evaluate(lst)
    assert res.mesaj == "" and res.avertismente
    assert client.apeluri == 2


def test_ai_eroare_api_nu_opreste_rularea():
    lst = Listing(url="https://x.ro/a", site="x", zona="avantgarden", pret=420)
    client = ai_client([FakeResponse(401, "unauthorized")])
    assert client.evaluate(lst) is None and client.erori == 1


def test_ai_reincearca_la_supraincarcare():
    lst = Listing(url="https://x.ro/a", site="x", zona="avantgarden", pret=420)
    client = ai_client([FakeResponse(529, "overloaded"), ai_reply(mesaj=GOOD)])
    assert client.evaluate(lst).scor == 8


# ---------------------------------------------------------------- Telegram

def test_chunks_respecta_limita_si_randurile():
    text = "\n".join(f"rândul {i} " + "x" * 100 for i in range(100))
    parts = chunks(text, 1000)
    assert all(len(p) <= 1000 for p in parts)
    assert "\n".join(parts) == text


def test_escape_html():
    assert esc("<b>&") == "&lt;b&gt;&amp;"


def test_telegram_retrimite_fara_html_daca_e_refuzat():
    url = "https://api.telegram.org/botT/sendMessage"
    sess = FakeSession({url: [FakeResponse(400, "Bad Request: can't parse entities"), FakeResponse(200, "{}")]})
    tg = Telegram("T", "1", session=sess, sleep=lambda s: None)
    assert tg.send("<b>x")
    assert sess.posts[0]["data"]["parse_mode"] == "HTML"
    assert "parse_mode" not in sess.posts[1]["data"]


def test_telegram_eroare_retea():
    url = "https://api.telegram.org/botT/sendMessage"
    sess = FakeSession({url: requests.ConnectionError("down")})
    tg = Telegram("T", "1", session=sess, sleep=lambda s: None)
    assert not tg.send("x") and tg.erori == 1
