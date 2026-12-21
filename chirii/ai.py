"""Evaluare cu AI (API Anthropic): notă 1-10, câmpuri verificate și mesaj propus.

Opțional: fără ANTHROPIC_API_KEY sau cu ai_activ=false, scriptul merge doar pe reguli
și pe mesajele-șablon. Mesajul generat e verificat (emoji, formule de evitat,
lungime, negociere); dacă nu trece, se cere o singură corectură, apoi șablonul.
"""
from __future__ import annotations

import json
import logging
import re
import time
from dataclasses import dataclass, field
from typing import Any

import requests

from .config import Config
from .messages import FRAZE_INTERZISE, strip_emoji, validate
from .models import Listing

log = logging.getLogger(__name__)

API_URL = "https://api.anthropic.com/v1/messages"


@dataclass
class AiResult:
    scor: int
    motive: str = ""
    mesaj: str = ""
    camere: str | None = None
    parcare: str | None = None
    vanzator: str | None = None
    comision: str | None = None
    probleme: str = ""
    avertismente: list[str] = field(default_factory=list)


def _reguli_contextuale(lst: Listing, cfg: Config) -> list[str]:
    reguli: list[str] = []
    if lst.pret and lst.pret > cfg.price_alert_max:
        reguli.append(
            f"Prețul cerut e {lst.pret} EUR, peste bugetul de {cfg.price_alert_max} EUR. Propune o singură dată, "
            f"politicos, {cfg.price_alert_max} de euro pe lună, legat de ce oferă el (termen lung, garanție). "
            "Fără insistență, fără argumente despre piață și fără să sugerezi că anunțul e prea scump."
        )
    else:
        reguli.append("Prețul e în buget: nu negocia și nu pomeni prețul.")
    if lst.parcare in ("nementionat", "strada"):
        reguli.append("Anunțul nu spune clar dacă are loc de parcare propriu; întreabă direct, scurt.")
    if lst.vanzator == "agentie" and lst.comision != "0":
        reguli.append("Pare anunț de agenție: întreabă scurt ce comision se percepe, dacă nu scrie în anunț.")
    if lst.camere in ("garsoniera", "studio"):
        reguli.append("E garsonieră/studio: nu pomeni nevoia unui birou separat.")
    return reguli


def system_prompt(cfg: Config) -> str:
    p = cfg.profil
    task = (
        "Pentru fiecare anunț primit faci două lucruri:\n1. evaluezi cât de bine se potrivește cu ce caută;\n"
        f"2. scrii mesajul pe care {p.nume} îl va trimite el, manual, proprietarului sau agentului."
        if cfg.mesaj_propus else
        "Pentru fiecare anunț primit evaluezi cât de bine se potrivește cu ce caută. Nu scrii niciun mesaj."
    )
    base = f"""Îl ajuți pe {p.nume} să găsească o chirie în Brașov. {task}

Despre {p.nume}: {p.meserie}; {p.detalii}. Poate oferi: {p.oferta}.
Caută: preferabil 2 camere (lucrează de acasă și vrea birou separat), dar acceptă și garsonieră sau studio; parcare obligatorie; apartament curat, liniștit, luminos; zona Avantgarden (în special Avantgarden 3) sau Tractorul.

Verifică prețul: dacă textul anunțului indică altă chirie lunară decât prețul primit (de ex. prețul e doar garanția, întreținerea sau e în lei), scrie asta în „probleme”.

Cum notezi (1-10): potrivirea cu cerințele de mai sus, starea apartamentului, costurile totale (întreținere, utilități, comision) și semnalele de alarmă. Scade nota pentru: închiriere pe termen scurt sau în regim hotelier, restricții incompatibile (doar studenți/cupluri), lipsa parcării, semne de țeapă (cere bani înainte de vizionare, proprietar „plecat în străinătate”, preț mult sub piață fără explicație).
"""
    keys = ('"scor": 1-10, "motive": "1-2 propoziții", "camere": "garsoniera|studio|2-camere|3-camere|necunoscut", '
            '"parcare": "da|nu|strada|nementionat", "vanzator": "proprietar|agentie|necunoscut", '
            '"comision": "0|da|necunoscut", "probleme": "semnale de alarmă sau șir gol"')
    if not cfg.mesaj_propus:
        return base + "\nRăspunzi DOAR cu un obiect JSON valid, fără text în jur, cu cheile:\n{" + keys + "}"
    interzise = ", ".join(f"„{f}”" for f in FRAZE_INTERZISE[:18])
    return base + f"""
Cum scrii mesajul:
- 3-5 propoziții scurte, în română cu diacritice, cum scrie un om de pe telefon unui necunoscut: politicos, direct, fără să se laude.
- Începe cu „Bună ziua,” și încheie cu „Mulțumesc, {p.nume}”.
- Pomenește un singur detaliu concret din anunț (strada, etajul, balconul, centrala proprie, că e mobilat, data de la care e liber). Nu inventa nimic din ce nu scrie în anunț.
- Spune într-o singură propoziție, nu ca listă, cine e și ce oferă (contract de minim 12 luni, 2 chirii garanție, singur, fără animale, ordonat).
- Încheie cu o întrebare despre vizionare.
- Fără emoji, fără semne de exclamare, fără superlative, fără limbaj de scrisoare oficială sau de reclamă. Nu folosi formule ca {interzise}.

Exemple de ton (nu le copia, doar tonul):
„Bună ziua, am văzut garsoniera de pe Coresi și aș vrea să o văd, dacă mai e disponibilă. Lucrez de acasă ca programator și caut ceva pe termen lung, pot semna pe minim 12 luni cu două chirii garanție. Locul de parcare din curte e inclus? Când ar fi posibilă o vizionare? Mulțumesc, {p.nume}”
„Bună ziua, mă interesează apartamentul de la etajul 2 din Avantgarden. Sunt singur, fără animale, și aș sta cel puțin un an, cu două chirii garanție. Ați accepta {cfg.price_alert_max} de euro pe lună în condițiile astea? Dacă se poate, aș veni să-l văd săptămâna asta. Mulțumesc, {p.nume}”

Răspunzi DOAR cu un obiect JSON valid, fără text în jur, cu cheile:
{{{keys}, "mesaj": "mesajul propus"}}"""


