"""Mesajlarda gösterilecek takım adları (veri kaynaklarının kısaltmaları yerine)."""
from __future__ import annotations

from functools import lru_cache

# football-data (Süper Lig) adı -> Türkçe ad
TR = {
    "Ad. Demirspor": "Adana Demirspor", "Alanyaspor": "Alanyaspor", "Amedspor": "Amedspor",
    "Ankaragucu": "Ankaragücü", "Antalyaspor": "Antalyaspor", "Besiktas": "Beşiktaş",
    "Bodrumspor": "Bodrumspor", "Buyuksehyr": "Başakşehir", "Corum": "Çorum FK",
    "Erzurumspor": "Erzurumspor", "Eyupspor": "Eyüpspor", "Fenerbahce": "Fenerbahçe",
    "Galatasaray": "Galatasaray", "Gaziantep": "Gaziantep FK", "Genclerbirligi": "Gençlerbirliği",
    "Goztep": "Göztepe", "Hatayspor": "Hatayspor", "Istanbulspor": "İstanbulspor",
    "Karagumruk": "Fatih Karagümrük", "Kasimpasa": "Kasımpaşa", "Kayserispor": "Kayserispor",
    "Kocaelispor": "Kocaelispor", "Konyaspor": "Konyaspor", "Pendikspor": "Pendikspor",
    "Rizespor": "Çaykur Rizespor", "Samsunspor": "Samsunspor", "Sivasspor": "Sivasspor",
    "Trabzonspor": "Trabzonspor", "Giresunspor": "Giresunspor", "Umraniyespor": "Ümraniyespor",
    "Bandirmaspor": "Bandırmaspor", "Sakaryaspor": "Sakaryaspor", "Manisa FK": "Manisa FK",
}

# ESPN adı -> daha alışılmış/kısa ad
ESPN_OVERRIDES = {
    "Internazionale": "Inter", "Ajax Amsterdam": "Ajax", "Feyenoord Rotterdam": "Feyenoord",
    "Deportivo": "Deportivo La Coruña", "Bayern Munich": "Bayern Münih", "FC Cologne": "Köln",
    "Brighton & Hove Albion": "Brighton", "AFC Bournemouth": "Bournemouth",
    "Tottenham Hotspur": "Tottenham", "Wolverhampton Wanderers": "Wolverhampton",
    "West Ham United": "West Ham", "Newcastle United": "Newcastle", "Leeds United": "Leeds",
    "Paris Saint-Germain": "PSG", "1. FC Union Berlin": "Union Berlin", "SC Paderborn 07": "Paderborn",
    "Vitória de Guimaraes": "Vitória Guimarães", "C.D. Nacional": "Nacional",
    "Athletic Club": "Athletic Bilbao", "Atlético Madrid": "Atlético Madrid",
}


@lru_cache(maxsize=1)
def _fd_to_espn() -> dict:
    from .espn import load_names
    out = {}
    for div, m in load_names().items():
        for espn_name, fd in m.items():
            out[(div, fd)] = espn_name
    return out


def display(div: str | None, fd_name: str | None, espn_name: str | None = None) -> str:
    """Gösterilecek ad. div: lig kodu (biliniyorsa), fd_name: football-data adı."""
    if fd_name and (div == "T1" or (div is None and fd_name in TR)) and fd_name in TR:
        return TR[fd_name]
    if espn_name is None and div and fd_name:
        espn_name = _fd_to_espn().get((div, fd_name))
    if espn_name:
        return ESPN_OVERRIDES.get(espn_name, espn_name)
    return fd_name or "?"
