"""Imoradar24: agregator (preia anunțuri și de pe portaluri cu protecție anti-bot).

Anunțurile au forma https://www.imoradar24.ro/oferta/<slug>-<id> (văzut în alertele reale).
Cardurile conțin și linkuri spre portalul original; nu le luăm în considerare, altfel
un card are două anunțuri „diferite” și detecția cardului eșuează.
"""
from __future__ import annotations

import re

from .base import HtmlParser


class Imoradar24Parser(HtmlParser):
    SITE = "imoradar24"
    AD_HREF = re.compile(r"imoradar24\.ro/oferta/[^?#]+-\d+")
    CARD_SELECTOR = None
    DETAIL_SELECTOR = ".description, [class*=descriere], [class*=description]"
    ALLOW_EXTERNAL = False
    VERIFICAT = False
