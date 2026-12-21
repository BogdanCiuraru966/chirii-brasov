"""Rentola.ro: agregator de închirieri; pagina de oraș acoperă tot Brașovul,
de aceea sursa are filtru_cuvinte = true în config.

SELECTORI NEVERIFICAȚI pe HTML real: se confirmă cu tests/fixtures/rentola_lista.html
și rentola_anunt.html (vezi README, secțiunea „Parsere”). Până atunci, dacă AD_HREF
nu se potrivește, parserul încearcă automat detecția fără regex și te avertizează.
"""
from __future__ import annotations

import re

from .base import HtmlParser


class RentolaParser(HtmlParser):
    SITE = "rentola"
    AD_HREF = re.compile(r"rentola\.ro/(?:listings|anunt|inchiriere|property)/")
    CARD_SELECTOR = None
    DETAIL_SELECTOR = "[class*=description], [data-testid*=description]"
    ALLOW_EXTERNAL = False
    VERIFICAT = False
