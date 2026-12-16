"""Veri çekme: football-data.co.uk sonuç + şut + oran CSV'leri ve yaklaşan maçlar."""
from __future__ import annotations

import io
import time
from pathlib import Path

import pandas as pd
import requests

from .leagues import current_season_end_year, season_codes

BASE = "https://www.football-data.co.uk"
CACHE = Path(__file__).resolve().parent.parent / "data"
UA = {"User-Agent": "skor-tahmin/1.0"}

KEEP = ["Div", "Date", "Time", "HomeTeam", "AwayTeam", "FTHG", "FTAG", "FTR",
        "HS", "AS", "HST", "AST",
        "AvgH", "AvgD", "AvgA", "MaxH", "MaxD", "MaxA",
        "AvgCH", "AvgCD", "AvgCA", "Avg>2.5", "Avg<2.5"]


def _download(url: str, path: Path, max_age_h: float | None) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists() and (max_age_h is None or time.time() - path.stat().st_mtime < max_age_h * 3600):
        return path
    r = requests.get(url, headers=UA, timeout=30)
    r.raise_for_status()
    path.write_bytes(r.content)
    return path


def _read_csv(path: Path) -> pd.DataFrame:
    raw = path.read_bytes()
    for enc in ("utf-8-sig", "latin-1"):
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    df = pd.read_csv(io.StringIO(text), on_bad_lines="skip")
    df = df.loc[:, ~df.columns.str.startswith("Unnamed")]
    return df


def _clean(df: pd.DataFrame) -> pd.DataFrame:
    df = df[[c for c in KEEP if c in df.columns]].copy()
    df = df.dropna(subset=["HomeTeam", "AwayTeam", "Date"])
    df["Date"] = pd.to_datetime(df["Date"], dayfirst=True, errors="coerce")
    df = df.dropna(subset=["Date"])
    for c in df.columns:
        if c not in ("Div", "Date", "Time", "HomeTeam", "AwayTeam", "FTR"):
            df[c] = pd.to_numeric(df[c], errors="coerce")
    df["HomeTeam"] = df["HomeTeam"].str.strip()
    df["AwayTeam"] = df["AwayTeam"].str.strip()
    return df


def load_league(div: str, n_seasons: int = 4, end_year: int | None = None,
                refresh_hours: float = 12) -> pd.DataFrame:
    """Bir ligin son n sezonluk oynanmış maçlarını döndürür."""
    end_year = end_year or current_season_end_year()
    cur = season_codes(end_year, 1)[0]
    frames = []
    for s in season_codes(end_year, n_seasons):
        url = f"{BASE}/mmz4281/{s}/{div}.csv"
        try:
            p = _download(url, CACHE / s / f"{div}.csv", refresh_hours if s == cur else None)
        except requests.HTTPError:
            continue
        df = _clean(_read_csv(p))
        df["Season"] = s
        frames.append(df)
    if not frames:
        raise RuntimeError(f"{div} için veri indirilemedi")
    df = pd.concat(frames, ignore_index=True)
    df = df.dropna(subset=["FTHG", "FTAG"])
    return df.sort_values("Date").reset_index(drop=True)


def load_fixtures(divs: list[str] | None = None, refresh_hours: float = 3) -> pd.DataFrame:
    """football-data.co.uk/fixtures.csv: önümüzdeki günlerin maçları (oranlarıyla)."""
    p = _download(f"{BASE}/fixtures.csv", CACHE / "fixtures.csv", refresh_hours)
    df = _clean(_read_csv(p))
    if divs:
        df = df[df["Div"].isin(divs)]
    return df.sort_values(["Date", "Div"]).reset_index(drop=True)
