"""Starea persistentă (state.json): ce anunțuri am văzut, la ce preț, ce am trimis.

Înlocuiește vechiul seen.json (o listă simplă de URL-uri) și îl migrează automat.
Fiecare anunț are istoricul de preț, ca scăderile să poată fi notificate.
"""
from __future__ import annotations

import json
import logging
import os
import tempfile
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from .models import Listing, canonical_url

log = logging.getLogger(__name__)

VERSIUNE = 2

# Statusuri
TRIMIS = "trimis"
RESPINS = "respins"
DUPLICAT = "duplicat"
IN_ASTEPTARE = "in_asteptare"   # n-am apucat să-i descărcăm detaliile (buget de cereri)
VECHI = "vechi"                 # migrat din seen.json; prețul nu era cunoscut

# Motive de respingere care merită reevaluate dacă prețul scade.
MOTIVE_DEPENDENTE_DE_PRET = {"pret", "scor", "ai_scor"}


@dataclass
class PriceChange:
    vechi: int | None
    nou: int | None

    @property
    def scazut(self) -> bool:
        return self.vechi is not None and self.nou is not None and self.nou < self.vechi


class State:
    def __init__(self, data: dict[str, Any] | None = None):
        data = data or {}
        self.ultima_rulare: str | None = data.get("ultima_rulare")
        self.anunturi: dict[str, dict[str, Any]] = data.get("anunturi", {})
        # Starea celuilalt runner (GitHub <-> Mac), doar pentru citire: așa nu primești de
        # două ori același anunț și nu apar conflicte git (fiecare scrie în fișierul lui).
        self.externe: dict[str, dict[str, Any]] = {}

    # ---------- încărcare / salvare
    @classmethod
    def load(cls, path: str | Path, legacy_seen: str | Path | None = None,
             extern: str | Path | None = None) -> State:
        path = Path(path)
        if path.exists() and path.stat().st_size > 0:
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except json.JSONDecodeError as e:
                # Nu pierdem istoricul în tăcere: păstrăm fișierul stricat pentru inspecție.
                backup = path.with_suffix(".corupt.json")
                path.replace(backup)
                log.error("state.json corupt (%s); mutat în %s, pornesc de la zero", e, backup.name)
                data = {}
            if data and data.get("versiune") != VERSIUNE:
                log.warning("state.json are versiunea %s, aștept %s", data.get("versiune"), VERSIUNE)
            st = cls(data)
        else:
            st = cls()
        if legacy_seen and not st.anunturi:
            st._migrate_seen(Path(legacy_seen))
        if extern and Path(extern).exists() and Path(extern).stat().st_size > 0:
            try:
                st.externe = json.loads(Path(extern).read_text(encoding="utf-8")).get("anunturi", {})
            except (json.JSONDecodeError, AttributeError):
                log.warning("%s nu poate fi citit; îl ignor", Path(extern).name)
        return st

    def _migrate_seen(self, path: Path) -> None:
        if not path.exists() or path.stat().st_size == 0:
            return
        try:
            urls = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            log.warning("seen.json nu e JSON valid; îl ignor")
            return
        if not isinstance(urls, list):
            return
        for url in urls:
            if isinstance(url, str) and url.startswith("http"):
                self.anunturi.setdefault(canonical_url(url), {
                    "url": url, "status": VECHI, "pret": None, "istoric_pret": [],
                    "prima_data": date.today().isoformat(),
                })
        log.info("am migrat %d linkuri din seen.json", len(urls))

    def to_dict(self) -> dict[str, Any]:
        return {"versiune": VERSIUNE, "ultima_rulare": self.ultima_rulare, "anunturi": self.anunturi}

    def save(self, path: str | Path) -> None:
        """Scriere atomică: un job oprit la jumătate nu lasă un JSON trunchiat."""
        path = Path(path)
        fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".state-", suffix=".json")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(self.to_dict(), f, ensure_ascii=False, indent=1, sort_keys=True)
                f.write("\n")
            os.replace(tmp, path)
        except BaseException:
            Path(tmp).unlink(missing_ok=True)
            raise

    # ---------- acces
    def get(self, key: str) -> dict[str, Any] | None:
        return self.anunturi.get(key)

    def known(self, key: str) -> dict[str, Any] | None:
        """Ce știm despre anunț din ambele stări. Prețul de referință e cel mai mic notificat."""
        own, ext = self.anunturi.get(key), self.externe.get(key)
        if own is None and ext is None:
            return None
        if own is None or own.get("status") in (None, IN_ASTEPTARE):
            if ext and ext.get("status") in (TRIMIS, DUPLICAT, RESPINS):
                return dict(ext)
            return dict(own) if own else None
        merged = dict(own)
        if ext and ext.get("pret_notificat") and merged.get("pret_notificat"):
            merged["pret_notificat"] = min(merged["pret_notificat"], ext["pret_notificat"])
        return merged

    def observe(self, lst: Listing, today: date) -> PriceChange:
        """Înregistrează că anunțul a apărut azi, cu prețul curent."""
        e = self.anunturi.get(lst.key)
        d = today.isoformat()
        if e is None:
            e = self.anunturi[lst.key] = {"prima_data": d, "istoric_pret": []}
        old = e.get("pret")
        e.update({"url": lst.url, "site": lst.site, "zona": lst.zona, "ultima_data": d})
        e.setdefault("prima_data", d)
        if lst.titlu:
            e["titlu"] = lst.titlu[:160]
        if lst.publicat:
            e["publicat"] = lst.publicat
        if lst.pret is not None and lst.pret != old:
            e["pret"] = lst.pret
            hist = e.setdefault("istoric_pret", [])
            if hist and hist[-1][0] == d:
                hist[-1][1] = lst.pret
            else:
                hist.append([d, lst.pret])
            del hist[:-20]  # ne ajung ultimele 20 de schimbări
        return PriceChange(old, lst.pret)

    def mark(self, key: str, status: str, motiv: str = "", **extra: Any) -> None:
        e = self.anunturi.setdefault(key, {"istoric_pret": []})
        e["status"] = status
        if motiv:
            e["motiv"] = motiv
        else:
            e.pop("motiv", None)
        for k, v in extra.items():
            if v is None:
                e.pop(k, None)
            else:
                e[k] = v

    def cache_details(self, key: str, lst: Listing) -> None:
        e = self.anunturi.setdefault(key, {"istoric_pret": []})
        e["detalii"] = {
            "camere": lst.camere, "suprafata": lst.suprafata, "etaj": lst.etaj,
            "parcare": lst.parcare, "vanzator": lst.vanzator, "comision": lst.comision,
            "vanzator_incredere": lst.vanzator_incredere,
            "publicat": lst.publicat,
            "descriere": lst.descriere[:2500],
        }

    def restore_details(self, key: str, lst: Listing) -> bool:
        e = self.anunturi.get(key) or {}
        det = e.get("detalii")
        if not det:
            return False
        lst.camere = det.get("camere") or lst.camere
        lst.suprafata = det.get("suprafata") if det.get("suprafata") is not None else lst.suprafata
        lst.etaj = det.get("etaj") if det.get("etaj") is not None else lst.etaj
        lst.parcare = det.get("parcare") or lst.parcare
        lst.vanzator = det.get("vanzator") or lst.vanzator
        lst.comision = det.get("comision") or lst.comision
        lst.vanzator_incredere = det.get("vanzator_incredere") or lst.vanzator_incredere
        lst.descriere = det.get("descriere") or lst.descriere
        lst.publicat = lst.publicat or det.get("publicat") or e.get("publicat")
        lst.detalii_ok = True
        return True

    def sent_fingerprints(self) -> list[tuple[str, dict[str, Any]]]:
        own = [(k, e["amprenta"]) for k, e in self.anunturi.items()
               if e.get("status") in (TRIMIS, DUPLICAT) and e.get("amprenta")]
        ext = [(k, e["amprenta"]) for k, e in self.externe.items()
               if k not in self.anunturi and e.get("status") in (TRIMIS, DUPLICAT) and e.get("amprenta")]
        return own + ext

    # ---------- întreținere
    def already_ran(self, today: date) -> bool:
        return self.ultima_rulare == today.isoformat()

    def prune(self, today: date, retention_days: int) -> int:
        limit = (today - timedelta(days=retention_days)).isoformat()
        old = [k for k, e in self.anunturi.items() if (e.get("ultima_data") or e.get("prima_data") or "9999") < limit]
        for k in old:
            del self.anunturi[k]
        return len(old)
