"""Blitz Imobiliare: agenție (comision).

SELECTORI NEVERIFICAȚI pe HTML real: se confirmă cu tests/fixtures/blitz_lista.html
și blitz_anunt.html (vezi README, secțiunea „Parsere”). Până atunci, dacă AD_HREF
nu se potrivește, parserul încearcă automat detecția fără regex și te avertizează.
"""
from __future__ import annotations

import re

from .base import HtmlParser


class BlitzParser(HtmlParser):
    SITE = "blitz"
    AD_HREF = re.compile(r"blitz\.ro/[^?#]*(?:inchiriere|oferta)[^?#]*\d{3,}")
    CARD_SELECTOR = None
    DETAIL_SELECTOR = "[class*=description], [class*=descriere]"
    ALLOW_EXTERNAL = False
    VERIFICAT = False
