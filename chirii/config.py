"""Încărcarea și validarea config.json.

Toate valorile au implicite rezonabile, așa că un config vechi (v1) încă pornește.
Prețurile pot fi suprascrise din variabile de mediu (PRICE_ALERT_MAX,
PRICE_NEGOTIABLE_MAX), util pentru un test rapid din workflow_dispatch.
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .extract import normalize


class ConfigError(ValueError):
    pass


@dataclass(frozen=True)
class Source:
    nume: str
    zona: str
    url: str
    filtru_cuvinte: bool = True
    activ: bool = True
    pagini: int = 30         # câte pagini de rezultate citim, cel mult (ne oprim când nu mai apar anunțuri noi)
    unde: str = "github"     # github = rulat de GitHub Actions; local = rulat de pe Mac, în browser


@dataclass(frozen=True)
class HttpCfg:
    user_agent: str = "chirii-brasov/2.0 (script personal de alerte)"
    timeout: float = 25
    pauza_min: float = 6
    pauza_max: float = 12
    max_cereri_per_site: int = 10
    max_detalii_per_site: int = 6
    # La prima rulare (state.json gol) citim mai multe pagini de anunț, ca anunțurile
    # deja publicate să vină toate din prima, nu pe bucăți în zilele următoare.
    max_detalii_prima_rulare: int = 300
    # Limita reală e timpul: după atâtea minute nu mai deschidem pagini noi și salvăm starea.
    max_durata_minute: float = 80
    respecta_robots: bool = True
    salveaza_html_debug: bool = True
    # Domenii cu protecție anti-bot: scriptul nu trimite nicio cerere spre ele,
    # nici măcar pentru detaliile unui anunț găsit prin Imoradar24.
    domenii_fara_cereri: tuple[str, ...] = ()


@dataclass(frozen=True)
class LocalCfg:
    """Setările runner-ului local (browser pe Mac)."""
    profil_browser: str = ".browser-profile"   # folderul cu cookie-urile browserului (rămâne pe Mac)
    canal: str = ""                             # "" = Chromium de la Playwright, "chrome" = Google Chrome instalat
    pauza_min: float = 6
    pauza_max: float = 12
    asteptare_verificare_minute: float = 10     # cât așteaptă să rezolvi tu o verificare în fereastră
    max_detalii_per_site: int = 300
    max_durata_minute: float = 120


@dataclass(frozen=True)
class AiCfg:
    activ: bool = False
    scor_minim: int = 6
    model: str = "claude-haiku-5-5"
    max_tokens: int = 900
    timeout: float = 60


@dataclass(frozen=True)
class Profil:
    nume: str = "Bogdan"
    meserie: str = "programator, lucrez de acasă"
    detalii: str = "mă mut singur, fără animale, am mașină"
    oferta: str = "contract de minim 12 luni și 2 chirii garanție"
    # Folosită de mesajele-șablon; scrisă ca o bucată de propoziție, la persoana I.
    prezentare: str = "lucrez de acasă ca programator, mă mut singur, fără animale, și țin la curățenie și ordine"


@dataclass(frozen=True)
class Config:
    price_alert_max: int
    price_negotiable_max: int
    price_min: int
    curs_eur_ron: float
    tipuri: tuple[str, ...]
    zone: tuple[str, ...]
    necesita_parcare: bool
    cuvinte_zona: dict[str, tuple[str, ...]]
    bonus_cuvinte: dict[str, int]
    cuvinte_excludere: tuple[str, ...]
    zone_alte: tuple[str, ...]
    profil: Profil
    ora_locala: int
    fus_orar: str
    rezumat_zilnic: bool
    mesaj_propus: bool
    max_alerte: int
    retentie_zile: int
    scadere_min_eur: int
    scadere_min_procent: float
    dedup_pret_procent: float
    dedup_mp: float
    dedup_prag_text: float
    scor_minim: int
    ai: AiCfg
    http: HttpCfg
    surse: tuple[Source, ...]
    tip_sursa: dict[str, str] = field(default_factory=dict)
    local: LocalCfg = field(default_factory=LocalCfg)

    def surse_active(self, unde: str = "github") -> list[Source]:
        return [s for s in self.surse if s.activ and s.unde == unde and (s.zona in self.zone or s.zona == "auto")]


def _int_env(name: str, default: int) -> int:
    val = os.environ.get(name, "").strip()
    if not val:
        return default
    try:
        return int(val)
    except ValueError as e:
        raise ConfigError(f"{name}={val!r} nu e număr întreg") from e


def _norm_list(values: Any) -> tuple[str, ...]:
    return tuple(normalize(str(v)) for v in (values or []) if str(v).strip())


def from_dict(raw: dict[str, Any]) -> Config:
    errors: list[str] = []

    alert_max = _int_env("PRICE_ALERT_MAX", int(raw.get("price_alert_max", 430)))
    nego_max = _int_env("PRICE_NEGOTIABLE_MAX", int(raw.get("price_negotiable_max", 500)))
    price_min = int(raw.get("price_min", 150))
    if not price_min < alert_max <= nego_max:
        errors.append(
            f"prețuri incoerente: price_min ({price_min}) < price_alert_max ({alert_max}) "
            f"<= price_negotiable_max ({nego_max})"
        )

    tipuri = tuple(raw.get("tipuri", ["2-camere", "garsoniera", "studio"]))
    tipuri_valide = {"garsoniera", "studio", "2-camere", "3-camere", "4-camere"}
    for t in tipuri:
        if t not in tipuri_valide:
            errors.append(f"tip necunoscut {t!r}; valori posibile: {sorted(tipuri_valide)}")

    zone = tuple(raw.get("zone", []))
    if not zone:
        errors.append("lista 'zone' e goală")

    cuvinte_zona = {z: _norm_list(v) for z, v in (raw.get("cuvinte_zona") or {}).items()}

    surse: list[Source] = []
    for i, s in enumerate(raw.get("surse", [])):
        try:
            surse.append(
                Source(
                    nume=str(s["nume"]).strip().lower(),
                    zona=str(s["zona"]).strip().lower(),
                    url=str(s["url"]).strip(),
                    filtru_cuvinte=bool(s.get("filtru_cuvinte", True)),
                    activ=bool(s.get("activ", True)),
                    pagini=max(1, min(60, int(s.get("pagini", 30)))),
                    unde=str(s.get("unde", "github")).strip().lower(),
                )
            )
        except KeyError as e:
            errors.append(f"sursa #{i} nu are câmpul {e}")
    for s in surse:
        if s.unde not in ("github", "local"):
            errors.append(f"sursa {s.nume}/{s.zona}: unde={s.unde!r}; valori posibile: github, local")
        if s.zona == "auto":
            continue  # zona se stabilește din text, după cuvintele-cheie ale fiecărei zone
        if s.activ and s.filtru_cuvinte and not cuvinte_zona.get(s.zona):
            errors.append(f"sursa {s.nume}/{s.zona} cere filtru_cuvinte, dar cuvinte_zona[{s.zona!r}] lipsește")
        if not s.url.startswith(("http://", "https://")):
            errors.append(f"sursa {s.nume}/{s.zona}: URL invalid {s.url!r}")

    scad = raw.get("scadere_pret") or {}
    dd = raw.get("dedup") or {}
    ai_raw = raw.get("ai") or {}
    http_raw = raw.get("http") or {}
    prof = raw.get("profil") or {}

    http_kwargs = {k: http_raw[k] for k in HttpCfg.__dataclass_fields__ if k in http_raw}
    if "domenii_fara_cereri" in http_kwargs:
        http_kwargs["domenii_fara_cereri"] = tuple(str(d).lower().strip() for d in http_kwargs["domenii_fara_cereri"])
    http = HttpCfg(**http_kwargs)
    if http.pauza_min > http.pauza_max:
        errors.append("http.pauza_min > http.pauza_max")

    if errors:
        raise ConfigError("config.json are probleme:\n- " + "\n- ".join(errors))

    return Config(
        price_alert_max=alert_max,
        price_negotiable_max=nego_max,
        price_min=price_min,
        curs_eur_ron=float(raw.get("curs_eur_ron", 5.0)),
        tipuri=tipuri,
        zone=zone,
        necesita_parcare=bool(raw.get("necesita_parcare", True)),
        cuvinte_zona=cuvinte_zona,
        bonus_cuvinte={normalize(k): int(v) for k, v in (raw.get("bonus_cuvinte") or {}).items()},
        cuvinte_excludere=_norm_list(raw.get("cuvinte_excludere")),
        zone_alte=_norm_list(raw.get("zone_alte")),
        profil=Profil(**{k: prof[k] for k in Profil.__dataclass_fields__ if k in prof}),
        ora_locala=int(raw.get("ora_locala", 7)),
        fus_orar=str(raw.get("fus_orar", "Europe/Bucharest")),
        rezumat_zilnic=bool(raw.get("rezumat_zilnic", True)),
        mesaj_propus=bool(raw.get("mesaj_propus", False)),
        max_alerte=int(raw.get("max_alerte_pe_rulare", 20)),
        retentie_zile=int(raw.get("retentie_zile", 90)),
        scadere_min_eur=int(scad.get("min_eur", 10)),
        scadere_min_procent=float(scad.get("min_procent", 2)),
        dedup_pret_procent=float(dd.get("toleranta_pret_procent", 10)),
        dedup_mp=float(dd.get("toleranta_mp", 2.5)),
        dedup_prag_text=float(dd.get("prag_text", 0.45)),
        scor_minim=int((raw.get("scoring") or {}).get("scor_minim", 0)),
        ai=AiCfg(
            activ=bool(raw.get("ai_activ", False)),
            scor_minim=int(raw.get("ai_scor_minim", 6)),
            model=str(ai_raw.get("model", "claude-haiku-5-5")),
            max_tokens=int(ai_raw.get("max_tokens", 900)),
            timeout=float(ai_raw.get("timeout", 60)),
        ),
        http=http,
        surse=tuple(surse),
        tip_sursa={k.lower(): v for k, v in (raw.get("tip_sursa") or {}).items()},
        local=LocalCfg(**{k: (raw.get("local") or {})[k] for k in LocalCfg.__dataclass_fields__ if k in (raw.get("local") or {})}),
    )


def load(path: str | Path) -> Config:
    path = Path(path)
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        raise ConfigError(f"{path} nu e JSON valid (linia {e.lineno}, coloana {e.colno}): {e.msg}") from e
    return from_dict(raw)