def user_prompt(lst: Listing, cfg: Config) -> str:
    reguli = "\n".join(f"- {r}" for r in _reguli_contextuale(lst, cfg))
    bloc_reguli = f"\nReguli pentru mesajul acestui anunț:\n{reguli}\n" if cfg.mesaj_propus else ""
    sup = f"{lst.suprafata:g} mp" if lst.suprafata else "necunoscută"
    etaj = "parter" if lst.etaj == 0 else (str(lst.etaj) if lst.etaj is not None else "necunoscut")
    text = (lst.descriere or lst.text)[:3500]
    pret_info = "verificat pe pagina anunțului" if lst.pret_sursa == "pagina" else "din listă, neverificat"
    return f"""Anunț de pe {lst.site} ({lst.url})
Titlu: {lst.titlu}
Preț: {lst.pret} EUR/lună ({pret_info}) | Zonă căutată: {lst.zona} | Camere: {lst.camere} | Suprafață: {sup} | Etaj: {etaj}
Detectat automat (poate greși, corectează din text): vânzător={lst.vanzator} (încredere {lst.vanzator_incredere}), comision={lst.comision}, parcare={lst.parcare}
{bloc_reguli}
Textul anunțului:
\"\"\"
{text}
\"\"\""""


def _extract_json(text: str) -> dict[str, Any]:
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        raise ValueError("răspunsul nu conține JSON")
    return json.loads(m.group(0))


class AiClient:
    def __init__(self, cfg: Config, api_key: str | None, session: requests.Session | None = None,
                 sleep=time.sleep):
        self.cfg = cfg
        self.key = api_key
        self.session = session or requests.Session()
        self._sleep = sleep
        self.erori = 0
        self.apeluri = 0

    @property
    def enabled(self) -> bool:
        return bool(self.cfg.ai.activ and self.key)

    def _call(self, system: str, messages: list[dict[str, str]]) -> str:
        body = {"model": self.cfg.ai.model, "max_tokens": self.cfg.ai.max_tokens, "system": system, "messages": messages}
        headers = {"x-api-key": self.key or "", "anthropic-version": "2023-06-01", "content-type": "application/json"}
        for attempt in (1, 2, 3):
            self.apeluri += 1
            r = self.session.post(API_URL, headers=headers, json=body, timeout=self.cfg.ai.timeout)
            if r.status_code in (429, 500, 502, 503, 529) and attempt < 3:
                wait = float(r.headers.get("retry-after") or 5 * attempt)
                log.warning("API AI: HTTP %d, reîncerc peste %.0fs", r.status_code, wait)
                self._sleep(min(wait, 60))
                continue
            if r.status_code >= 400:
                raise RuntimeError(f"API AI HTTP {r.status_code}: {r.text[:200]}")
            data = r.json()
            return "".join(b.get("text", "") for b in data.get("content", []) if b.get("type") == "text")
        raise RuntimeError("API AI indisponibil după 3 încercări")

    def evaluate(self, lst: Listing) -> AiResult | None:
        if not self.enabled:
            return None
        system = system_prompt(self.cfg)
        messages = [{"role": "user", "content": user_prompt(lst, self.cfg)}]
        try:
            raw = self._call(system, messages)
            data = _extract_json(raw)
            res = self._to_result(data)
            if not self.cfg.mesaj_propus:
                res.mesaj = ""
                return res
            res.mesaj = strip_emoji(res.mesaj)
            problems = validate(res.mesaj, lst, self.cfg)
            if problems:
                log.info("mesaj AI respins (%s); cer o corectură", "; ".join(problems))
                messages += [
                    {"role": "assistant", "content": raw},
                    {"role": "user", "content": "Rescrie doar mesajul, aceleași chei JSON. Probleme: "
                                                + "; ".join(problems)},
                ]
                data2 = _extract_json(self._call(system, messages))
                res.mesaj = strip_emoji(str(data2.get("mesaj", "")))
                problems = validate(res.mesaj, lst, self.cfg)
                if problems:
                    res.avertismente.append("mesaj AI respins: " + "; ".join(problems))
                    res.mesaj = ""  # main folosește șablonul
            return res
        except Exception as e:
            self.erori += 1
            log.warning("evaluare AI eșuată pentru %s: %s", lst.url, e)
            return None

    @staticmethod
    def _to_result(d: dict[str, Any]) -> AiResult:
        def pick(key: str, allowed: set[str]) -> str | None:
            v = str(d.get(key, "")).strip().lower()
            return v if v in allowed else None

        try:
            scor = int(round(float(d.get("scor", 0))))
        except (TypeError, ValueError):
            scor = 0
        return AiResult(
            scor=max(0, min(10, scor)),
            motive=str(d.get("motive", ""))[:300],
            mesaj=str(d.get("mesaj", "")),
            camere=pick("camere", {"garsoniera", "studio", "2-camere", "3-camere"}),
            parcare=pick("parcare", {"da", "nu", "strada", "nementionat"}),
            vanzator=pick("vanzator", {"proprietar", "agentie"}),
            comision=pick("comision", {"0", "da"}),
            probleme=str(d.get("probleme", ""))[:300],
        )
