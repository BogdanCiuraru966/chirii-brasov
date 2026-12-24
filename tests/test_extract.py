from datetime import date

import pytest

from chirii.extract import (
    classify_rooms,
    detect_parking,
    detect_seller,
    floor_from_structured,
    has_keyword,
    normalize,
    parse_area,
    parse_floor,
    parse_posted_date,
    parse_price,
    rooms_from_structured,
)


def test_normalize_scoate_diacriticele():
    assert normalize("  Fără  COMISION, Ștefan Țară  ") == "fara comision, stefan tara"
    assert normalize("Garsonieră în Brașov") == "garsoniera in brasov"


@pytest.mark.parametrize("text,expected", [
    ("Chirie 450 €", 450),
    ("450 EUR/lună", 450),
    ("€ 430", 430),
    ("Preț: 1.200 euro", 1200),
    ("1 200 €", 1200),
    ("etaj 3 450 €", 450),        # nu 3450
    ("2.250 lei pe lună", 450),   # conversie cu curs 5
    ("450,00 €", 450),
    ("fără preț", None),
    ("Telefon 0722 123 456", None),
])
def test_parse_price(text, expected):
    assert parse_price(text, curs_eur_ron=5.0) == expected


@pytest.mark.parametrize("title,text,expected", [
    ("Apartament 2 camere Avantgarden", "", "2-camere"),
    ("Garsonieră modernă", "", "garsoniera"),
    ("Studio nou", "", "studio"),
    ("Apartament de închiriat", "Închiriez apartament cu două camere, decomandat", "2-camere"),
    ("Apartament 3 camere", "aproape de o garsonieră", "3-camere"),   # titlul are prioritate
    ("Închiriez", "apartament 2 cam, etaj 2. Mai am și o garsonieră", "2-camere"),  # prima mențiune
    ("Apartament 1 cameră", "", "garsoniera"),
    ("Spațiu", "fără detalii", "necunoscut"),
])
def test_classify_rooms(title, text, expected):
    assert classify_rooms(title, text) == expected


def test_rooms_and_floor_structured():
    assert rooms_from_structured("TWO") == "2-camere"
    assert rooms_from_structured(1) == "garsoniera"
    assert rooms_from_structured(None) is None
    assert floor_from_structured("GROUND") == 0
    assert floor_from_structured("THIRD") == 3
    assert floor_from_structured("floor_4") == 4
    assert floor_from_structured("2") == 2


@pytest.mark.parametrize("text,expected", [
    ("Suprafață utilă: 52 mp", 52.0),
    ("apartament de 48,5 m2", 48.5),
    ("38 m² utili", 38.0),
    ("la 5 minute de centru", None),
])
def test_parse_area(text, expected):
    assert parse_area(text) == expected


@pytest.mark.parametrize("text,expected", [
    ("situat la etajul 3 din 4", 3),
    ("Et. 2/4", 2),
    ("apartament la parter", 0),
    ("demisol luminos", -1),
    ("bloc nou", None),
])
def test_parse_floor(text, expected):
    assert parse_floor(text) == expected


@pytest.mark.parametrize("text,expected", [
    ("Loc de parcare subteran inclus", ("da", "")),
    ("Garaj disponibil", ("da", "")),
    ("Parcare 50 lei/lună în plus", ("da", "contra cost")),
    ("Fără loc de parcare", ("nu", "")),
    ("Apartamentul nu are parcare proprie", ("nu", "")),
    ("Parcare pe stradă, gratuită", ("strada", "")),
    ("Parcare publică în zonă și loc de parcare în curte", ("da", "")),
    ("Bloc nou, centrală proprie", ("nementionat", "")),
    ("Avem parcare.", ("da", "")),
    ("Garsonieră, parcare în curte 340 EUR", ("da", "")),   # prețul chiriei nu e cost de parcare
    ("Loc de parcare + 30 eur", ("da", "contra cost")),
])
def test_detect_parking(text, expected):
    assert detect_parking(text) == expected


@pytest.mark.parametrize("text,expected", [
    # Cazul clasic în care vechiul cod greșea: cuvântul „agenții” apare, dar e proprietar.
    ("Închiriez apartamentul meu. Rog agențiile să nu sune!", ("proprietar", "0", "mare")),
    ("Persoană fizică, direct de la proprietar.", ("proprietar", "0", "mare")),
    ("Comision 50% din prima chirie + TVA. Agenția noastră vă stă la dispoziție.", ("agentie", "da", "mare")),
    ("Comision 0% pentru chiriaș. Consultant imobiliar: Ana. ID ofertă 12345", ("agentie", "0", "mare")),
    ("Fără comision!", ("necunoscut", "0", "mica")),
    ("Apartament frumos, luminos", ("necunoscut", "necunoscut", "mica")),
])
def test_detect_seller_text(text, expected):
    assert detect_seller(text) == expected


def test_detect_seller_structured_wins():
    assert detect_seller("comision 50%", structured="proprietar") == ("proprietar", "da", "mare")
    assert detect_seller("proprietar", structured="agentie") == ("agentie", "necunoscut", "mare")
    assert detect_seller("text", source_default="agentie")[0] == "agentie"


def test_has_keyword_termen_intreg():
    assert has_keyword("apartament in avantgarden 3", ("avantgarden",)) == "avantgarden"
    assert has_keyword("bloc ag3 nou", ("ag3",)) == "ag3"
    assert has_keyword("tag3 brasov", ("ag3",)) is None


@pytest.mark.parametrize("text,expected", [
    # sume care NU sunt chiria
    ("Garanție 900 €. Chirie 450 €", 450),
    ("Comision 50% din valoarea chiriei 225 €, apartament 450 €/lună", 450),
    ("Comision 225 €, 450 €", 450),
    ("Chirie 450 € + întreținere 80 €", 450),
    ("Loc de parcare 50 €/lună, chirie 400 €", 400),
    ("Avans 900 €", None),
    ("de la 350 €", None),                       # preț minim pentru mai multe unități
    ("Alte costuri lunare (nu chiria): 80 €", None),
    # sume care SUNT chiria, deși au cuvinte „periculoase” în față
    ("Garsonieră Coresi, parcare în curte 340 EUR", 340),
    ("Garsonieră de la proprietar 340 €", 340),
    ("Etaj 1 ¦ 450 €", 450),                     # elemente separate în card: nu „1 450”
])
def test_parse_price_context(text, expected):
    assert parse_price(text) == expected


def test_parse_price_doar_etichetat():
    assert parse_price("Anunțuri similare: 300 €", doar_etichetat=True) is None
    assert parse_price("Preț: 450 €. Similare: 300 €", doar_etichetat=True) == 450


@pytest.mark.parametrize("text,expected", [
    ("Publicat la 03.12.2026", date(2026, 12, 3)),
    ("Adăugat ieri", date(2026, 12, 20)),
    ("Publicat azi la 10:15", date(2026, 12, 21)),
    ("postat 15 noiembrie", date(2026, 11, 15)),
    ("Reactualizat acum 3 zile", date(2026, 12, 18)),
    ("Data publicării: 28 decembrie", date(2025, 12, 28)),   # fără an și în viitor => anul trecut
    ("fără dată", None),
])
def test_parse_posted_date(text, expected):
    assert parse_posted_date(text, date(2026, 12, 21)) == expected
