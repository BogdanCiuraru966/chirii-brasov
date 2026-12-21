"""Structurile de date comune."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any
from urllib.parse import urlsplit, urlunsplit


def canonical_url(url: str) -> str:
    """Cheia unui anunț: fără query, fără fragment, fără slash final, host cu litere mici."""
    parts = urlsplit(url.strip())
    path = parts.path.rstrip("/") or "/"
    return urlunsplit((parts.scheme.lower() or "https", parts.netloc.lower(), path, "", ""))


@dataclass
class Listing:
    url: str
    site: str
    zona: str
    titlu: str = ""
    pret: int | None = None            # EUR / lună (după verificare: prețul de pe pagina anunțului)
    pret_sursa: str = ""               # structurat (JSON-ul site-ului) / text (citit din card) / pagina (verificat)
    pret_pagina: int | None = None     # prețul găsit pe pagina anunțului
    pret_lista: int | None = None      # prețul din listă, păstrat doar dacă diferă de cel verificat
    publicat: str | None = None        # data publicării (ISO), dacă site-ul o arată
    text: str = ""                     # text din pagina de listă (card)
    descriere: str = ""                # text din pagina anunțului
    camere: str = "necunoscut"         # garsoniera / studio / 2-camere / 3-camere / necunoscut
    suprafata: float | None = None     # mp
    etaj: int | None = None            # 0 = parter
    parcare: str = "nementionat"       # da / nu / strada / nementionat
    vanzator: str = "necunoscut"       # proprietar / agentie / necunoscut
    comision: str = "necunoscut"       # 0 / da / necunoscut
    vanzator_incredere: str = "mica"   # mare / medie / mica
    zona_confirmata: bool = False      # URL-ul sursei garantează zona
    structurat: dict[str, Any] = field(default_factory=dict)  # câmpuri brute din JSON-ul site-ului
    detalii_ok: bool = False
    surse_duplicat: list[dict[str, Any]] = field(default_factory=list)

    @property
    def key(self) -> str:
        return canonical_url(self.url)

    def text_complet(self) -> str:
        return " ".join(x for x in (self.titlu, self.text, self.descriere) if x)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class Evaluare:
    """Rezultatul evaluării unui anunț (reguli + AI opțional)."""
    scor: int                       # 0-100
    eticheta: str                   # OK / NEGOCIABIL
    motive: list[str] = field(default_factory=list)
    ai_scor: int | None = None
    ai_motive: str = ""
    mesaj: str = ""
    mesaj_sursa: str = "sablon"     # ai / sablon
    bonus_zona: str = ""            # ex. "Avantgarden 3"
