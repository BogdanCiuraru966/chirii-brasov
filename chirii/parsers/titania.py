"""Titania Group: agenție (comision).

SELECTORI NEVERIFICAȚI pe HTML real: se confirmă cu tests/fixtures/titania_lista.html
și titania_anunt.html (vezi README, secțiunea „Parsere”). Până atunci, dacă AD_HREF
nu se potrivește, parserul încearcă automat detecția fără regex și te avertizează.
"""
from __future__ import annotations

import re

from .base import HtmlParser


class TitaniaParser(HtmlParser):
    SITE = "titania"
    AD_HREF = re.compile(r"titania\.group/(?:proprietate|oferta|property|anunt)/")
    CARD_SELECTOR = None
    DETAIL_SELECTOR = "[class*=description], [class*=descriere], .entry-content"
    ALLOW_EXTERNAL = False
    VERIFICAT = False
