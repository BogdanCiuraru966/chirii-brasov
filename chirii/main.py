"""Orchestrarea unei rulări + linia de comandă.

Etape:
  1. colectare   – câte o pagină de rezultate pe sursă (parsere dedicate);
  2. stare       – ce e nou, ce s-a ieftinit, ce am respins deja;
  3. prefiltru   – preț / tip / excluderi, doar din datele de listă (fără cereri în plus);
  4. detalii     – pagina anunțului, în limita bugetului per site, cu cache în state.json;
  5. filtre      – zonă, parcare, tip; scor pe reguli;
  6. deduplicare – între site-uri în aceeași rulare și față de ce am trimis deja;
  7. AI          – opțional: notă și verificări; mesaj propus doar cu mesaj_propus=true;
  8. Telegram    – alertele, apoi rezumatul zilnic.
"""
from __future__ import annotations

import argparse
import logging
import os
import sys
import time
import traceback
from collections import Counter
from itertools import zip_longest
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

from . import dedup
from .ai import AiClient
from .config import Config, ConfigError, Source, load
from .http import (
    Blocked,
    BudgetExceeded,
    DomainExcluded,
    Fetcher,
    FetchError,
    OfflineFetcher,
    PoliteFetcher,
    RobotsDisallowed,
    is_excluded,
)
from .messages import template_message
from .models import Evaluare, Listing
from .parsers import get_parser, site_for_url
from .report import RunStats, SourceStat, format_alert, format_summary
from .scoring import enrich, hard_filter, prefilter, score, zone_ok
from .state import (
    DUPLICAT,
    IN_ASTEPTARE,
    MOTIVE_DEPENDENTE_DE_PRET,
    RESPINS,
    TRIMIS,
    VECHI,
    State,
)
from .telegram import Telegram, esc

ROOT = Path(__file__).resolve().parent.parent
log = logging.getLogger("chirii")


@dataclass
class Candidate:
    lst: Listing
    kind: str                    # nou / scadere / mai_ieftin
    filtru: bool                 # trebuie confirmată zona prin cuvinte-cheie
    pret_vechi: int | None = None
    reeval: bool = False         # fusese respins pentru preț și s-a ieftinit
    ev: Evaluare | None = None
    others: list[Listing] = field(default_factory=list)


# ------------------------------------------------------------------ utilitare

def price_dropped(old: int | None, new: int | None, cfg: Config) -> bool:
    if not old or not new or new >= old:
        return False
    return old - new >= max(cfg.scadere_min_eur, old * cfg.scadere_min_procent / 100)


def _interleave(sources: list[Source]) -> list[Source]:
    """storia, imoradar24, romimo, storia, imoradar24, … ca pauzele per host să se suprapună."""
    by_site: dict[str, list[Source]] = {}
    for s in sources:
        by_site.setdefault(s.nume, []).append(s)
    out: list[Source] = []
    while any(by_site.values()):
        for lst in by_site.values():
            if lst:
                out.append(lst.pop(0))
    return out


def _host(url: str) -> str:
    return urlsplit(url).netloc.lower()


# ------------------------------------------------------------------ rularea

