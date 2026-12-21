"""Filtre dure (resping) și scor 0-100 (ordonează și explică).

Filtrele dure întorc un motiv scurt, salvat în state.json; anunțurile respinse
pentru preț sau scor se reevaluează automat dacă prețul scade.
"""
from __future__ import annotations

from .config import Config
from .extract import (
    classify_rooms,
    detect_parking,
    detect_seller,
    floor_from_structured,
    has_keyword,
    normalize,
    parse_area,
    parse_floor,
    rooms_from_structured,
)
from .models import Evaluare, Listing


def enrich(lst: Listing, cfg: Config) -> None:
    """Completează câmpurile derivate: întâi din datele structurate, apoi din text."""
    st = lst.structurat
    full = lst.text_complet()

    rooms = rooms_from_structured(st.get("camere"))
    lst.camere = rooms or classify_rooms(lst.titlu, f"{lst.text} {lst.descriere}")

    if lst.suprafata is None:
        lst.suprafata = parse_area(full)
    if lst.etaj is None:
        lst.etaj = floor_from_structured(st.get("etaj"))
        if lst.etaj is None:
            lst.etaj = parse_floor(full)

    lst.parcare, detaliu = detect_parking(full)
    if detaliu:
        st["parcare_detaliu"] = detaliu

    lst.vanzator, lst.comision, lst.vanzator_incredere = detect_seller(
        full, structured=st.get("vanzator"), source_default=cfg.tip_sursa.get(lst.site)
    )


def prefilter(lst: Listing, cfg: Config) -> str | None:
    """Filtrele care se pot aplica doar pe datele din listă (înainte de cereri suplimentare)."""
    if lst.pret is None:
        return "fara_pret"
    if not (cfg.price_min <= lst.pret <= cfg.price_negotiable_max):
        return "pret"
    rooms = rooms_from_structured(lst.structurat.get("camere")) or classify_rooms(lst.titlu, lst.text)
    if rooms != "necunoscut" and rooms not in cfg.tipuri:
        return "tip"
    if has_keyword(normalize(f"{lst.titlu} {lst.text}"), cfg.cuvinte_excludere):
        return "excludere"
    return None


def zone_ok(lst: Listing, cfg: Config, filtru_cuvinte: bool) -> bool:
    if not filtru_cuvinte:
        return True
    kws = cfg.cuvinte_zona.get(lst.zona, ())
    return not kws or has_keyword(normalize(lst.text_complet()), kws) is not None


def hard_filter(lst: Listing, cfg: Config, filtru_cuvinte: bool) -> str | None:
    """Filtrele complete, după ce avem și descrierea."""
    pre = prefilter(lst, cfg)
    if pre:
        return pre
    if lst.camere != "necunoscut" and lst.camere not in cfg.tipuri:
        return "tip"
    if has_keyword(normalize(lst.text_complet()), cfg.cuvinte_excludere):
        return "excludere"
    if not zone_ok(lst, cfg, filtru_cuvinte):
        return "zona"
    if cfg.necesita_parcare and lst.parcare == "nu":
        return "parcare"
    return None


def zone_bonus(lst: Listing, cfg: Config) -> tuple[int, str]:
    text = normalize(lst.text_complet())
    best, label = 0, ""
    for kw, pts in cfg.bonus_cuvinte.items():
        if pts > best and has_keyword(text, (kw,)):
            best, label = pts, kw
    if label and ("avantgarden" in label or label.startswith("ag")):
        label = "Avantgarden 3"
    return best, label


def score(lst: Listing, cfg: Config) -> Evaluare:
    s = 50
    motive: list[str] = []
    assert lst.pret is not None
    if lst.pret <= cfg.price_alert_max:
        s += 15 + round(10 * (cfg.price_alert_max - lst.pret) / cfg.price_alert_max * 3)
        eticheta = "OK"
    else:
        over = (lst.pret - cfg.price_alert_max) / max(1, cfg.price_negotiable_max - cfg.price_alert_max)
        s -= round(10 * over)
        eticheta = "NEGOCIABIL"
        motive.append(f"peste țintă cu {lst.pret - cfg.price_alert_max} EUR")

    if lst.camere == "2-camere":
        s += 15
        motive.append("2 camere (birou separat)")
    elif lst.camere == "necunoscut":
        s -= 5
        motive.append("număr de camere neclar")

    if lst.parcare == "da":
        s += 10
    elif lst.parcare in ("nementionat", "strada"):
        s -= 5
        motive.append("parcare de confirmat" if lst.parcare == "nementionat" else "doar parcare pe stradă")

    bonus, label = zone_bonus(lst, cfg)
    s += bonus

    if lst.vanzator == "proprietar" or lst.comision == "0":
        s += 10
        motive.append("fără comision")
    elif lst.vanzator == "agentie":
        s -= 5

    if lst.suprafata:
        if lst.camere == "2-camere" and lst.suprafata >= 48:
            s += 5
        if lst.camere in ("garsoniera", "studio") and lst.suprafata < 25:
            s -= 5
            motive.append(f"doar {lst.suprafata:g} mp")

    return Evaluare(scor=max(0, min(100, s)), eticheta=eticheta, motive=motive, bonus_zona=label)
