"""Imoradar24: agregator (preia anunțuri și de pe portaluri cu protecție anti-bot).
Cardurile pot trimite spre portalul original; de aceea ALLOW_EXTERNAL = True.
Pentru linkurile spre domenii din `domenii_fara_cereri` nu se descarcă detalii:
se folosește doar textul cardului.

SELECTORI NEVERIFICAȚI pe HTML real: se confirmă cu tests/fixtures/imoradar24_lista.html
și imoradar24_anunt.html (vezi README, secțiunea „Parsere”). Până atunci, dacă AD_HREF
nu se potrivește, parserul încearcă automat detecția fără regex și te avertizează.
"""
from __future__ import annotations

import re

from .base import HtmlParser


class Imoradar24Parser(HtmlParser):
    SITE = "imoradar24"
    AD_HREF = re.compile(r"imoradar24\.ro/(?:anunt/|oferta/|redirect|apartament-|garsoniera-)|(?:storia|olx|imobiliare|publi24|lajumate|romimo|homezz)\.ro/")
    CARD_SELECTOR = None
    DETAIL_SELECTOR = ".description, [class*=descriere], [class*=description]"
    ALLOW_EXTERNAL = True
    VERIFICAT = False