class Runner:
    def __init__(self, cfg: Config, state: State, fetcher: Fetcher, tg: Telegram, ai: AiClient,
                 today: date, debug_dir: Path | None = None, only: set[str] | None = None,
                 first_run: bool = False, unde: str = "github", clock=time.monotonic,
                 checkpoint=None):
        self.cfg = cfg
        self.state = state
        self.fetcher = fetcher
        self.tg = tg
        self.ai = ai
        self.today = today
        self.debug_dir = debug_dir
        self.only = only
        self.unde = unde
        self.stats = RunStats(zi=today)
        self.stats.unde = unde
        self._fara_detalii: set[str] = set()  # anunțuri ale căror pagini nu le putem citi deloc
        self.first_run = first_run
        if unde == "local":
            self.detail_limit = cfg.local.max_detalii_per_site
            self.max_seconds = cfg.local.max_durata_minute * 60
        else:
            self.detail_limit = cfg.http.max_detalii_prima_rulare if first_run else cfg.http.max_detalii_per_site
            self.max_seconds = cfg.http.max_durata_minute * 60
        self._clock = clock
        self._start = clock()
        # Salvează starea pe parcurs: dacă rularea e oprită (timp depășit pe GitHub, Mac închis),
        # paginile de anunț citite și alertele trimise nu se pierd și nu se retrimit.
        self._checkpoint = checkpoint or (lambda: None)
        self.stats.prima_rulare = first_run
        self.stats.limita_detalii = self.detail_limit

    def time_left(self) -> bool:
        return self._clock() - self._start < self.max_seconds

    # 1. colectare
    def collect(self) -> dict[str, tuple[Listing, bool]]:
        """Citește paginile de rezultate pe rând de la fiecare sursă (pagina 1 de peste tot,
        apoi pagina 2 …). Pauza obligatorie dintre două cereri spre același site se suprapune
        astfel cu cererile spre celelalte site-uri, iar rularea e de câteva ori mai scurtă."""
        sources = [s for s in self.cfg.surse_active(self.unde) if not self.only or s.nume in self.only]
        crawls: list[dict] = []
        for s in _interleave(sources):
            label = f"{s.nume}/{s.zona}"
            n = 2
            while label in self.stats.surse:
                label = f"{s.nume}/{s.zona} #{n}"
                n += 1
            self.stats.surse[label] = SourceStat()
            parser = get_parser(s.nume, self.cfg.curs_eur_ron)
            crawls.append({"src": s, "label": label, "parser": parser, "page": 0, "items": {}, "seen": set(),
                           "url": parser.prepare_url(s.url, self.cfg.price_negotiable_max), "done": False})

        while any(not c["done"] for c in crawls):
            if not self.time_left():
                for c in crawls:
                    if not c["done"]:
                        self.stats.surse[c["label"]].avertismente.append(
                            f"oprit după {c['page']} pagini: limita de timp a rulării")
                        c["done"] = True
                break
            for c in crawls:
                if not c["done"]:
                    self._crawl_step(c)

        merged: dict[str, tuple[Listing, bool]] = {}
        for c in crawls:
            s, st = c["src"], self.stats.surse[c["label"]]
            st.anunturi, st.pagini = len(c["items"]), c["page"]
            log.info("%s: %d anunțuri în %d pagini (strategie: %s)", c["label"], st.anunturi, st.pagini,
                     st.strategie or "-")
            auto = s.zona == "auto"
            filtru = s.filtru_cuvinte or auto
            for it in c["items"].values():
                it.zona_confirmata = not filtru
                prev = merged.get(it.key)
                if prev is None:
                    merged[it.key] = (it, filtru)
                else:
                    # aceeași pagină găsită de două surse: dacă una garantează zona, ajunge
                    p_lst = prev[0]
                    p_lst.zona_confirmata = p_lst.zona_confirmata or it.zona_confirmata
                    if not p_lst.zona and it.zona:
                        p_lst.zona = it.zona
                    merged[it.key] = (p_lst, prev[1] and filtru)
        return merged

    def _crawl_step(self, c: dict) -> None:
        """O pagină de rezultate pentru o sursă."""
        s, st, parser, url = c["src"], self.stats.surse[c["label"]], c["parser"], c["url"]
        if not url or c["page"] >= s.pagini:
            c["done"] = True
            return
        c["page"] += 1
        page = c["page"]
        c["seen"].add(url)
        try:
            html = self.fetcher.get(url, s.nume, "lista")
        except FetchError as e:
            if page == 1:
                st.eroare = e.motiv
            elif "404" not in e.motiv:  # 404 după pagina 1 = am trecut de ultima pagină
                st.avertismente.append(f"pagina {page}: {e.motiv}")
            log.warning("%s (pagina %d): %s", c["label"], page, e)
            c["done"] = True
            return
        res = parser.parse_list(html, url, "" if s.zona == "auto" else s.zona, page_no=page)
        if page == 1:
            st.strategie = res.strategie
            st.avertismente.extend(res.avertismente)
            if not res.items:
                st.eroare = "0 anunțuri (pagină goală, blocată sau structură schimbată)"
                self._save_debug(c["label"], html)
        new = [i for i in res.items if i.key not in c["items"]]
        if not new:
            c["done"] = True  # ultima pagină (sau site-ul ignoră parametrul de pagină)
            return
        for i in new:
            c["items"][i.key] = i
        c["url"] = res.next_url if res.next_url not in c["seen"] else None
        if not c["url"]:
            c["done"] = True

    def _save_debug(self, label: str, html: str) -> None:
        if not (self.debug_dir and self.cfg.http.salveaza_html_debug):
            return
        self.debug_dir.mkdir(parents=True, exist_ok=True)
        name = label.replace("/", "_").replace(" #", "_") + "_lista.html"
        (self.debug_dir / name).write_text(html, encoding="utf-8")

    # 2. stare
    def classify(self, prev: dict | None, lst: Listing) -> tuple[str | None, int | None, bool]:
        """(tip candidat, prețul de referință, reevaluare după scădere de preț)."""
        if prev is None or prev.get("status") in (None, IN_ASTEPTARE):
            return "nou", None, False
        status = prev["status"]
        if status in (TRIMIS, DUPLICAT, VECHI):
            ref = prev.get("pret_notificat")
            if ref and lst.pret and lst.pret <= self.cfg.price_negotiable_max and price_dropped(ref, lst.pret, self.cfg):
                return "scadere", ref, False
            return None, None, False
        if status == RESPINS and prev.get("motiv") in MOTIVE_DEPENDENTE_DE_PRET:
            if price_dropped(prev.get("pret_respins"), lst.pret, self.cfg):
                return "nou", None, True
        return None, None, False

    def reject(self, c: Candidate | Listing, motiv: str) -> None:
        lst = c.lst if isinstance(c, Candidate) else c
        self.state.mark(lst.key, RESPINS, motiv, pret_respins=lst.pret)
        self.stats.respinse[motiv] += 1
        log.debug("respins (%s): %s", motiv, lst.url)

    def defer(self, c: Candidate, motiv: str) -> None:
        # O scădere de preț amânată rămâne „trimis” și va fi detectată din nou mâine.
        if c.kind == "nou":
            self.state.mark(c.lst.key, IN_ASTEPTARE, motiv)
        self.stats.in_asteptare += 1
        self.stats.amanate[motiv] += 1

    # 4. detalii
    def _verify_price(self, c: Candidate) -> None:
        """Prețul de pe pagina anunțului e cel corect; cel din listă poate fi greșit."""
        lst = c.lst
        if not lst.pret_pagina:
            return
        if lst.pret_pagina != lst.pret:
            log.warning("%s: prețul din listă (%s) diferă de cel din pagină (%s); folosesc pagina",
                        lst.url, lst.pret, lst.pret_pagina)
            lst.pret_lista, lst.pret = lst.pret, lst.pret_pagina
            self.stats.preturi_corectate[lst.site] += 1
            self.state.observe(lst, self.today)  # istoricul păstrează prețul verificat
        lst.pret_sursa = "pagina"

    def _fallback(self, c: Candidate, motiv: str) -> bool:
        """Pagina anunțului nu poate fi citită acum. True = putem continua fără ea."""
        if c.kind == "nou" and not c.reeval:
            self.defer(c, motiv)
            return False
        # Scădere de preț / reevaluare: mergem mai departe doar dacă prețul din listă e sigur.
        if self.state.restore_details(c.lst.key, c.lst) and c.lst.pret_sursa == "structurat":
            return True
        self.defer(c, motiv)
        return False

    def fetch_details(self, cands: list[Candidate]) -> list[Candidate]:
        # Ordinea: scăderile de preț, apoi anunțurile cu zona garantată, apoi cele mai ieftine.
        cands.sort(key=lambda c: (c.kind == "nou", not c.lst.zona_confirmata, c.lst.pret or 10**6))
        # Pe rând de pe fiecare site (storia, romimo, storia, romimo…), ca pauzele să se suprapună.
        by_host: dict[str, list[Candidate]] = {}
        for c in cands:
            by_host.setdefault(_host(c.lst.url), []).append(c)
        cands = [c for group in zip_longest(*by_host.values()) for c in group if c is not None]
        per_host: Counter = Counter()
        ready: list[Candidate] = []
        for c in cands:
            lst = c.lst
            # Pentru un anunț nou folosim cache-ul; când e vorba de preț (scădere, reevaluare)
            # citim pagina din nou, ca să verificăm prețul.
            needs_fresh = c.kind != "nou" or c.reeval
            if not needs_fresh and self.state.restore_details(lst.key, lst):
                ready.append(c)
                continue
            host = _host(lst.url)
            restored = False
            if is_excluded(host, self.cfg.http.domenii_fara_cereri):
                self._fara_detalii.add(lst.key)
            elif per_host[host] >= self.detail_limit or not self.time_left():
                if not self._fallback(c, "limita" if self.time_left() else "timp"):
                    continue
                restored = True
            else:
                site = site_for_url(lst.url, lst.site)
                try:
                    per_host[host] += 1
                    html = self.fetcher.get(lst.url, site, "anunt")
                    get_parser(site, self.cfg.curs_eur_ron).parse_detail(html, lst)
                    self._verify_price(c)
                except (BudgetExceeded, Blocked) as e:
                    if not self._fallback(c, "blocat" if isinstance(e, Blocked) else "limita"):
                        continue
                    restored = True
                except (RobotsDisallowed, DomainExcluded) as e:
                    log.info("fără detalii pentru %s: %s", lst.url, e)
                    self._fara_detalii.add(lst.key)
                except FetchError as e:
                    if "404" in e.motiv:
                        self.reject(c, "disparut")
                        continue
                    log.warning("detalii eșuate pentru %s: %s", lst.url, e)
                    if not self._fallback(c, "eroare"):
                        continue
                    restored = True

            if c.kind == "scadere" and not price_dropped(c.pret_vechi, lst.pret, self.cfg):
                log.info("scăderea de preț pentru %s nu se confirmă pe pagină (%s)", lst.url, lst.pret)
                continue
            if not restored:
                enrich(lst, self.cfg)
                if lst.detalii_ok:
                    self.state.cache_details(lst.key, lst)
            ready.append(c)
            if sum(per_host.values()) % 10 == 0:
                self._checkpoint()
        return ready

    # 5. filtre
    def filter_and_score(self, ready: list[Candidate]) -> list[Candidate]:
        passed: list[Candidate] = []
        for c in ready:
            lst = c.lst
            if not lst.detalii_ok and c.filtru and not zone_ok(lst, self.cfg, True):
                # fără descriere nu putem confirma zona: amânăm, dacă există o șansă să o citim mâine
                if lst.key in self._fara_detalii:
                    self.reject(c, "zona_neconfirmata")
                else:
                    self.defer(c, "fara_detalii")
                continue
            motiv = hard_filter(lst, self.cfg, c.filtru)
            if motiv:
                self.reject(c, motiv)
                continue
            c.ev = score(lst, self.cfg)
            if c.ev.scor < self.cfg.scor_minim:
                self.reject(c, "scor")
                continue
            passed.append(c)
        return passed

    # 6. deduplicare
    def deduplicate(self, passed: list[Candidate]) -> list[Candidate]:
        kw = dict(pret_procent=self.cfg.dedup_pret_procent, toleranta_mp=self.cfg.dedup_mp,
                  prag_text=self.cfg.dedup_prag_text)
        by_key = {c.lst.key: c for c in passed}
        news = [c.lst for c in passed if c.kind == "nou"]
        out: list[Candidate] = [c for c in passed if c.kind == "scadere"]
        sent = self.state.sent_fingerprints()

        for grp in dedup.group(news, **kw):
            canon = dedup.pick_canonical(grp)
            others = [x for x in grp if x is not canon]
            canon.surse_duplicat = [{"site": o.site, "url": o.url, "pret": o.pret} for o in others]
            keys = {x.key for x in grp}
            fp = dedup.fingerprint(canon)
            match = next((k for k, afp in sent if k not in keys and dedup.similar(fp, afp, strict=True, **kw)), None)
            c = by_key[canon.key]
            c.others = others
            if match:
                ref = (self.state.known(match) or {}).get("pret_notificat")
                if price_dropped(ref, canon.pret, self.cfg):
                    c.kind, c.pret_vechi = "mai_ieftin", ref
                    out.append(c)
                else:
                    for x in grp:
                        self.state.mark(x.key, DUPLICAT, duplicat_de=match, pret_notificat=x.pret,
                                        amprenta=dedup.fingerprint(x))
                    self.stats.duplicate += len(grp)
                continue
            self.stats.duplicate += len(others)
            out.append(c)
        return out

    # 7-8. AI, mesaj, Telegram
    def notify(self, to_alert: list[Candidate]) -> None:
        to_alert.sort(key=lambda c: -(c.ev.scor if c.ev else 0))
        sent = 0
        for c in to_alert:
            lst, ev = c.lst, c.ev
            assert ev is not None
            if sent >= self.cfg.max_alerte:
                self.defer(c, "max_alerte")
                continue
            ai_probleme = ""
            res = self.ai.evaluate(lst) if self.ai.enabled else None
            if res:
                if lst.camere == "necunoscut" and res.camere:
                    lst.camere = res.camere
                    if lst.camere not in self.cfg.tipuri:
                        self.reject(c, "tip")
                        continue
                if lst.parcare == "nementionat" and res.parcare:
                    if res.parcare == "nu" and self.cfg.necesita_parcare:
                        self.reject(c, "parcare")
                        continue
                    lst.parcare = res.parcare
                if lst.vanzator_incredere == "mica" and res.vanzator:
                    lst.vanzator, lst.vanzator_incredere = res.vanzator, "medie"
                    if res.comision:
                        lst.comision = res.comision
                if res.scor < self.cfg.ai.scor_minim:
                    self.reject(c, "ai_scor")
                    continue
                ev = score(lst, self.cfg)  # recalculat după corecturile AI
                ev.ai_scor, ev.ai_motive = res.scor, res.motive
                ev.scor = round(0.6 * ev.scor + 0.4 * res.scor * 10)
                ai_probleme = res.probleme
                if res.mesaj:
                    ev.mesaj, ev.mesaj_sursa = res.mesaj, "ai"
            if self.cfg.mesaj_propus and not ev.mesaj:
                ev.mesaj = template_message(lst, self.cfg, ev.bonus_zona)

            if not self.tg.send(format_alert(lst, ev, c.kind, c.pret_vechi, ai_probleme, self.today)):
                self.defer(c, "telegram")
                continue
            sent += 1
            self.state.mark(lst.key, TRIMIS, pret_notificat=lst.pret, amprenta=dedup.fingerprint(lst),
                            scor=ev.scor, trimis_la=self.today.isoformat(), pret_respins=None)
            for o in c.others:
                self.state.mark(o.key, DUPLICAT, duplicat_de=lst.key, pret_notificat=o.pret,
                                amprenta=dedup.fingerprint(o))
            self._checkpoint()
            if c.kind == "scadere":
                self.stats.scaderi += 1
            elif c.kind == "mai_ieftin":
                self.stats.mai_ieftin += 1
            elif ev.eticheta == "OK":
                self.stats.trimise_ok += 1
            else:
                self.stats.trimise_nego += 1
            if c.kind == "nou" and lst.publicat and (self.today - date.fromisoformat(lst.publicat)).days > 3:
                self.stats.noi_dar_vechi += 1

    def run(self) -> RunStats:
        items = self.collect()
        self.stats.analizate = len(items)
        cands: list[Candidate] = []
        for key, (lst, filtru) in items.items():
            prev = self.state.known(key)
            self.state.observe(lst, self.today)
            kind, pret_vechi, reeval = self.classify(prev, lst)
            if kind is None:
                if prev and prev.get("status") == VECHI and not prev.get("pret_notificat"):
                    self.state.mark(key, VECHI, pret_notificat=lst.pret)
                continue
            motiv = prefilter(lst, self.cfg, filtru)
            if motiv:
                self.reject(lst, motiv)
                continue
            cands.append(Candidate(lst, kind, filtru, pret_vechi, reeval))

        self._checkpoint()
        ready = self.fetch_details(cands)
        self._checkpoint()
        passed = self.filter_and_score(ready)
        self.notify(self.deduplicate(passed))

        self.stats.cereri = self.fetcher.stats()
        self.stats.ai_apeluri, self.stats.ai_erori = self.ai.apeluri, self.ai.erori
        self.stats.curatate = self.state.prune(self.today, self.cfg.retentie_zile)
        if self.cfg.rezumat_zilnic:
            self.stats.telegram_erori = self.tg.erori
            self.tg.send(format_summary(self.stats))
        return self.stats


