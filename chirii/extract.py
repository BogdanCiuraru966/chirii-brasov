"""Extragerea informațiilor din text: preț, camere, suprafață, etaj, parcare, vânzător.

Toate funcțiile lucrează pe text normalizat (litere mici, fără diacritice), ca
„Fără comision”, „fara comision” și „FĂRĂ COMISION” să fie același lucru.
Când un parser are câmpuri structurate (de ex. JSON-ul Storia), acelea au
prioritate; textul e doar plasa de siguranță.
"""
from __future__ import annotations

import re
import unicodedata
from datetime import date, timedelta

_DIACRITICE = str.maketrans({
    "ă": "a", "â": "a", "î": "i", "ș": "s", "ş": "s", "ț": "t", "ţ": "t",
    "Ă": "a", "Â": "a", "Î": "i", "Ș": "s", "Ş": "s", "Ț": "t", "Ţ": "t",
})


def normalize(text: str) -> str:
    """Litere mici, fără diacritice, spații comprimate. Păstrează cifre, €, ², %, /."""
    if not text:
        return ""
    t = text.translate(_DIACRITICE).lower()
    t = unicodedata.normalize("NFKD", t)
    t = "".join(c for c in t if not unicodedata.combining(c))
    t = t.replace("\u00a0", " ").replace("\u202f", " ")
    return re.sub(r"\s+", " ", t).strip()


def _kw_regex(keyword: str) -> re.Pattern[str]:
    return re.compile(r"(?<![a-z0-9])" + re.escape(keyword) + r"(?![a-z0-9])")


def has_keyword(text_norm: str, keywords: tuple[str, ...] | list[str]) -> str | None:
    """Întoarce primul cuvânt-cheie găsit ca termen întreg (nu ca bucată de cuvânt)."""
    for k in keywords:
        if k and _kw_regex(k).search(text_norm):
            return k
    return None


# ---------------------------------------------------------------- preț

_NUM = r"(\d{1,3}(?:[.\s]\d{3})+|\d+)(?:,\d{1,2})?"
_PRICE_EUR = re.compile(_NUM + r"\s*(?:€|eur\b|euro\b|euri\b)|(?:€|eur\b|euro\b)\s*" + _NUM)
_PRICE_RON = re.compile(_NUM + r"\s*(?:lei\b|ron\b)")


def _to_int(raw: str) -> int:
    """'1.200' -> 1200, '1 200' -> 1200, dar '3 450' -> 450 (era etajul 3, nu 3450 EUR)."""
    if re.search(r"\s", raw):
        full = int(re.sub(r"\D", "", raw))
        if full > 3000:
            return int(re.split(r"\s", raw)[-1].replace(".", ""))
        return full
    return int(re.sub(r"\D", "", raw))


# Cuvântul-cheie cel mai apropiat de sumă (în urmă, max ~40 caractere) decide ce e suma.
# Variantele „negative” lungi stau primele, ca „din valoarea chiriei” să nu fie citit ca „chirie”.
_PRICE_CTX = re.compile(
    r"(?P<neg>(?:alte\s+)?costuri\s+lunare|suplimentar\w*|\(nu\s+chiria\)|din\s+(?:valoarea\s+)?chiri\w*"
    r"|o\s+chirie|\d\s+chirii|garantie|garantia|depozit|avans|caution|comision\w*|intretinere\w*|utilitati"
    r"|cheltuieli|administrare|reducere|discount|taxa|pret\s+vechi|vanzare|cumparare)"
    r"|(?P<park>parcare|parcarea|garaj|boxa)"     # doar sume mici: „parcare 50 €”, nu „parcare în curte, 340 €”
    r"|(?P<from>de\s+la\s*$)"                       # „de la 350 €” (preț minim), nu „de la proprietar, 340 €”
    r"|(?P<pos>pret\w*|chiri\w*|lunar\w*|pe\s+luna|cost\s+lunar)"
)
_PRICE_BAD_SUFFIX = re.compile(r"^\s*(?:/|pe\s+)\s*(?:mp|m2|m²|metru|zi|noapte|saptamana|an)\b")

CHIRIE, NEUTRU, EXCLUS = "chirie", "neutru", "exclus"


