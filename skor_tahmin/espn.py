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

# Kupalar ve Avrupa kupaları: ESPN kodu -> (ad, bayrak). Türkiye Kupası ESPN'de yok.
CUPS = {
    "uefa.champions": ("Şampiyonlar Ligi", "🏆"),
    "uefa.europa": ("Avrupa Ligi", "🏆"),
    "uefa.europa.conf": ("Konferans Ligi", "🏆"),
    "eng.fa": ("İngiltere FA Kupası", "🏴󠁧󠁢󠁥󠁮󠁧󠁿"),
    "eng.league_cup": ("İngiltere Lig Kupası", "🏴󠁧󠁢󠁥󠁮󠁧󠁿"),
    "esp.copa_del_rey": ("İspanya Kral Kupası", "🇪🇸"),
    "ger.dfb_pokal": ("Almanya Kupası", "🇩🇪"),
    "ita.coppa_italia": ("İtalya Kupası", "🇮🇹"),
    "fra.coupe_de_france": ("Fransa Kupası", "🇫🇷"),
    "ned.cup": ("Hollanda Kupası", "🇳🇱"),
    "por.taca.portugal": ("Portekiz Kupası", "🇵🇹"),
}
URL = "https://site.api.espn.com/apis/site/v2/sports/soccer/{slug}/scoreboard"
NAMES_FILE = Path(__file__).resolve().parent / "isimler.json"
UA = {"User-Agent": "skor-tahmin/1.0"}
_STOP = {"fc", "afc", "cf", "sc", "sk", "sfk", "fk", "ac", "as", "ss", "us", "sv", "vfb", "vfl",
         "tsg", "rc", "cd", "ud", "sd", "rcd", "club", "de", "spor", "kulubu", "calcio", "bk"}


def _slug(key: str) -> str:
    return SLUGS.get(key, key)


def _fetch(key: str, day: dt.date) -> dict:
    r = requests.get(URL.format(slug=_slug(key)), params={"dates": day.strftime("%Y%m%d")},
                     headers=UA, timeout=30)
    r.raise_for_status()
    return r.json()


def _american(v) -> float | None:
    """Amerikan oranını (-150, +320) ondalığa (1.67, 4.20) çevirir."""
    try:
        x = float(str(v).replace("+", ""))
    except (TypeError, ValueError):
        return None
    if x >= 100:
        return round(1 + x / 100, 3)
    if x <= -100:
        return round(1 + 100 / -x, 3)
    return None


def _odds(comp: dict) -> dict | None:
    """ESPN olay kaydındaki oranlar: H, D, A ve (varsa) 2.5 Üst/Alt (O, U)."""
    o = next((x for x in (comp.get("odds") or []) if isinstance(x, dict)), None)
    if o is None:
        return None
    ml = o.get("moneyline") or {}
    pick = lambda side: (ml.get(side) or {}).get("close", {}).get("odds") or (ml.get(side) or {}).get("open", {}).get("odds")
    h, a, d = _american(pick("home")), _american(pick("away")), _american(pick("draw"))
    if d is None:
        d = _american((o.get("drawOdds") or {}).get("moneyLine"))
    if h is None:
        h = _american((o.get("homeTeamOdds") or {}).get("moneyLine"))
    if a is None:
        a = _american((o.get("awayTeamOdds") or {}).get("moneyLine"))
    out = {"H": h, "D": d, "A": a} if None not in (h, d, a) else {}
    tot = o.get("total") or {}
    ov, un = (tot.get("over") or {}).get("close", {}), (tot.get("under") or {}).get("close", {})
    if ov.get("line") == "o2.5" and un.get("line") == "u2.5":
        oo, uu = _american(ov.get("odds")), _american(un.get("odds"))
        if oo and uu:
            out.update({"O": oo, "U": uu})
    return out or None


def _int(v) -> int | None:
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def _reds(comp: dict, team: dict) -> int:
    tid = (team.get("team") or {}).get("id")
    return sum(1 for d in comp.get("details") or [] if d.get("redCard") and (d.get("team") or {}).get("id") == tid)


