"""ESPN'in açık skor servisi: haftalar öncesinden fikstür, maç biter bitmez sonuç.

Takım adları football-data.co.uk yazımına çevrilir: önce isim tablosu
(skor_tahmin/isimler.json), yoksa benzerlik eşleştirmesi. Tablo,
`python tahmin.py isim-esle` ile geçmiş maçların tarih+skor eşleşmesinden
otomatik üretilir.
"""
from __future__ import annotations

import datetime as dt
import difflib
import json
import re
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path

import pandas as pd
import requests


SLUGS = {"T1": "tur.1", "E0": "eng.1", "SP1": "esp.1", "D1": "ger.1",
         "I1": "ita.1", "F1": "fra.1", "N1": "ned.1", "P1": "por.1"}
URL = "https://site.api.espn.com/apis/site/v2/sports/soccer/{slug}/scoreboard"
NAMES_FILE = Path(__file__).resolve().parent / "isimler.json"
UA = {"User-Agent": "skor-tahmin/1.0"}
_STOP = {"fc", "afc", "cf", "sc", "sk", "sfk", "fk", "ac", "as", "ss", "us", "sv", "vfb", "vfl",
         "tsg", "rc", "cd", "ud", "sd", "rcd", "club", "de", "spor", "kulubu", "calcio", "bk"}


def _fetch(div: str, day: dt.date) -> dict:
    r = requests.get(URL.format(slug=SLUGS[div]), params={"dates": day.strftime("%Y%m%d")},
                     headers=UA, timeout=30)
    r.raise_for_status()
    return r.json()


def events(div: str, day: dt.date) -> list[dict]:
    """ESPN'in o güne verdiği maçlar (ESPN günü ABD saatine göredir; çağıran filtreler)."""
    out = []
    for e in _fetch(div, day).get("events", []):
        c = e["competitions"][0]
        teams = {x["homeAway"]: x for x in c["competitors"]}
        st = c["status"]["type"]
        hs, as_ = teams["home"].get("score"), teams["away"].get("score")
        out.append({
            "div": div, "id": e["id"],
            "kickoff": pd.Timestamp(e["date"]).tz_convert("UTC"),
            "home_espn": teams["home"]["team"]["displayName"],
            "away_espn": teams["away"]["team"]["displayName"],
            "state": st.get("state"), "completed": bool(st.get("completed")),
            "status": st.get("name"),
            "hg": int(hs) if st.get("completed") and hs not in (None, "") else None,
            "ag": int(as_) if st.get("completed") and as_ not in (None, "") else None,
        })
    return out


def calendar(div: str) -> list[dt.date]:
    """Ligin bu sezon maç oynanan günleri."""
    cal = _fetch(div, dt.date.today())["leagues"][0].get("calendar", [])
    return sorted({pd.Timestamp(x).date() for x in cal if isinstance(x, str)})


# ------------------------------------------------------------ isim eşleme
def _norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower()
    s = re.sub(r"[^a-z0-9 ]", " ", s.replace("&", " "))
    toks = [t for t in s.split() if t not in _STOP]
    return " ".join(toks) or s.strip()


def _sim(a: str, b: str) -> float:
    na, nb = _norm(a), _norm(b)
    r = difflib.SequenceMatcher(None, na, nb).ratio()
    ta, tb = set(na.split()), set(nb.split())
    if ta and tb and (ta <= tb or tb <= ta):
        r = max(r, 0.85)
    if na[:5] == nb[:5]:
        r = max(r, 0.75)
    return r


def load_names() -> dict:
    return json.loads(NAMES_FILE.read_text()) if NAMES_FILE.exists() else {}


def to_fd(div: str, espn_name: str, fd_teams: list[str], names: dict | None = None) -> tuple[str | None, float]:
    names = load_names() if names is None else names
    known = names.get(div, {}).get(espn_name)
    if known:
        return known, 1.0
    best = max(fd_teams, key=lambda t: _sim(espn_name, t), default=None)
    score = _sim(espn_name, best) if best else 0.0
    return (best if score >= 0.6 else None), score


def learn_names(div: str, fd: pd.DataFrame, days_back: int = 120) -> dict[str, str]:
    """Geçmiş maçları tarih + skor ile hizalayıp ESPN→football-data isim tablosu çıkarır."""
    today = dt.date.today()
    days = [d for d in calendar(div) if today - dt.timedelta(days=days_back) <= d < today]
    votes: dict[str, Counter] = defaultdict(Counter)
    fd = fd.copy()
    fd["d"] = fd["Date"].dt.date
    for day in days:
        for e in events(div, day):
            if not e["completed"] or e["hg"] is None:
                continue
            kd = e["kickoff"].tz_convert("Europe/London").date()
            cand = fd[(fd["d"] == kd) & (fd["FTHG"] == e["hg"]) & (fd["FTAG"] == e["ag"])]
            if cand.empty:
                continue
            sc = cand.apply(lambda r: _sim(e["home_espn"], r["HomeTeam"]) + _sim(e["away_espn"], r["AwayTeam"]), axis=1)
            best = cand.loc[sc.idxmax()]
            # aynı gün aynı skorlu birden çok maç varsa ve isimler hiç benzemiyorsa oy verme
            if len(cand) > 1 and sc.max() < 1.0:
                continue
            votes[e["home_espn"]][best["HomeTeam"]] += 1
            votes[e["away_espn"]][best["AwayTeam"]] += 1
    return {k: c.most_common(1)[0][0] for k, c in votes.items()}
