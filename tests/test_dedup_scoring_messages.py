import pytest

from chirii import dedup
from chirii.messages import (
    FRAZE_INTERZISE,
    sentences,
    strip_emoji,
    template_message,
    validate,
)
from chirii.models import Listing
from chirii.scoring import enrich, hard_filter, prefilter, score, zone_bonus


def L(**kw) -> Listing:
    base = dict(url="https://www.storia.ro/ro/oferta/a", site="storia", zona="avantgarden",
                titlu="Apartament 2 camere", pret=420)
    base.update(kw)
    return Listing(**base)


# ---------------------------------------------------------------- dedup

def test_acelasi_apartament_pe_doua_site_uri():
    a = L(url="https://www.storia.ro/ro/oferta/a", titlu="Apartament 2 camere Avantgarden 3 bloc nou parcare subterana",
          suprafata=52, etaj=3, camere="2-camere", pret=430)
    b = L(url="https://www.publi24.ro/anunt/b.html", site="publi24",
          titlu="Inchiriez 2 camere bloc nou Avantgarden 3, parcare subterana", suprafata=51.5, etaj=3,
          camere="2-camere", pret=420)
    groups = dedup.group([a, b])
    assert len(groups) == 1
    assert dedup.pick_canonical(groups[0]) is b  # mai ieftin


def test_etaje_diferite_nu_sunt_duplicat():
    a = L(url="https://x.ro/1", suprafata=52, etaj=3, camere="2-camere", titlu="Avantgarden 3 bloc nou")
    b = L(url="https://x.ro/2", suprafata=52, etaj=4, camere="2-camere", titlu="Avantgarden 3 bloc nou")
    assert len(dedup.group([a, b])) == 2


def test_pret_prea_diferit_nu_e_duplicat():
    a = L(url="https://x.ro/1", pret=380, titlu="Apartament Coresi bloc nou mobilat")
    b = L(url="https://x.ro/2", pret=480, titlu="Apartament Coresi bloc nou mobilat")
    assert len(dedup.group([a, b])) == 2


def test_strict_cere_text_comun():
    fa = dedup.fingerprint(L(url="https://x.ro/1", suprafata=52, etaj=3, camere="2-camere", titlu="Lumină multă, vedere spre munte"))
    fb = dedup.fingerprint(L(url="https://x.ro/2", suprafata=52, etaj=3, camere="2-camere", titlu="Complex Qualis, finisaje premium"))
    assert dedup.similar(fa, fb)              # în aceeași rulare: grupate, se văd ambele linkuri
    assert not dedup.similar(fa, fb, strict=True)  # față de ce am trimis: nu ascundem anunțul


# ---------------------------------------------------------------- scoring / filtre

def test_prefiltru(cfg):
    assert prefilter(L(pret=520), cfg) == "pret"
    assert prefilter(L(pret=100), cfg) == "pret"
    assert prefilter(L(titlu="Apartament 3 camere"), cfg) == "tip"
    assert prefilter(L(titlu="Garsonieră în regim hotelier"), cfg) == "excludere"
    assert prefilter(L(), cfg) is None


def test_filtru_zona_si_parcare(cfg):
    a = L(descriere="Bloc nou, aproape de Coresi. Loc de parcare.")
    enrich(a, cfg)
    assert hard_filter(a, cfg, filtru_cuvinte=True) == "zona"
    assert hard_filter(a, cfg, filtru_cuvinte=False) is None

    b = L(descriere="Avantgarden 3, fără loc de parcare.")
    enrich(b, cfg)
    assert hard_filter(b, cfg, filtru_cuvinte=True) == "parcare"


def test_scor_si_eticheta(cfg):
    ok = L(pret=400, descriere="Avantgarden 3, loc de parcare, direct de la proprietar, 55 mp")
    enrich(ok, cfg)
    ev = score(ok, cfg)
    assert ev.eticheta == "OK" and ev.bonus_zona == "Avantgarden 3"
    assert ev.scor >= 90

    nego = L(pret=490, descriere="Avantgarden. Comision 50% + TVA. Agenția noastră.")
    enrich(nego, cfg)
    ev2 = score(nego, cfg)
    assert ev2.eticheta == "NEGOCIABIL" and ev2.scor < ev.scor
    assert any("parcare" in m for m in ev2.motive)


def test_bonus_doar_pentru_ag3(cfg):
    assert zone_bonus(L(descriere="Avantgarden 2"), cfg) == (0, "")
    assert zone_bonus(L(descriere="ansamblul AG3"), cfg)[0] == 10


# ---------------------------------------------------------------- mesaje

@pytest.mark.parametrize("pret,parcare,vanzator", [
    (400, "da", "proprietar"), (480, "nementionat", "agentie"), (430, "strada", "necunoscut"),
    (499, "da", "proprietar"),
])
def test_mesaj_sablon_trece_validarea(cfg, pret, parcare, vanzator):
    for i in range(6):  # variante diferite, alese după URL
        lst = L(url=f"https://x.ro/{i}", pret=pret, parcare=parcare, vanzator=vanzator, camere="2-camere", etaj=i)
        msg = template_message(lst, cfg)
        assert validate(msg, lst, cfg) == [], msg
        assert 3 <= len(sentences(msg)) <= 5
        assert ("430 de euro" in msg) == (pret > 430)
        assert ("parcare" in msg.lower()) == (parcare != "da")
        assert ("comision" in msg) == (vanzator == "agentie")


def test_validare_prinde_clisee_si_emoji(cfg):
    lst = L(pret=400)
    msg = "Bună ziua! Sper că acest mesaj vă găsește bine 😊. Sunt chiriașul ideal. Mulțumesc anticipat, Bogdan"
    problems = validate(msg, lst, cfg)
    assert any("emoji" in p for p in problems)
    assert any("formule" in p for p in problems)
    assert strip_emoji("Salut 😊 Bogdan") == "Salut Bogdan"


def test_validare_negociere(cfg):
    lst = L(pret=480)
    msg = "Bună ziua, mă interesează apartamentul. Sunt singur, fără animale. Când îl pot vedea? Mulțumesc, Bogdan"
    assert any("430" in p for p in validate(msg, lst, cfg))
    lst2 = L(pret=400)
    msg2 = "Bună ziua, mă interesează apartamentul. Se poate negocia prețul? Când îl pot vedea? Mulțumesc, Bogdan"
    assert any("negociază" in p for p in validate(msg2, lst2, cfg))


def test_frazele_interzise_sunt_normalizate():
    assert all(f == f.lower() and "ă" not in f and "ș" not in f for f in FRAZE_INTERZISE)