def price_candidates(text: str, curs_eur_ron: float = 5.0, lo: int = 50, hi: int = 5000) -> list[tuple[int, str]]:
    """Toate sumele plauzibile, în ordinea apariției, cu felul lor: chirie / neutru / exclus.

    „Garanție 900 €”, „comision 225 €”, „întreținere 80 €”, „12 €/mp” sau „de la 350 €”
    sunt marcate `exclus`, ca să nu fie luate drept chirie.
    """
    t = normalize(text)
    amounts: list[tuple[int, int, int]] = []  # (start, end, valoare EUR)
    for pat, ron in ((_PRICE_EUR, False), (_PRICE_RON, True)):
        for m in pat.finditer(t):
            raw = m.group(1) if ron else (m.group(1) or m.group(2))
            val = _to_int(raw)
            amounts.append((m.start(), m.end(), round(val / curs_eur_ron) if ron else val))
    amounts.sort()

    out: list[tuple[int, str]] = []
    prev_end = 0
    for start, end, val in amounts:
        # Contextul începe după suma anterioară: „comision 225 €, chirie 450 €” nu se amestecă.
        window = t[max(prev_end, start - 40):start]
        prev_end = end
        if not lo <= val <= hi:
            continue
        if _PRICE_BAD_SUFFIX.match(t[end:end + 15]):
            kind = EXCLUS
        else:
            ctx = list(_PRICE_CTX.finditer(window))
            last = ctx[-1] if ctx else None
            if last is None:
                kind = NEUTRU
            elif last.group("pos"):
                kind = CHIRIE
            elif last.group("park"):
                kind = EXCLUS if val < 120 else NEUTRU
            else:
                kind = EXCLUS
        out.append((val, kind))
    return out


def parse_price(text: str, curs_eur_ron: float = 5.0, lo: int = 50, hi: int = 5000,
                doar_etichetat: bool = False) -> int | None:
    """Chiria lunară în EUR: prima sumă etichetată ca preț/chirie, altfel prima sumă neutră.

    `doar_etichetat=True` (folosit pe pagina anunțului, unde pot apărea și prețurile
    anunțurilor similare) acceptă doar sume precedate de „preț” / „chirie”.
    """
    cands = price_candidates(text, curs_eur_ron, lo, hi)
    for v, k in cands:
        if k == CHIRIE:
            return v
    if doar_etichetat:
        return None
    for v, k in cands:
        if k == NEUTRU:
            return v
    return None


# ---------------------------------------------------------------- data publicării

_LUNI = {
    "ianuarie": 1, "februarie": 2, "martie": 3, "aprilie": 4, "mai": 5, "iunie": 6, "iulie": 7,
    "august": 8, "septembrie": 9, "octombrie": 10, "noiembrie": 11, "decembrie": 12,
    "ian": 1, "feb": 2, "mar": 3, "apr": 4, "iun": 6, "iul": 7, "aug": 8, "sep": 9, "sept": 9,
    "oct": 10, "nov": 11, "dec": 12,
}
_DATE_LABEL = re.compile(
    r"(?:publicat|adaugat|postat|data\s+publicarii|data\s+adaugarii|actualizat|reactualizat)\w*\s*(?:la|pe|in|:)?\s*"
    r"(?:(?P<rel>azi|astazi|ieri)|acum\s+(?P<n>\d{1,3})\s+(?P<unit>zile|zi|saptamani|saptamana|luni|luna|ore|ora|minute)"
    r"|(?P<d>\d{1,2})[./-](?P<m>\d{1,2})[./-](?P<y>\d{2,4})"
    r"|(?P<d2>\d{1,2})\s+(?P<mn>[a-z]{3,10})\.?(?:\s+(?P<y2>\d{4}))?)"
)


def parse_date_value(value: object) -> date | None:
    """'2026-12-03', '2026-12-03 10:00:00', '2026-12-03T10:00:00+02:00' -> date."""
    if not value:
        return None
    m = re.match(r"(\d{4})-(\d{2})-(\d{2})", str(value).strip())
    if not m:
        return None
    try:
        return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    except ValueError:
        return None


