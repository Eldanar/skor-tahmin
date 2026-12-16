"""Geriye dönük test (walk-forward): her hafta, sadece o haftadan ÖNCEKİ verilerle
model kurulur ve o haftanın maçları tahmin edilir. Böylece gelecek bilgisi sızmaz.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from .data import load_league
from .model import DixonColes, Params, blend_matrix, market_probs, outcome_probs
from .predict import pick_score


def walk_forward(div: str, season_end_year: int, p: Params, n_hist: int = 3,
                 min_train: int = 150) -> list[dict]:
    """season_end_year sezonunun maçlarını haftalık olarak tahmin eder."""
    df = load_league(div, n_seasons=n_hist + 1, end_year=season_end_year)
    season = f"{(season_end_year - 1) % 100:02d}{season_end_year % 100:02d}"
    test = df[df["Season"] == season]
    if test.empty:
        return []
    week = test["Date"] - pd.to_timedelta(test["Date"].dt.weekday, unit="D")
    recs = []
    for wk, games in test.groupby(week):
        train = df[df["Date"] < wk]
        if len(train) < min_train:
            continue
        model = DixonColes(p).fit(train, ref_date=wk)
        for _, g in games.iterrows():
            if g["HomeTeam"] not in model.teams or g["AwayTeam"] not in model.teams:
                continue
            m = model.score_matrix(g["HomeTeam"], g["AwayTeam"])
            recs.append({
                "div": div, "date": g["Date"], "home": g["HomeTeam"], "away": g["AwayTeam"],
                "hg": int(g["FTHG"]), "ag": int(g["FTAG"]),
                "m": m,
                "pm": market_probs(g.get("AvgH"), g.get("AvgD"), g.get("AvgA")),
                "max_odds": (g.get("MaxH"), g.get("MaxD"), g.get("MaxA")),
            })
    return recs


def _rps(p: np.ndarray, k: int) -> float:
    o = np.zeros(3)
    o[k] = 1
    return float(np.sum((np.cumsum(p)[:2] - np.cumsum(o)[:2]) ** 2) / 2)


def evaluate(recs: list[dict], market_w: float, value_edge: float = 0.05) -> dict:
    """Bir harman ağırlığı için metrikleri hesaplar."""
    rps, ll, hit, exact, ou, n = [], [], [], [], [], 0
    bets, profit = 0, 0.0
    for r in recs:
        m = r["m"]
        if r["pm"] is not None and market_w > 0:
            m = blend_matrix(m, (1 - market_w) * outcome_probs(m) + market_w * r["pm"])
        p = outcome_probs(m)
        hg, ag = r["hg"], r["ag"]
        k = 0 if hg > ag else (1 if hg == ag else 2)
        rps.append(_rps(p, k))
        ll.append(-np.log(max(p[k], 1e-12)))
        hit.append(int(np.argmax(p) == k))
        exact.append(int(pick_score(m) == (hg, ag)))
        g = np.arange(m.shape[0])
        over = m[(g[:, None] + g[None, :]) >= 3].sum()
        ou.append(int((over > 0.5) == (hg + ag >= 3)))
        n += 1
        # Basit değer bahsi simülasyonu: 1 birim, en iyi orandan, beklenen getiri > edge
        mo = np.array(r["max_odds"], float)
        if np.all(np.isfinite(mo)) and np.all(mo > 1):
            ev = p * mo - 1
            b = int(np.argmax(ev))
            if ev[b] > value_edge:
                bets += 1
                profit += (mo[b] - 1) if b == k else -1
    if n == 0:
        return {}
    return {
        "maç": n,
        "RPS": float(np.mean(rps)),
        "LogLoss": float(np.mean(ll)),
        "1X2 isabet %": 100 * float(np.mean(hit)),
        "Tam skor %": 100 * float(np.mean(exact)),
        "2.5 Alt/Üst %": 100 * float(np.mean(ou)),
        "Değer bahsi": bets,
        "ROI %": (100 * profit / bets) if bets else float("nan"),
    }


def market_only(recs: list[dict]) -> dict:
    """Karşılaştırma için: yalnızca bahis piyasası olasılıkları (1X2)."""
    rps, ll, hit = [], [], []
    for r in recs:
        if r["pm"] is None:
            continue
        p = r["pm"]
        k = 0 if r["hg"] > r["ag"] else (1 if r["hg"] == r["ag"] else 2)
        rps.append(_rps(p, k))
        ll.append(-np.log(max(p[k], 1e-12)))
        hit.append(int(np.argmax(p) == k))
    return {"maç": len(rps), "RPS": float(np.mean(rps)), "LogLoss": float(np.mean(ll)),
            "1X2 isabet %": 100 * float(np.mean(hit))}
