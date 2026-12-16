"""Dixon-Coles modeli (zaman ağırlıklı) + isabetli şut ile düzeltilmiş gol hedefi.

Her takım için bir hücum (att) ve bir savunma (dfn) gücü öğrenilir:
    lambda_ev  = exp(mu + ev_avantajı + att[ev]  + dfn[dep])
    lambda_dep = exp(mu +               att[dep] + dfn[ev])
Gol sayıları Poisson kabul edilir; düşük skorlar (0-0, 1-0, 0-1, 1-1) için
Dixon-Coles 'rho' düzeltmesi uygulanır. Eski maçlar exp(-xi * gün) ile
ağırlıklandırılır, yani güncel form daha çok sayılır.

Gol yerine "düzeltilmiş gol" de kullanılabilir:
    y = alpha * gol + (1 - alpha) * isabetli_şut * lig_dönüşüm_oranı
Bu, şansa bağlı gürültüyü azaltır (basit bir xG yaklaşımı).
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd
from scipy.optimize import minimize, minimize_scalar
from scipy.stats import poisson

MAX_GOALS = 10


@dataclass
class Params:
    xi: float = 0.0025       # zaman sönümü (gün başına); 0.0025 ≈ 277 gün yarı ömür
    alpha: float = 0.5       # gol ağırlığı (1 = sadece gol, 0 = sadece isabetli şut)
    reg: float = 2.0         # takım güçleri için ridge cezası (maç cinsinden)
    market_w: float = 0.5    # 1X2 olasılığında bahis piyasasının ağırlığı


@dataclass
class DixonColes:
    p: Params = field(default_factory=Params)
    teams: list[str] = field(default_factory=list)
    mu: float = 0.0
    home: float = 0.0
    att: np.ndarray | None = None
    dfn: np.ndarray | None = None
    rho: float = 0.0
    n_matches: dict[str, float] = field(default_factory=dict)

    # ------------------------------------------------------------------ fit
    def fit(self, df: pd.DataFrame, ref_date: pd.Timestamp | None = None) -> "DixonColes":
        df = df.dropna(subset=["FTHG", "FTAG"])
        ref_date = ref_date or df["Date"].max()
        days = (ref_date - df["Date"]).dt.days.to_numpy(float)
        w = np.exp(-self.p.xi * np.clip(days, 0, None))

        self.teams = sorted(set(df["HomeTeam"]) | set(df["AwayTeam"]))
        idx = {t: i for i, t in enumerate(self.teams)}
        h = df["HomeTeam"].map(idx).to_numpy()
        a = df["AwayTeam"].map(idx).to_numpy()
        n = len(self.teams)
        gh = df["FTHG"].to_numpy(float)
        ga = df["FTAG"].to_numpy(float)

        yh, ya = gh, ga
        if self.p.alpha < 1 and {"HST", "AST"} <= set(df.columns):
            sh = df["HST"].to_numpy(float)
            sa = df["AST"].to_numpy(float)
            ok = ~(np.isnan(sh) | np.isnan(sa))
            if ok.sum() > 50:
                conv = (gh[ok].sum() + ga[ok].sum()) / max(sh[ok].sum() + sa[ok].sum(), 1)
                yh = np.where(ok, self.p.alpha * gh + (1 - self.p.alpha) * sh * conv, gh)
                ya = np.where(ok, self.p.alpha * ga + (1 - self.p.alpha) * sa * conv, ga)

        reg = self.p.reg

        def nll(theta):
            mu, home = theta[0], theta[1]
            att, dfn = theta[2:2 + n], theta[2 + n:]
            eh = mu + home + att[h] + dfn[a]
            ea = mu + att[a] + dfn[h]
            lh, la = np.exp(eh), np.exp(ea)
            f = -np.sum(w * (yh * eh - lh)) - np.sum(w * (ya * ea - la))
            f += reg * (att @ att + dfn @ dfn)
            rh, ra = w * (yh - lh), w * (ya - la)
            g = np.empty_like(theta)
            g[0] = -(rh.sum() + ra.sum())
            g[1] = -rh.sum()
            g[2:2 + n] = -(np.bincount(h, rh, n) + np.bincount(a, ra, n)) + 2 * reg * att
            g[2 + n:] = -(np.bincount(a, rh, n) + np.bincount(h, ra, n)) + 2 * reg * dfn
            return f, g

        x0 = np.zeros(2 + 2 * n)
        x0[0] = np.log(max((yh.mean() + ya.mean()) / 2, 0.1))
        x0[1] = 0.2
        res = minimize(nll, x0, jac=True, method="L-BFGS-B")
        th = res.x
        self.mu, self.home = th[0], th[1]
        self.att, self.dfn = th[2:2 + n], th[2 + n:]

        # rho: gerçek gol sayılarıyla, tahmin edilen lambdalar sabitken
        lh = np.exp(self.mu + self.home + self.att[h] + self.dfn[a])
        la = np.exp(self.mu + self.att[a] + self.dfn[h])

        def rho_nll(r):
            t = _tau(gh, ga, lh, la, r)
            return -np.sum(w * np.log(np.clip(t, 1e-10, None)))

        self.rho = minimize_scalar(rho_nll, bounds=(-0.25, 0.25), method="bounded").x
        self.n_matches = {t: float(w[(h == i) | (a == i)].sum()) for i, t in enumerate(self.teams)}
        return self

    # -------------------------------------------------------------- predict
    def rates(self, home: str, away: str) -> tuple[float, float]:
        i, j = self.teams.index(home), self.teams.index(away)
        lh = np.exp(self.mu + self.home + self.att[i] + self.dfn[j])
        la = np.exp(self.mu + self.att[j] + self.dfn[i])
        return float(lh), float(la)

    def score_matrix(self, home: str, away: str) -> np.ndarray:
        lh, la = self.rates(home, away)
        return score_matrix(lh, la, self.rho)

    def ratings(self) -> pd.DataFrame:
        r = pd.DataFrame({"Takım": self.teams, "Hücum": self.att, "Savunma": -self.dfn})
        r["Güç"] = r["Hücum"] + r["Savunma"]
        return r.sort_values("Güç", ascending=False).reset_index(drop=True)


def _tau(x, y, lh, la, rho):
    t = np.ones_like(lh)
    t = np.where((x == 0) & (y == 0), 1 - lh * la * rho, t)
    t = np.where((x == 0) & (y == 1), 1 + lh * rho, t)
    t = np.where((x == 1) & (y == 0), 1 + la * rho, t)
    t = np.where((x == 1) & (y == 1), 1 - rho, t)
    return t


def score_matrix(lh: float, la: float, rho: float) -> np.ndarray:
    g = np.arange(MAX_GOALS + 1)
    m = np.outer(poisson.pmf(g, lh), poisson.pmf(g, la))
    m[0, 0] *= 1 - lh * la * rho
    m[0, 1] *= 1 + lh * rho
    m[1, 0] *= 1 + la * rho
    m[1, 1] *= 1 - rho
    m = np.clip(m, 0, None)
    return m / m.sum()


def outcome_probs(m: np.ndarray) -> np.ndarray:
    return np.array([np.tril(m, -1).sum(), np.trace(m), np.triu(m, 1).sum()])


def market_probs(oh, od, oa) -> np.ndarray | None:
    """Oranlardan marjı temizlenmiş olasılık (orantılı yöntem)."""
    o = np.array([oh, od, oa], float)
    if np.any(~np.isfinite(o)) or np.any(o <= 1):
        return None
    inv = 1 / o
    return inv / inv.sum()


def blend_matrix(m: np.ndarray, target: np.ndarray) -> np.ndarray:
    """Skor matrisini, 1X2 toplamları 'target' olacak şekilde ölçekler."""
    cur = outcome_probs(m)
    out = m.copy()
    il = np.tril_indices_from(m, -1)
    iu = np.triu_indices_from(m, 1)
    out[il] *= target[0] / max(cur[0], 1e-12)
    out[np.diag_indices_from(m)] *= target[1] / max(cur[1], 1e-12)
    out[iu] *= target[2] / max(cur[2], 1e-12)
    return out / out.sum()


def market_matrix(p1x2: np.ndarray, p_over: float | None = None, rho: float = -0.03):
    """Yalnız oranlardan skor matrisi: 1X2 (ve varsa 2.5 Üst) olasılıklarını en iyi
    karşılayan ev/deplasman gol beklentisi bulunur. (Takımları karşılaştıracak
    lig verisi olmayan maçlar için.)"""
    p1x2 = np.asarray(p1x2, float)

    def loss(x):
        lh, la = np.exp(x)
        m = score_matrix(lh, la, rho)
        err = np.sum((outcome_probs(m) - p1x2) ** 2)
        if p_over is not None:
            g = np.arange(m.shape[0])
            err += (m[(g[:, None] + g[None, :]) >= 3].sum() - p_over) ** 2
        return err

    best = min((minimize(loss, x0, method="Nelder-Mead", options={"xatol": 1e-4, "fatol": 1e-9})
                for x0 in ([0.4, 0.1], [0.1, 0.4], [0.9, -0.5], [-0.5, 0.9])), key=lambda r: r.fun)
    lh, la = np.exp(best.x)
    m = blend_matrix(score_matrix(lh, la, rho), p1x2)
    return m, float(lh), float(la)
