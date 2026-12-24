"""Blitz Imobiliare: agenție (comision).

Linkurile au forma https://www.blitz.ro/brasov/<slug>-blitz213398ai (verificat pe 24.12.2026).
"""
from __future__ import annotations

import re

from .base import HtmlParser


class BlitzParser(HtmlParser):
    SITE = "blitz"
    AD_HREF = re.compile(r"blitz\.ro/[^?#]+-blitz\d+")
    CARD_SELECTOR = None
    DETAIL_SELECTOR = "[class*=description], [class*=descriere]"
    ALLOW_EXTERNAL = False
    VERIFICAT = False