def parse_posted_date(text: str, today: date) -> date | None:
    """Data publicării din text („Publicat azi”, „Adăugat la 03.12.2026”, „acum 5 zile”)."""
    m = _DATE_LABEL.search(normalize(text))
    if not m:
        return None
    try:
        if m.group("rel"):
            return today if m.group("rel") in ("azi", "astazi") else today - timedelta(days=1)
        if m.group("n"):
            n, unit = int(m.group("n")), m.group("unit")
            days = n if unit.startswith("zi") else n * 7 if unit.startswith("sapt") else n * 30 if unit.startswith("lun") else 0
            return today - timedelta(days=days)
        if m.group("d"):
            y = int(m.group("y"))
            return date(y + 2000 if y < 100 else y, int(m.group("m")), int(m.group("d")))
        month = _LUNI.get(m.group("mn") or "")
        if month:
            y = int(m.group("y2")) if m.group("y2") else today.year
            d = date(y, month, int(m.group("d2")))
            return d.replace(year=y - 1) if d > today and not m.group("y2") else d
    except ValueError:
        return None
    return None


_LOOSE_DATE = re.compile(
    r"\b(?P<rel>azi|astazi|ieri)\b|\b(?P<d>\d{1,2})[./](?P<m>\d{1,2})[./](?P<y>\d{4})\b"
    r"|\b(?P<d2>\d{1,2})\s+(?P<mn>ianuarie|februarie|martie|aprilie|mai|iunie|iulie|august|septembrie|octombrie"
    r"|noiembrie|decembrie)(?:\s+(?P<y2>\d{4}))?\b"
)


def parse_loose_date(text: str, today: date) -> date | None:
    """Ca parse_posted_date, dar acceptă și o dată fără etichetă („Brasov - 30 noiembrie 2026”)."""
    d = parse_posted_date(text, today)
    if d:
        return d
    m = _LOOSE_DATE.search(normalize(text))
    if not m:
        return None
    try:
        if m.group("rel"):
            return today if m.group("rel") != "ieri" else today - timedelta(days=1)
        if m.group("d"):
            return date(int(m.group("y")), int(m.group("m")), int(m.group("d")))
        y = int(m.group("y2")) if m.group("y2") else today.year
        d = date(y, _LUNI[m.group("mn")], int(m.group("d2")))
        return d.replace(year=y - 1) if d > today and not m.group("y2") else d
    except ValueError:
        return None


# ---------------------------------------------------------------- camere

_ROOM_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("garsoniera", re.compile(r"garsonier")),
    ("studio", re.compile(r"\bstudio\b")),
    ("garsoniera", re.compile(r"\b(?:1|o|una)\s*camer[ae]\b")),
    ("2-camere", re.compile(r"\b2\s*(?:camere|cam\b)|\bdoua\s+camere|\bbicamera")),
    ("3-camere", re.compile(r"\b3\s*(?:camere|cam\b)|\btrei\s+camere")),
    ("4-camere", re.compile(r"\b[4-9]\s*(?:camere|cam\b)|\bpatru\s+camere")),
]

_STRUCT_ROOMS = {
    "1": "garsoniera", "one": "garsoniera",
    "2": "2-camere", "two": "2-camere",
    "3": "3-camere", "three": "3-camere",
    "4": "4-camere", "four": "4-camere", "five": "4-camere", "more": "4-camere",
}


def rooms_from_structured(value: object) -> str | None:
    if value is None:
        return None
    return _STRUCT_ROOMS.get(str(value).strip().lower())


def classify_rooms(titlu: str, text: str = "") -> str:
    """Titlul are prioritate; în text contează prima mențiune, nu oricare."""
    for src in (normalize(titlu), normalize(text)):
        if not src:
            continue
        best: tuple[int, str] | None = None
        for label, pat in _ROOM_PATTERNS:
            m = pat.search(src)
            if m and (best is None or m.start() < best[0]):
                best = (m.start(), label)
        if best:
            return best[1]
    return "necunoscut"


# ---------------------------------------------------------------- suprafață, etaj

_AREA = re.compile(r"(\d{2,3}(?:[.,]\d{1,2})?)\s*(?:mp\b|m2\b|m²|m\.p\.|metri patrati)")
_AREA_LABEL = re.compile(r"suprafata(?:\s+utila)?\s*:?\s*(\d{2,3}(?:[.,]\d{1,2})?)")


