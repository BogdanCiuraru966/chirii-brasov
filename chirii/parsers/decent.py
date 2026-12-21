"""Decent Imobiliare: agenție. Sursa e dezactivată în config până primește URL-ul listei.

SELECTORI NEVERIFICAȚI pe HTML real: se confirmă cu tests/fixtures/decent_lista.html
și decent_anunt.html (vezi README, secțiunea „Parsere”). Până atunci, dacă AD_HREF
nu se potrivește, parserul încearcă automat detecția fără regex și te avertizează.
"""
from __future__ import annotations

from .base import HtmlParser


class DecentParser(HtmlParser):
    SITE = "decent"
    AD_HREF = None
    CARD_SELECTOR = None
    DETAIL_SELECTOR = "[class*=description], [class*=descriere]"
    ALLOW_EXTERNAL = False
    VERIFICAT = False
