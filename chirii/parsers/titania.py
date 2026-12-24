"""Titania Group: agenție (comision).

Linkurile au forma https://www.titania.group/<slug>-cp3591615/ (verificat pe 24.12.2026).
Pagina are și „Te-ar putea interesa” cu alte zone, de aceea sursa are filtru_cuvinte.
"""
from __future__ import annotations

import re

from .base import HtmlParser


class TitaniaParser(HtmlParser):
    SITE = "titania"
    AD_HREF = re.compile(r"titania\.group/[^/?#]+-cp\d+")
    CARD_SELECTOR = None
    DETAIL_SELECTOR = "[class*=description], [class*=descriere], .entry-content"
    ALLOW_EXTERNAL = False
    VERIFICAT = False