# ------------------------------------------------------------------ programare

def should_run(now: datetime, state: State, cfg: Config, manual: bool) -> tuple[bool, str]:
    """Rulăm o dată pe zi, la prima pornire după ora_locala (ora României, cu DST inclus)."""
    if manual:
        return True, "pornire manuală"
    if now.hour < cfg.ora_locala:
        return False, f"ora locală {now:%H:%M} e înainte de {cfg.ora_locala:02d}:00"
    if state.already_ran(now.date()):
        return False, f"am rulat deja azi ({now.date()})"
    return True, "rulare programată"


# ------------------------------------------------------------------ --verifica

def verifica(directory: Path, cfg: Config) -> int:
    """Rulează parserele pe pagini salvate și arată ce extrag. Fără rețea."""
    files = sorted(directory.glob("*_lista.html")) + sorted(directory.glob("*_anunt.html"))
    if not files:
        print(f"Niciun fișier <site>_lista.html / <site>_anunt.html în {directory}")
        return 1
    for f in files:
        site, kind = f.stem.rsplit("_", 1)
        parser = get_parser(site, cfg.curs_eur_ron)
        html = f.read_text(encoding="utf-8", errors="replace")
        print(f"\n=== {f.name} (parser: {type(parser).__name__}) ===")
        if kind == "lista":
            res = parser.parse_list(html, f"https://{site}.invalid/lista", cfg.zone[0])
            print(f"anunțuri: {len(res.items)} · strategie: {res.strategie or '-'}")
            for w in res.avertismente:
                print(f"  ! {w}")
            for it in res.items[:8]:
                print(f"  {it.pret:>5} EUR | {it.titlu[:60]!r} | {it.url}")
        else:
            lst = Listing(url=f"https://{site}.invalid/anunt", site=site, zona=cfg.zone[0])
            parser.parse_detail(html, lst)
            if lst.pret is None:
                from .extract import parse_price
                lst.pret = parse_price(lst.descriere, cfg.curs_eur_ron)
            enrich(lst, cfg)
            print(f"titlu: {lst.titlu[:80]!r}\npreț: {lst.pret} · camere: {lst.camere} · mp: {lst.suprafata} · "
                  f"etaj: {lst.etaj}\nparcare: {lst.parcare} · vânzător: {lst.vanzator} ({lst.vanzator_incredere})"
                  f" · comision: {lst.comision}\ndescriere: {lst.descriere[:300]!r}")
    return 0


