"""Deduplicare între site-uri: același apartament postat pe mai multe portaluri.

Comparăm o „amprentă”: zonă, camere, suprafață, etaj, preț și cuvintele din
titlu + începutul descrierii. Regula e conservatoare, pentru că în blocurile noi
din Avantgarden multe apartamente au aceeași suprafață:
- câmpurile cunoscute la ambele anunțuri trebuie să se potrivească (toleranțe din config);
- apoi e nevoie fie de text asemănător, fie de suprafață + etaj + camere identice
  și un minim de text comun.

În cadrul aceleiași rulări, duplicatele nu se pierd: alerta arată toate linkurile
(„apare și pe …”), deci o potrivire greșită costă puțin.
"""
from __future__ import annotations

import re
from typing import Any

from .extract import normalize
from .models import Listing

_STOP = set(
    "apartament apartamentul inchiriez inchiriere inchiriat de la cu si in pe din un o pentru la "
    "mp lei eur euro camere camera brasov zona bloc etaj etajul este sunt are se va the and "
    "garsoniera studio decomandat semidecomandat nou noua nou-nout disponibil imediat".split()
)


def tokens(text: str, limit_words: int = 60) -> set[str]:
    words = re.findall(r"[a-z0-9]{3,}", normalize(text))
    return {w for w in words[:limit_words] if w not in _STOP and not w.isdigit()}


def fingerprint(lst: Listing) -> dict[str, Any]:
    return {
        "zona": lst.zona,
        "camere": lst.camere if lst.camere != "necunoscut" else None,
        "suprafata": lst.suprafata,
        "etaj": lst.etaj,
        "pret": lst.pret,
        "tokens": sorted(tokens(f"{lst.titlu} {lst.descriere[:400] or lst.text[:400]}")),
    }


def jaccard(a: set[str] | list[str], b: set[str] | list[str]) -> float:
    sa, sb = set(a), set(b)
    if not sa or not sb:
        return 0.0
    return len(sa & sb) / len(sa | sb)


def similar(
    a: dict[str, Any],
    b: dict[str, Any],
    pret_procent: float = 10,
    toleranta_mp: float = 2.5,
    prag_text: float = 0.45,
    strict: bool = False,
) -> bool:
    """`strict=True` pentru comparația cu anunțuri deja trimise (acolo o potrivire
    greșită ar ascunde un anunț, deci cerem mai mult text comun)."""
    if a.get("zona") and b.get("zona") and a["zona"] != b["zona"]:
        return False
    if a.get("camere") and b.get("camere") and a["camere"] != b["camere"]:
        return False
    pa, pb = a.get("pret"), b.get("pret")
    if pa and pb and abs(pa - pb) / min(pa, pb) * 100 > pret_procent:
        return False
    sa, sb = a.get("suprafata"), b.get("suprafata")
    if sa and sb and abs(sa - sb) > toleranta_mp:
        return False
    ea, eb = a.get("etaj"), b.get("etaj")
    if ea is not None and eb is not None and ea != eb:
        return False

    sim = jaccard(a.get("tokens", []), b.get("tokens", []))
    all_struct = bool(sa and sb and ea is not None and eb is not None and a.get("camere") and b.get("camere"))
    close_price = bool(pa and pb and abs(pa - pb) / min(pa, pb) * 100 <= 3)

    if strict:
        return sim >= prag_text or (all_struct and sim >= 0.3)
    if sim >= prag_text:
        return True
    if all_struct and (sim >= 0.2 or close_price):
        return True
    return bool(sa and sb and sim >= prag_text * 0.7)


def group(listings: list[Listing], **kw: Any) -> list[list[Listing]]:
    """Grupează anunțurile care par același apartament (union-find)."""
    fps = [fingerprint(x) for x in listings]
    parent = list(range(len(listings)))

    def find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for i in range(len(listings)):
        for j in range(i + 1, len(listings)):
            if listings[i].key != listings[j].key and similar(fps[i], fps[j], **kw):
                parent[find(i)] = find(j)

    groups: dict[int, list[Listing]] = {}
    for i, lst in enumerate(listings):
        groups.setdefault(find(i), []).append(lst)
    return list(groups.values())


def pick_canonical(grp: list[Listing]) -> Listing:
    """Cel mai ieftin; la egalitate, proprietarul, apoi cel cu detalii complete."""
    return min(
        grp,
        key=lambda x: (
            x.pret if x.pret is not None else 10**6,
            0 if x.vanzator == "proprietar" else 1,
            0 if x.detalii_ok else 1,
        ),
    )
