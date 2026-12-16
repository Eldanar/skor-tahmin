"""Desteklenen ligler (football-data.co.uk kodları)."""

LEAGUES = {
    "T1": "Türkiye Süper Lig",
    "E0": "İngiltere Premier League",
    "SP1": "İspanya La Liga",
    "D1": "Almanya Bundesliga",
    "I1": "İtalya Serie A",
    "F1": "Fransa Ligue 1",
    "N1": "Hollanda Eredivisie",
    "P1": "Portekiz Liga Portugal",
}

ALIASES = {
    "tr": "T1", "turkiye": "T1", "superlig": "T1",
    "en": "E0", "eng": "E0", "premier": "E0", "pl": "E0",
    "es": "SP1", "laliga": "SP1",
    "de": "D1", "bundesliga": "D1",
    "it": "I1", "seriea": "I1",
    "fr": "F1", "ligue1": "F1",
    "nl": "N1", "eredivisie": "N1",
    "pt": "P1", "portugal": "P1",
}


def resolve(code: str) -> str:
    c = code.strip()
    if c.upper() in LEAGUES:
        return c.upper()
    key = c.lower().replace(" ", "").replace("ü", "u").replace("ç", "c")
    if key in ALIASES:
        return ALIASES[key]
    raise ValueError(f"Bilinmeyen lig: {code}. Seçenekler: {', '.join(LEAGUES)}")


def season_codes(end_year: int, n: int) -> list[str]:
    """end_year=2027 -> ['2324','2425','2526','2627'] (n=4)."""
    out = []
    for y in range(end_year - n + 1, end_year + 1):
        out.append(f"{(y - 1) % 100:02d}{y % 100:02d}")
    return out


def current_season_end_year(today=None) -> int:
    import datetime as dt
    today = today or dt.date.today()
    return today.year + 1 if today.month >= 7 else today.year
