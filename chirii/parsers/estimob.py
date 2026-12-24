"""Estimob: agenție (comision).

Linkurile au forma https://www.estimob.ro/<slug>-3710; paginare /pagina-2 (verificat pe
24.12.2026). Multe oferte sunt marcate „Oferta indisponibila” și sunt excluse din config.
"""
from __future__ import annotations

import re

from .base import HtmlParser


class EstimobParser(HtmlParser):
    SITE = "estimob"
    AD_HREF = re.compile(r"estimob\.ro/[^/?#]+-\d{3,}$")
    CARD_SELECTOR = None
    DETAIL_SELECTOR = "[class*=description], [class*=descriere]"
    ALLOW_EXTERNAL = False
    VERIFICAT = False