def parse_area(text: str) -> float | None:
    t = normalize(text)
    for pat in (_AREA_LABEL, _AREA):
        for m in pat.finditer(t):
            val = float(m.group(1).replace(",", "."))
            if 12 <= val <= 250:
                return val
    return None


_FLOOR_WORDS = {
    "ground": 0, "parter": 0, "floor_0": 0, "cellar": -1, "demisol": -1,
    "first": 1, "second": 2, "third": 3, "fourth": 4, "fifth": 5, "sixth": 6,
    "seventh": 7, "eighth": 8, "ninth": 9, "tenth": 10, "higher_10": 11, "floor_higher_10": 11,
}
_FLOOR = re.compile(r"\b(?:etaj(?:ul)?|et\.?)\s*:?\s*(\d{1,2})\b")


def floor_from_structured(value: object) -> int | None:
    if value is None:
        return None
    s = str(value).strip().lower()
    if s.lstrip("-").isdigit():
        return int(s)
    s = s.replace("floor_", "") if s.startswith("floor_") and s[6:].isdigit() else s
    if s.isdigit():
        return int(s)
    return _FLOOR_WORDS.get(s)


def parse_floor(text: str) -> int | None:
    t = normalize(text)
    m = _FLOOR.search(t)
    candidates: list[tuple[int, int]] = []
    if m:
        candidates.append((m.start(), int(m.group(1))))
    for word, val in (("parter", 0), ("demisol", -1)):
        mm = re.search(rf"\b{word}\b", t)
        if mm:
            candidates.append((mm.start(), val))
    if not candidates:
        return None
    return min(candidates)[1]


# ---------------------------------------------------------------- parcare

_PARK_NO = re.compile(
    r"fara\s+(?:loc\s+de\s+)?parcare|nu\s+(?:are|dispune\s+de|include|ofera|beneficiaza\s+de)\s+(?:loc\s+de\s+)?parcare"
    r"|nu\s+exista\s+(?:loc\s+de\s+)?parcare|parcare(?:a)?\s+nu\s+(?:este|e)\s+(?:inclusa|disponibila)"
)
_PARK_STREET = re.compile(r"parcare\s+(?:pe\s+strada|publica|la\s+strada|in\s+zona|libera\s+pe\s+strada)")
_PARK_SPECIFIC = re.compile(
    r"loc(?:ul)?\s+de\s+parcare|parcare\s+(?:subterana|privata|proprie|inclusa|asigurata|dedicata|in\s+curte|acoperita|"
    r"exterioara|in\s+subteran|la\s+subsol|in\s+parcarea\s+blocului)|\bgaraj\b|\bparking\b"
)
_PARK_GENERIC = re.compile(r"\bparcar[ei]\b|\bparcarea\b")
_PARK_COST = re.compile(
    r"(?:parcare|garaj)[^.;]{0,40}?(?:contra\s+cost|cost\s+suplimentar|se\s+plateste|separat|\+\s*\d+\s*(?:eur|€|lei)"
    r"|\d+\s*(?:eur|€|lei)\s*(?:/\s*luna|pe\s+luna|lunar))"
)


def detect_parking(text: str) -> tuple[str, str]:
    """('da'|'nu'|'strada'|'nementionat', detaliu).

    Ordinea contează: o negație explicită bate tot, un loc propriu bate „parcare pe
    stradă”, iar „parcare” simplu (fără alte precizări) e tratat ca „da”.
    """
    t = normalize(text)
    if _PARK_NO.search(t):
        return "nu", ""
    cost = "contra cost" if _PARK_COST.search(t) else ""
    if _PARK_SPECIFIC.search(t):
        return "da", cost
    if _PARK_STREET.search(t):
        return "strada", ""
    if _PARK_GENERIC.search(t):
        return "da", cost
    return "nementionat", ""


# ---------------------------------------------------------------- vânzător / comision