# ------------------------------------------------------------------ CLI

def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(prog="python -m chirii", description="Alerte de chirii Brașov")
    p.add_argument("--config", default=str(ROOT / "config.json"))
    p.add_argument("--state", default=None, help="implicit state.json (GitHub) sau state_local.json (--local)")
    p.add_argument("--local", action="store_true",
                   help="rulează sursele marcate \"unde\": \"local\" (OLX, Lajumate, Imobiliare.ro) într-un browser vizibil")
    p.add_argument("--programat", action="store_true", help="cu --local: rulează doar o dată pe zi (pentru launchd)")
    p.add_argument("--dry-run", action="store_true", help="nu trimite pe Telegram și nu salvează starea")
    p.add_argument("--salveaza-stare", action="store_true", help="cu --dry-run: salvează totuși starea")
    p.add_argument("--force", action="store_true", help="ignoră ora locală și „deja rulat azi”")
    p.add_argument("--offline", metavar="DIR", help="citește <site>_lista.html / <site>_anunt.html din DIR")
    p.add_argument("--doar", metavar="SITE[,SITE]", help="doar aceste surse, ex. storia,imoradar24")
    p.add_argument("--verifica", metavar="DIR", help="arată ce extrag parserele din pagini salvate și ieși")
    p.add_argument("--fara-ai", action="store_true", help="dezactivează AI pentru rularea asta")
    p.add_argument("-v", "--verbose", action="store_true")
    return p.parse_args(argv)


