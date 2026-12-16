"""Tek maç için tahmin özeti."""
from __future__ import annotations

import difflib

import numpy as np

from .model import DixonColes, blend_matrix, market_matrix, market_probs, outcome_probs


def match_team(name: str, teams: list[str]) -> str:
    if name in teams:
        return name
    low = {t.lower(): t for t in teams}
    if name.lower() in low:
        return low[name.lower()]
    starts = [t for t in teams if t.lower().startswith(name.lower())]
    if len(starts) == 1:
        return starts[0]
    close = difflib.get_close_matches(name, teams, n=3, cutoff=0.5)
    if close:
        return close[0]
    raise KeyError(f"Takım bulunamadı: {name}. Örnekler: {', '.join(teams[:8])} ...")


def pick_score(m: np.ndarray) -> tuple[int, int]:
    """Tahmini skor: en olası sonucun (1/X/2) içindeki en olası skor."""
    probs = outcome_probs(m)
    k = int(np.argmax(probs))
    mask = np.zeros_like(m, bool)
    if k == 0:
        mask[np.tril_indices_from(m, -1)] = True
    elif k == 1:
        mask[np.diag_indices_from(m)] = True
    else:
        mask[np.triu_indices_from(m, 1)] = True
    i, j = np.unravel_index(np.argmax(np.where(mask, m, -1)), m.shape)
    return int(i), int(j)


TIERS = [(0.70, "yüksek", "🟢"), (0.55, "orta", "🟡"), (0.0, "düşük", "⚪")]


def tier_of(p_max: float) -> tuple[str, str]:
    """Güven seviyesi: en olası sonucun (1/X/2) olasılığına göre."""
    p_max = round(p_max, 2)  # ekranda görünen yüzdeyle tutarlı olsun (%54,9 → %55 → orta)
    for th, name, icon in TIERS:
        if p_max >= th:
            return name, icon
    return TIERS[-1][1], TIERS[-1][2]


def summarize(m: np.ndarray, lh: float, la: float, p_model=None, p_market=None) -> dict:
    """Skor matrisinden tahmin özeti (skor, 1X2, alt/üst, KG, güven)."""
    p = outcome_probs(m)
    flat = sorted(((m[i, j], i, j) for i in range(m.shape[0]) for j in range(m.shape[1])), reverse=True)
    g = np.arange(m.shape[0])
    return {
        "xg_home": lh, "xg_away": la,
        "p_home": p[0], "p_draw": p[1], "p_away": p[2],
        "p_model": p_model if p_model is not None else p, "p_market": p_market,
        "score": pick_score(m),
        "top_scores": [(i, j, float(pr)) for pr, i, j in flat[:5]],
        "over25": float(m[(g[:, None] + g[None, :]) >= 3].sum()),
        "btts": float(m[1:, 1:].sum()),
        "matrix": m,
        "pick": "1X2"[int(np.argmax(p))],
        "tier": tier_of(float(p.max()))[0],
        "low_data": False,
    }


def predict_market(odds: dict) -> dict | None:
    """Yalnız oranlardan tahmin (oranlar marjdan arındırılır)."""
    pm = market_probs(odds.get("H"), odds.get("D"), odds.get("A"))
    if pm is None:
        return None
    p_over = None
    if odds.get("O") and odds.get("U"):
        io, iu = 1 / odds["O"], 1 / odds["U"]
        p_over = io / (io + iu)
    m, lh, la = market_matrix(pm, p_over)
    return summarize(m, lh, la, None, pm)


def predict_match(model: DixonColes, home: str, away: str, odds: dict | None = None,
                  market_w: float | None = None) -> dict:
    home = match_team(home, model.teams)
    away = match_team(away, model.teams)
    lh, la = model.rates(home, away)
    m = model.score_matrix(home, away)
    p_model = outcome_probs(m)

    odds = odds or {}
    pm = market_probs(odds.get("H"), odds.get("D"), odds.get("A")) if odds else None
    w = model.p.market_w if market_w is None else market_w
    if pm is not None and w > 0:
        target = (1 - w) * p_model + w * pm
        m = blend_matrix(m, target)
    p = outcome_probs(m)

    res = summarize(m, lh, la, p_model, pm)
    res.update({"home": home, "away": away,
                "low_data": min(model.n_matches.get(home, 0), model.n_matches.get(away, 0)) < 8})
    # Değer (value) kontrolü: olasılık * oran > 1
    if odds and all(k in odds and odds[k] and odds[k] > 1 for k in ("H", "D", "A")):
        res["value"] = {k: p[n] * odds[k] - 1 for n, k in enumerate(("H", "D", "A"))}
    return res


def format_match(r: dict, header: str = "") -> str:
    hs, as_ = r["score"]
    lines = []
    if header:
        lines.append(header)
    lines.append(f"  {r['home']}  {hs} - {as_}  {r['away']}")
    lines.append(f"    Beklenen gol (xG): {r['xg_home']:.2f} - {r['xg_away']:.2f}")
    lines.append(f"    1: %{100*r['p_home']:.0f}   X: %{100*r['p_draw']:.0f}   2: %{100*r['p_away']:.0f}"
                 + ("" if r["p_market"] is None else
                    f"   (model {100*r['p_model'][0]:.0f}/{100*r['p_model'][1]:.0f}/{100*r['p_model'][2]:.0f},"
                    f" piyasa {100*r['p_market'][0]:.0f}/{100*r['p_market'][1]:.0f}/{100*r['p_market'][2]:.0f})"))
    lines.append(f"    Güven: {r['tier']} (tahmin: {r['pick']})")
    lines.append(f"    2.5 Üst: %{100*r['over25']:.0f}   KG Var: %{100*r['btts']:.0f}")
    tops = ", ".join(f"{i}-{j} %{100*p:.0f}" for i, j, p in r["top_scores"][:4])
    lines.append(f"    En olası skorlar: {tops}")
    if "value" in r:
        v = {k: x for k, x in r["value"].items() if x > 0.05}
        if v:
            names = {"H": "1", "D": "X", "A": "2"}
            lines.append("    Değerli görünen: " + ", ".join(f"{names[k]} (+%{100*x:.0f} beklenen)" for k, x in v.items()))
    if r["low_data"]:
        lines.append("    ⚠ Takımlardan biri için veri az (yeni yükselmiş olabilir); güven düşük.")
    return "\n".join(lines)
