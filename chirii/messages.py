"""Mesajele propuse pentru proprietari: șablon de rezervă + validare.

Mesajele NU se trimit automat nicăieri. Apar în Telegram, iar tu le copiezi și le
trimiți manual pe platformă.
"""
from __future__ import annotations

import hashlib
import re

from .config import Config
from .extract import normalize
from .models import Listing

# Formule care fac un mesaj să sune a șablon sau a text generat automat.
FRAZE_INTERZISE = [
    "sper ca acest mesaj", "va gaseste bine", "as fi incantat", "as fi foarte incantat", "ma bucur sa",
    "va multumesc anticipat", "multumesc anticipat", "nu ezitati", "oportunitate", "perfect pentru mine",
    "exact ce caut", "exact ceea ce caut", "doresc sa imi exprim", "imi exprim interesul", "stimate",
    "stimata", "cu stima", "cu deosebita", "va scriu in legatura cu", "in speranta", "astept cu nerabdare",
    "chirias ideal", "chiriasul ideal", "de incredere si responsabil", "nu veti regreta", "garantez",
    "anuntul dumneavoastra mi-a atras atentia", "mi-a atras atentia", "minunat", "superb", "fantastic",
    "locuinta de vis", "as dori sa programez", "va stau la dispozitie", "raman la dispozitie",
]

_EMOJI = re.compile(
    "[\U0001F000-\U0001FAFF\U00002600-\U000027BF\U0001F900-\U0001F9FF\U00002B00-\U00002BFF\uFE0F\u200d]+"
)


def strip_emoji(text: str) -> str:
    return re.sub(r"[ \t]{2,}", " ", _EMOJI.sub("", text)).strip()


def sentences(text: str) -> list[str]:
    """Propozițiile mesajului, fără semnătura finală („Mulțumesc, Bogdan”)."""
    parts = [p for p in re.split(r"(?<=[.!?])\s+", text.strip()) if len(p.strip()) > 2]
    if parts and re.match(r"^(?:mul[tț]umesc|merci|o zi bun[aă])[^.?!]{0,40}$", parts[-1].strip(), re.I):
        parts = parts[:-1]
    return parts


def validate(msg: str, lst: Listing, cfg: Config) -> list[str]:
    """Lista de probleme; goală = mesaj bun."""
    problems: list[str] = []
    if _EMOJI.search(msg):
        problems.append("conține emoji")
    n = normalize(msg)
    bad = [f for f in FRAZE_INTERZISE if f in n]
    if bad:
        problems.append("formule de evitat: " + ", ".join(bad[:4]))
    cnt = len(sentences(msg))
    if not 3 <= cnt <= 6:
        problems.append(f"are {cnt} propoziții (vreau 3-5)")
    if len(msg) > 750:
        problems.append(f"prea lung ({len(msg)} caractere)")
    if msg.count("!") > 1:
        problems.append("prea multe semne de exclamare")
    if cfg.profil.nume.lower() not in msg.lower():
        problems.append("lipsește semnătura")
    if lst.pret and lst.pret > cfg.price_alert_max and str(cfg.price_alert_max) not in msg:
        problems.append(f"nu propune {cfg.price_alert_max} EUR")
    if lst.pret and lst.pret <= cfg.price_alert_max and re.search(r"\b(?:negoci|reducere|mai mic)", n):
        problems.append("negociază deși prețul e în buget")
    return problems


def _pick(options: list[str], seed: str, salt: str) -> str:
    h = int(hashlib.sha1(f"{seed}|{salt}".encode()).hexdigest(), 16)
    return options[h % len(options)]


def _zona_afisata(lst: Listing, bonus_label: str) -> str:
    if bonus_label:
        return bonus_label
    return {"avantgarden": "Avantgarden", "tractorul": "Tractorul"}.get(lst.zona, lst.zona.title())


def _ce(lst: Listing) -> tuple[str, bool]:
    """(substantivul cu articol, e feminin?) pentru acordul din propoziție."""
    return {
        "garsoniera": ("garsoniera", True),
        "studio": ("studioul", False),
        "2-camere": ("apartamentul de 2 camere", False),
        "3-camere": ("apartamentul de 3 camere", False),
    }.get(lst.camere, ("apartamentul", False))


def _detaliu(lst: Listing) -> str:
    if lst.etaj is not None:
        return " de la parter" if lst.etaj == 0 else f" de la etajul {lst.etaj}"
    if lst.suprafata:
        return f" de {lst.suprafata:g} mp"
    return ""


def template_message(lst: Listing, cfg: Config, bonus_label: str = "") -> str:
    p = cfg.profil
    seed = lst.key
    substantiv, fem = _ce(lst)
    obiect = f"{substantiv}{_detaliu(lst)} din {_zona_afisata(lst, bonus_label)}"
    disponibil = "disponibilă" if fem else "disponibil"
    liber = "liberă" if fem else "liber"
    pronume = "s-o" if fem else "să-l"

    deschidere = _pick([
        f"Bună ziua, am văzut anunțul pentru {obiect} și aș vrea {pronume} văd, dacă mai e {disponibil}.",
        f"Bună ziua, mă interesează {obiect}, mai este {disponibil}?",
        f"Bună ziua, vă scriu pentru {obiect}: mai este {liber}?",
    ], seed, "deschidere")
    prez = p.prezentare.strip().rstrip(".")
    despre = _pick([
        f"{prez[:1].upper()}{prez[1:]}; pot oferi {p.oferta}.",
        f"Pe scurt despre mine: {prez}; pot oferi {p.oferta}.",
    ], seed, "despre")

    parts = [deschidere, despre]
    if lst.pret and lst.pret > cfg.price_alert_max:
        parts.append(_pick([
            f"Ați accepta {cfg.price_alert_max} de euro pe lună, în condițiile astea?",
            f"Ar fi posibil {cfg.price_alert_max} de euro pe lună pentru un contract pe termen lung?",
        ], seed, "negociere"))

    intrebari: list[str] = []
    if lst.parcare in ("nementionat", "strada"):
        intrebari.append("are loc de parcare")
    if lst.vanzator == "agentie" and lst.comision != "0":
        intrebari.append("ce comision percepeți")
    if intrebari:
        q = " și ".join(intrebari)
        parts.append(q[0].upper() + q[1:] + "?")

    parts.append(_pick([
        "Când s-ar putea face o vizionare?",
        "Când ar fi posibilă o vizionare?",
    ], seed, "final") + f" Mulțumesc, {p.nume}")
    return " ".join(parts)