def load_dotenv(path: Path) -> None:
    """Citește TG_TOKEN etc. din .env (folosit pe Mac). Variabilele deja setate au prioritate."""
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


def main(argv: list[str] | None = None) -> int:
    from dataclasses import replace

    args = parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)-7s %(name)s: %(message)s",
        datefmt="%H:%M:%S",
    )
    unde = "local" if args.local else "github"
    if args.local:
        load_dotenv(ROOT / ".env")
    token, chat = os.environ.get("TG_TOKEN"), os.environ.get("TG_CHAT_ID")
    tg = Telegram(token, chat, dry_run=args.dry_run)

    try:
        cfg = load(args.config)
    except (ConfigError, OSError) as e:
        log.error("%s", e)
        tg.send(f"<b>Chirii: config.json invalid</b>\n{esc(e)}")
        return 2

    if args.verifica:
        return verifica(Path(args.verifica), cfg)

    own_state = Path(args.state) if args.state else ROOT / ("state_local.json" if args.local else "state.json")
    other_state = ROOT / ("state.json" if args.local else "state_local.json")
    now = datetime.now(ZoneInfo(cfg.fus_orar))
    today = now.date()
    state = State.load(own_state, legacy_seen=None if args.local else ROOT / "seen.json", extern=other_state)

    if args.local:
        if args.programat and not args.force and state.already_ran(today):
            log.info("rularea locală s-a făcut deja azi (%s); ies", today)
            return 0
    else:
        manual = bool(args.force or args.offline or os.environ.get("GITHUB_EVENT_NAME") == "workflow_dispatch")
        ok, why = should_run(now, state, cfg, manual)
        log.info("%s", why)
        if not ok:
            return 0

    if args.fara_ai:
        cfg = replace(cfg, ai=replace(cfg.ai, activ=False))
    first_run = state.ultima_rulare is None
    if args.local:
        # Pe Mac, sursele protejate sunt chiar ce vrem să citim: nu le mai excludem.
        cfg = replace(cfg, http=replace(cfg.http, domenii_fara_cereri=()))

    if args.offline:
        fetcher: Fetcher = OfflineFetcher(args.offline)
    elif args.local:
        from .browser import BrowserFetcher
        profil = Path(cfg.local.profil_browser)
        if not profil.is_absolute():
            cfg = replace(cfg, local=replace(cfg.local, profil_browser=str(ROOT / profil)))
        fetcher = BrowserFetcher(cfg.local)
    else:
        fetcher = PoliteFetcher(cfg.http)

    ai = AiClient(cfg, os.environ.get("ANTHROPIC_API_KEY"))
    only = {s.strip().lower() for s in args.doar.split(",")} if args.doar else None
    save = not args.dry_run or args.salveaza_stare
    runner = Runner(cfg, state, fetcher, tg, ai, today, debug_dir=ROOT / "debug", only=only,
                    first_run=first_run, unde=unde,
                    checkpoint=(lambda: state.save(own_state)) if save else None)

    # GitHub oprește jobul la timp depășit cu SIGINT/SIGTERM: le tratăm ca întrerupere și salvăm.
    import signal

    def _on_term(signum, frame):
        raise KeyboardInterrupt(f"semnal {signum}")

    signal.signal(signal.SIGTERM, _on_term)
    try:
        runner.run()
        state.ultima_rulare = today.isoformat()
    except KeyboardInterrupt:
        log.warning("rulare întreruptă; salvez ce am găsit până acum")
        if save:
            state.save(own_state)
        tg.send(f"<b>Chirii{' (Mac)' if args.local else ''}: rulare întreruptă</b>\n"
                "Ce s-a găsit până acum e salvat; rularea următoare continuă de unde a rămas.")
        return 130
    except Exception as e:
        log.error("rularea a eșuat:\n%s", traceback.format_exc())
        tg.send(f"<b>Chirii{' (Mac)' if args.local else ''}: rularea a eșuat</b>\n"
                f"{esc(type(e).__name__)}: {esc(str(e)[:500])}")
        if save:
            state.save(own_state)  # observațiile făcute până aici sunt corecte
        return 1
    finally:
        if hasattr(fetcher, "close"):
            fetcher.close()
    if save:
        state.save(own_state)
    return 0


if __name__ == "__main__":
    sys.exit(main())
