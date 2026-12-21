"""Romimo.ro: anunțuri de la persoane fizice și agenții.

SELECTORI NEVERIFICAȚI pe HTML real: se confirmă cu tests/fixtures/romimo_lista.html
și romimo_anunt.html (vezi README, secțiunea „Parsere”). Până atunci, dacă AD_HREF
nu se potrivește, parserul încearcă automat detecția fără regex și te avertizează.
"""
from __future__ import annotations

import re

from .base import HtmlParser


class RomimoParser(HtmlParser):
    SITE = "romimo"
    AD_HREF = re.compile(r"romimo\.ro/.+(?:\.html|/anunt/)")
    CARD_SELECTOR = None
    DETAIL_SELECTOR = "[class*=description], [itemprop=description], #description"
    ALLOW_EXTERNAL = False
    VERIFICAT = False
