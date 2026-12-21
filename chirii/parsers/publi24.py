"""Publi24.ro: anunțurile au forma /anunturi/.../anunt/<slug>/<id>.html.

SELECTORI NEVERIFICAȚI pe HTML real: se confirmă cu tests/fixtures/publi24_lista.html
și publi24_anunt.html (vezi README, secțiunea „Parsere”). Până atunci, dacă AD_HREF
nu se potrivește, parserul încearcă automat detecția fără regex și te avertizează.
"""
from __future__ import annotations

import re

from .base import HtmlParser


class Publi24Parser(HtmlParser):
    SITE = "publi24"
    AD_HREF = re.compile(r"publi24\.ro/anunturi/.+/anunt/.+\.html")
    CARD_SELECTOR = None
    DETAIL_SELECTOR = "[itemprop=description], .article-description, [class*=description]"
    ALLOW_EXTERNAL = False
    VERIFICAT = False
