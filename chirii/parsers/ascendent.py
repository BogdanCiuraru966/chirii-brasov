"""Ascendent Imobiliare: agenție (comision).

Site-ul n-a putut fi citit pentru verificare; se folosește detecția automată a cardurilor.
"""
from __future__ import annotations

from .base import HtmlParser


class AscendentParser(HtmlParser):
    SITE = "ascendent"
    AD_HREF = None
    CARD_SELECTOR = None
    DETAIL_SELECTOR = "[class*=description], [class*=descriere]"
    ALLOW_EXTERNAL = False
    VERIFICAT = False
