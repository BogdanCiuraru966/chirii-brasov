"""Estimob: agenție (comision).

SELECTORI NEVERIFICAȚI pe HTML real: se confirmă cu tests/fixtures/estimob_lista.html
și estimob_anunt.html (vezi README, secțiunea „Parsere”). Până atunci, dacă AD_HREF
nu se potrivește, parserul încearcă automat detecția fără regex și te avertizează.
"""
from __future__ import annotations

import re

from .base import HtmlParser


class EstimobParser(HtmlParser):
    SITE = "estimob"
    AD_HREF = re.compile(r"estimob\.ro/[^?#]*\d{4,}")
    CARD_SELECTOR = None
    DETAIL_SELECTOR = "[class*=description], [class*=descriere]"
    ALLOW_EXTERNAL = False
    VERIFICAT = False