def _safe_odds(comp: dict) -> dict | None:
    try:
        return _odds(comp)
    except Exception:  # oran biçimi değişirse tahmin yine yapılsın
        return None


def events(key: str, day: dt.date) -> list[dict]:
    """ESPN'in o güne verdiği maçlar (ESPN günü ABD saatine göredir; çağıran filtreler).
    key: lig kodu (T1, E0, ...) ya da kupa kodu (esp.copa_del_rey, ...)."""
    out = []
    for e in _fetch(key, day).get("events", []):
        c = e["competitions"][0]
        teams = {x["homeAway"]: x for x in c["competitors"]}
        st = c["status"]["type"]
        hs, as_ = teams["home"].get("score"), teams["away"].get("score")
        out.append({
            "div": key, "slug": _slug(key), "id": e["id"],
            "kickoff": pd.Timestamp(e["date"]).tz_convert("UTC"),
            "home_espn": teams["home"]["team"]["displayName"],
            "away_espn": teams["away"]["team"]["displayName"],
            "home_id": str(teams["home"]["team"].get("id") or ""),
            "away_id": str(teams["away"]["team"].get("id") or ""),
            "state": st.get("state"), "completed": bool(st.get("completed")),
            "status": st.get("name"),
            "odds": _safe_odds(c),
            "hg": int(hs) if st.get("completed") and hs not in (None, "") else None,
            "ag": int(as_) if st.get("completed") and as_ not in (None, "") else None,
            # canlı bilgi
            "live_hg": _int(hs), "live_ag": _int(as_),
            "clock": float(c["status"].get("clock") or 0) / 60,  # dakika
            "period": int(c["status"].get("period") or 0),
            "display_clock": c["status"].get("displayClock"),
            "red_home": _reds(c, teams["home"]), "red_away": _reds(c, teams["away"]),
        })
    return out


def match_stats(key: str, event_id: str) -> dict | None:
    """Maç içi istatistikler (canlı da çalışır): şut, isabetli şut, topla oynama, korner."""
    r = requests.get(URL.format(slug=_slug(key)).replace("/scoreboard", "/summary"),
                     params={"event": event_id}, headers=UA, timeout=30)
    r.raise_for_status()
    out = {}
    for t in r.json().get("boxscore", {}).get("teams", []):
        st = {x.get("name"): x.get("displayValue") for x in t.get("statistics", [])}
        num = lambda k: float(st[k]) if st.get(k) not in (None, "") else None
        if num("shotsOnTarget") is None:
            continue
        out[t.get("homeAway")] = {"shots": int(num("totalShots") or 0), "sot": int(num("shotsOnTarget")),
                                  "poss": num("possessionPct"), "corners": int(num("wonCorners") or 0)}
    return out if {"home", "away"} <= out.keys() else None


def regulation_score(key: str, event_id: str, home: str, away: str) -> tuple[int, int] | None:
    """Uzatmaya/penaltıya giden maçın 90 dakika skoru (gol dakikalarından)."""
    r = requests.get(URL.format(slug=_slug(key)).replace("/scoreboard", "/summary"),
                     params={"event": event_id}, headers=UA, timeout=30)
    r.raise_for_status()
    s = r.json()
    goals = [k for k in s.get("keyEvents", []) if k.get("scoringPlay") and not k.get("shootout")
             and (k.get("period") or {}).get("number", 9) <= 4]
    def count(team, max_period):
        return sum(1 for k in goals if (k.get("team") or {}).get("displayName") == team
                   and k["period"]["number"] <= max_period)
    comp = s.get("header", {}).get("competitions", [{}])[0]
    final = {x["homeAway"]: int(x.get("score") or 0) for x in comp.get("competitors", [])}
    if (count(home, 4), count(away, 4)) != (final.get("home"), final.get("away")):
        return None  # gol listesi skorla tutmuyor; tahmin etme
    return count(home, 2), count(away, 2)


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