_ANTI_AGENCY = re.compile(
    r"(?:fara|nu)\s+(?:colaborez\s+cu\s+)?agent(?:ii|ie|iile|i)\b[^.;]{0,30}"
    r"|agentii(?:le)?\s+(?:sa\s+nu|nu|va\s+rog\s+sa\s+nu|sa\s+se\s+abtina|ma\s+scuzati|exclus)[^.;]{0,30}"
    r"|exclus\s+agentii|rog\s+agentiile[^.;]{0,30}"
)
_COMM_ZERO = re.compile(
    r"comision\s*(?:de\s*)?(?:0|zero)\b\s*%?|\b0\s*%?\s*comision|fara\s+comision|scutit\s+de\s+comision"
    r"|nu\s+se\s+(?:percepe|plateste|aplica)\s+comision|comision\s+0\s*%"
)
_COMM_YES = re.compile(
    r"comision(?:ul)?\s*(?:agentiei\s*)?(?:de\s*)?:?\s*(?:\d{1,3}\s*%|\d{2,4}\s*(?:eur|€)|jumatate|o\s+chirie|50)"
    r"|se\s+percepe\s+comision|comisionul\s+agentiei|comision\s+(?:standard|unic)"
)
_OWNER_SIGNALS = [
    (re.compile(r"persoana\s+fizica"), 3),
    (re.compile(r"direct\s+de\s+la\s+proprietar"), 3),
    (re.compile(r"sunt\s+(?:chiar\s+)?proprietarul|eu\s+sunt\s+proprietar"), 3),
    (re.compile(r"(?:de\s+la|inchiriez\s+ca)\s+proprietar"), 2),
    (re.compile(r"\bproprietar\b"), 1),
    (re.compile(r"\bparticular\b"), 2),
]
_AGENCY_SIGNALS = [
    (re.compile(r"agentia?\s+(?:noastra|imobiliara)|agentie\s+imobiliara|\bagentia\b"), 3),
    (re.compile(r"(?:consultant|agent|broker)\s+imobiliar"), 3),
    (re.compile(r"contract\s+de\s+(?:intermediere|reprezentare)"), 3),
    (re.compile(r"\b(?:id|cod)\s+(?:oferta|intern|proprietate|anunt)\b|\bref(?:erinta)?\s*:?\s*[a-z]{0,3}\d{3,}"), 2),
    (re.compile(r"\bexclusivitate\b|\bin\s+exclusivitate\b"), 2),
    (re.compile(r"\bs\.?r\.?l\.?\b"), 2),
    (re.compile(r"\bimobiliare\b"), 1),
    (re.compile(r"\bcomision\b"), 1),
]


def detect_seller(text: str, structured: str | None = None, source_default: str | None = None) -> tuple[str, str, str]:
    """Întoarce (vanzator, comision, incredere).

    vanzator: proprietar / agentie / necunoscut
    comision: 0 / da / necunoscut
    incredere: mare / medie / mica
    """
    t = normalize(text)

    comision = "necunoscut"
    if _COMM_ZERO.search(t):
        comision = "0"
    elif _COMM_YES.search(t):
        comision = "da"

    if structured in ("proprietar", "agentie"):
        if structured == "proprietar" and comision == "necunoscut":
            comision = "0"
        return structured, comision, "mare"
    if source_default in ("proprietar", "agentie"):
        return source_default, comision, "mare"

    owner = agency = 0
    # „Rog agențiile să nu sune” e semn de proprietar, nu de agenție.
    if _ANTI_AGENCY.search(t):
        owner += 3
        t = _ANTI_AGENCY.sub(" ", t)
    # „fără comision” nu trebuie numărat ca semn de agenție.
    t_fara_zero = _COMM_ZERO.sub(" ", t)
    for pat, w in _OWNER_SIGNALS:
        if pat.search(t):
            owner += w
    for pat, w in _AGENCY_SIGNALS:
        if pat.search(t_fara_zero):
            agency += w
    if comision == "da":
        agency += 2

    diff = owner - agency
    if diff >= 3:
        vanzator, incredere = "proprietar", "mare"
    elif diff >= 1:
        vanzator, incredere = "proprietar", "medie"
    elif diff <= -3:
        vanzator, incredere = "agentie", "mare"
    elif diff <= -1:
        vanzator, incredere = "agentie", "medie"
    else:
        vanzator, incredere = "necunoscut", "mica"

    if vanzator == "proprietar" and comision == "necunoscut":
        comision = "0"
    return vanzator, comision, incredere
