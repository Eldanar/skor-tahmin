"""Canlı takip: maç saatlerinde açık kalan döngü.

Her turda (yaklaşık 3 dakikada bir):
  1. Maça 1 saat kala tahmini güncel oranlarla yeniden hesaplar; sonuç değişir ya da
     güven eşiğin altına düşerse bildirir ("değişti" / "geri çekildi").
  2. Devre arası ve 70. dakikada, skor + kalan süre + kırmızı kartlara göre canlı tahmin
     üretir (maç sonucu, çifte şans, alt/üst, KG). Yalnız %72-93 arası olanlar gönderilir.
  3. Erken kesinleşen canlı tahminleri (ör. Üst 1.5 ikinci golle) hemen bildirir.
  4. Maç bitince sonucu, tahmini ve canlı tahminlerin durumunu bildirir.
  5. Telegram komutlarına cevap verir (/bugun, /canli, /karne, /yardim).
     Bekleme süresi Telegram "long polling" ile geçtiği için komutlara saniyeler içinde
     cevap verilir.
Hiç yaklaşan / süren maç kalmayınca döngü kapanır; GitHub Actions bir sonraki
pencerede yeniden başlatır.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import time
import traceback
from pathlib import Path

import numpy as np
from scipy.stats import poisson

from . import bot, espn, kupon, telegram
from .model import Params

CHECKPOINTS = [("İY", None), ("70'", 70.0)]   # (etiket, dakika; None = devre arası)
LIVE_MIN, LIVE_MAX = 0.60, 1 / 1.30  # adil oran en az 1.30 (daha düşük oranlı tahmin verilmez)
RECHECK_MIN = 60          # maça kaç dakika kala yeniden kontrol
WAKE_BEFORE_MIN = 75      # bu kadar dakika içinde maç yoksa döngü kapanır
POLL_SEC = 170
STATE = bot.STORE / "bot_durum.json"
LIVE_STATES = ("in",)


def now_tr() -> dt.datetime:
    return dt.datetime.now(bot.TR)


def kickoff(x: dict) -> dt.datetime:
    d = dt.date.fromisoformat(x["date_tr"])
    try:
        hh, mm = (int(v) for v in (x.get("time_tr") or "").split(":"))
    except ValueError:
        hh, mm = 0, 0
    return dt.datetime(d.year, d.month, d.day, hh, mm, tzinfo=bot.TR)


def finished(x: dict) -> bool:
    return bool(x.get("bitti") or x.get("iptal") or x.get("result") is not None)


# ---------------------------------------------------------- canlı olasılık
def rates(xg_h: float, xg_a: float, minute: float, red_h: int = 0, red_a: int = 0,
          halftime: bool = False) -> tuple[float, float]:
    """Kalan sürede iki takımın beklenen gol sayısı (kırmızı kartlar dahil)."""
    elapsed = 45.0 if halftime else min(minute, 93.0)
    rem = max(94.0 - elapsed, 1.5) / 90.0
    return (xg_h * rem * (0.7 ** red_h) * (1.2 ** red_a),
            xg_a * rem * (0.7 ** red_a) * (1.2 ** red_h))


def next_goal(lh: float, la: float) -> tuple[float, float, float]:
    """Sıradaki gol: (ev sahibi atar, gol olmaz, deplasman atar) olasılıkları."""
    tot = lh + la
    if tot <= 0:
        return 0.0, 1.0, 0.0
    p0 = float(np.exp(-tot))
    return (1 - p0) * lh / tot, p0, (1 - p0) * la / tot


def live_matrix(xg_h: float, xg_a: float, hg: int, ag: int, minute: float,
                red_h: int = 0, red_a: int = 0, halftime: bool = False) -> np.ndarray:
    """Kalan süredeki gollere göre maç sonu skor dağılımı. Satır/sütun = son skor."""
    lh, la = rates(xg_h, xg_a, minute, red_h, red_a, halftime)
    g = np.arange(9)
    rem_m = np.outer(poisson.pmf(g, lh), poisson.pmf(g, la))
    n = 9 + max(hg, ag) + 1
    m = np.zeros((n, n))
    m[hg:hg + 9, ag:ag + 9] = rem_m
    return m / m.sum()


GOAL_PER_SOT = 0.32   # 5 sezon / 8 lig: isabetli şut başına gol (isabetsiz şutun etkisi ~0)
PRIOR_MIN = 120.0     # maç öncesi beklentinin ağırlığı (dakika cinsinden "kanıt")


def adjust_xg(xg_h: float, xg_a: float, stats: dict | None, elapsed: float) -> tuple[float, float]:
    """Maç öncesi gol beklentisini (90 dk başına) maç içi isabetli şutlarla günceller.
    Gamma-Poisson: (önsel × PRIOR_MIN + gözlenen) / (PRIOR_MIN + geçen süre)."""
    if not stats or elapsed <= 0:
        return xg_h, xg_a
    if stats.get("goals") is not None and stats["home"]["sot"] + stats["away"]["sot"] < stats["goals"]:
        return xg_h, xg_a  # istatistik eksik/hatalı (atılan golden az isabetli şut): kullanma
    upd = lambda xg, sot: (xg * PRIOR_MIN + GOAL_PER_SOT * sot * 90.0) / (PRIOR_MIN + elapsed)
    return upd(xg_h, stats["home"]["sot"]), upd(xg_a, stats["away"]["sot"])


def fair_table(m: np.ndarray, hg: int, ag: int, ng: tuple | None = None, x: dict | None = None) -> str:
    """İddaa'da hangi bahis açıksa onunla karşılaştırmak için başlıca bahislerin adil oranları."""
    fo = lambda p: f"{1 / p:.2f}" if p >= 0.02 else "—"
    p1, px, p2 = _p(m, lambda i, j: i > j), _p(m, lambda i, j: i == j), _p(m, lambda i, j: i < j)
    lines = [f"MS 1 {fo(p1)} · X {fo(px)} · 2 {fo(p2)}"]
    if ng is not None:
        lines.insert(0, f"Sıradaki gol: 1 {fo(ng[0])} · Olmaz {fo(ng[1])} · 2 {fo(ng[2])}")
    else:
        pg = goal_prob(m, hg, ag)
        lines.append(f"Kalan sürede gol: Olur {fo(pg)} · Olmaz {fo(1 - pg)}")
    if not (hg > 0 and ag > 0):
        pb = _p(m, lambda i, j: (i > 0) & (j > 0))
        lines.append(f"KG Var {fo(pb)} · Yok {fo(1 - pb)}")
    return "📋 <i>Diğer bahislerin adil oranları:</i>\n" + "\n".join(f"      {x}" for x in lines)


def stats_text(stats: dict) -> str:
    h, a = stats["home"], stats["away"]
    poss = f" · Topla oynama %{h['poss']:.0f}–{a['poss']:.0f}" if h.get("poss") is not None and a.get("poss") is not None else ""
    return f"Şut {h['shots']}–{a['shots']} · İsabetli {h['sot']}–{a['sot']}{poss} · Korner {h['corners']}–{a['corners']}"


def stats_comment(x: dict, xg0: tuple, xg1: tuple) -> str | None:
    """Maçın gidişatını tek cümleyle: kim beklenenden çok/az pozisyon buldu."""
    h, a = bot._names(x)
    parts = []
    for name, before, after in ((h, xg0[0], xg1[0]), (a, xg0[1], xg1[1])):
        if before <= 0:
            continue
        r = after / before
        if r >= 1.15:
            parts.append(f"{name} beklenenden etkili")
        elif r <= 0.85:
            parts.append(f"{name} beklenenden az pozisyon buldu")
    return " · ".join(parts) or None


def _p(m: np.ndarray, cond) -> float:
    i, j = np.indices(m.shape)
    return float(m[cond(i, j)].sum())


def goal_prob(m: np.ndarray, hg: int, ag: int) -> float:
    """Kalan sürede en az bir gol olma olasılığı."""
    return _p(m, lambda i, j: i + j > hg + ag)


def next_tip(ng: tuple[float, float, float], hg: int, ag: int) -> tuple[str, tuple, float] | None:
    """70. dakika tahmini: önce maçın kalanında gol olur mu (olur/olmaz, hangisi daha olasıysa);
    olursa sıradaki golü daha olası atacak takım. Olasılık: o takımın sıradaki golü atması."""
    p1, p0, p2 = ng
    if p0 > LIVE_MAX:
        return None  # oran 1.30'un altında: tahmin verilmez
    if p0 >= 0.5:
        return ("Gol olmaz", ("next", "0", hg, ag), p0)
    if p1 >= p2:
        return ("Sıradaki gol: ev sahibi", ("next", "1", hg, ag), p1)
    return ("Sıradaki gol: deplasman", ("next", "2", hg, ag), p2)


def market_probs(m: np.ndarray, hg: int, ag: int) -> list[tuple[str, tuple, float]]:
    """Kesinleşmemiş pazarlar ve olasılıkları: (etiket, tür, olasılık)."""
    out = [("MS 1", ("ms", "1"), _p(m, lambda i, j: i > j)),
           ("MS X", ("ms", "X"), _p(m, lambda i, j: i == j)),
           ("MS 2", ("ms", "2"), _p(m, lambda i, j: i < j)),
           ("Çifte şans 1X", ("dc", "1X"), _p(m, lambda i, j: i >= j)),
           ("Çifte şans X2", ("dc", "X2"), _p(m, lambda i, j: i <= j))]
    if not (hg > 0 and ag > 0):
        out.append(("KG Var", ("btts", True), _p(m, lambda i, j: (i > 0) & (j > 0))))
        out.append(("KG Yok", ("btts", False), _p(m, lambda i, j: ~((i > 0) & (j > 0)))))
    return out


def best_tip(m: np.ndarray, hg: int, ag: int, used: set[str]) -> tuple[str, tuple, float] | None:
    """Devre arası: önce maç sonucu, sonra KG, en son çifte şans; her grupta en yüksek olasılık."""
    groups = {"ms": 0, "btts": 1, "dc": 2}
    cands = [c for c in market_probs(m, hg, ag) if LIVE_MIN <= c[2] <= LIVE_MAX and c[0] not in used]
    if not cands:
        return None
    return sorted(cands, key=lambda c: (groups[c[1][0]], -c[2]))[0]


def _goals(n: int) -> str:
    return f"{n:g}".replace(".", ",")


def tip_plain(kind: tuple, x: dict, hg: int, ag: int) -> tuple[str, str]:
    """Canlı tahmini düz cümleyle ve İddaa'daki bahis adıyla: ('Maçta en az 1 gol daha olur', '0,5 Üst')."""
    h, a = bot._names(x)
    k, v = kind[0], kind[1]
    t = hg + ag
    if k == "ms":
        return ({"1": f"{h} kazanır", "X": "Maç berabere biter", "2": f"{a} kazanır"}[v], f"Maç Sonucu {v}")
    if k == "dc":
        who = h if v == "1X" else a
        return (f"{who} kaybetmez (kazanır ya da berabere)", f"Çifte Şans {v[0]}-{v[1]}")
    now = f"şu an {t} gol var" if t else "şu an gol yok"
    if k == "next":
        if v == "0":
            return (f"Maçın kalanında gol olmaz ({hg}-{ag} biter)", "Sıradaki Golü Kim Atar → Olmaz")
        return (f"Sıradaki golü {h if v == '1' else a} atar", f"Sıradaki Golü Kim Atar → {v}")
    if k == "ng":
        if v:
            return (f"Maçın kalanında gol olur ({now})", f"Alt/Üst {_goals(kind[2])} → Üst")
        return (f"Maçın kalanında gol olmaz ({hg}-{ag} biter)",
                f"Sıradaki Golü Kim Atar → Olmaz (ya da Alt/Üst {_goals(kind[2])} → Alt)")
    if k == "over":
        total = int(v + 0.5)
        return (f"Maç sonunda toplam en az {total} gol olur ({now}, {total - t} gol daha lazım)",
                f"Alt/Üst {_goals(v)} → Üst")
    if k == "under":
        total = int(v - 0.5)
        more = total - t
        rest = "başka gol olmamalı" if more == 0 else f"en fazla {more} gol daha olabilir"
        return (f"Maç sonunda toplam en fazla {total} gol olur ({now}, {rest})", f"Alt/Üst {_goals(v)} → Alt")
    if k in ("team_over", "team_under"):
        side, line = kind[1], kind[2]
        who, g = (h, hg) if side == "1" else (a, ag)
        place = "Ev Sahibi" if side == "1" else "Deplasman"
        n = int(line + 0.5) if k == "team_over" else int(line - 0.5)
        if k == "team_over":
            txt = f"{who} gol atar" if n == 1 else f"{who} toplam en az {n} gol atar (şu an {g})"
        else:
            txt = f"{who} gol atamaz" if n == 0 else f"{who} toplam en fazla {n} gol atar (şu an {g})"
        return (txt, f"{place} Alt/Üst {_goals(line)} → {'Üst' if k == 'team_over' else 'Alt'}")
    if k == "btts":
        return ("İki takım da gol atar", "KG Var") if v else ("İki takımdan en az biri gol atamaz", "KG Yok")
    return (str(v), str(v))


def tip_result(kind: tuple, hg: int, ag: int, final: bool) -> bool | None:
    """Tahmin tuttu mu? final=False iken yalnız kesinleşenler için True/False döner."""
    k, v = kind[0], kind[1]
    if k == "next":
        dh, da = hg - kind[2], ag - kind[3]
        if dh > 0 and da > 0:
            return None  # iki takım da attı, hangisi önce belli değil
        if dh > 0 or da > 0:
            return v == ("1" if dh > 0 else "2")
        return (v == "0") if final else None
    if k == "ng":
        if hg + ag > kind[2]:
            return bool(v)
        return (not v) if final else None
    if k in ("team_over", "team_under"):
        g = hg if kind[1] == "1" else ag
        line = kind[2]
        if g > line:
            return k == "team_over"
        if not final:
            return None
        return k == "team_under"
    if k == "over":
        if hg + ag > v:
            return True
        return False if final else None
    if k == "btts" and v is True:
        if hg > 0 and ag > 0:
            return True
        return False if final else None
    if k == "under" and hg + ag > v:
        return False
    if k == "btts" and v is False and hg > 0 and ag > 0:
        return False
    if not final:
        return None
    if k == "under":
        return hg + ag < v
    if k == "btts":
        return not (hg > 0 and ag > 0)
    res = "1" if hg > ag else ("X" if hg == ag else "2")
    if k == "ms":
        return res == v
    if k == "dc":
        return res in v
    return None


# ------------------------------------------------------------- yardımcılar
def _min_tier() -> str:
    v = os.environ.get("MIN_GUVEN", "düşük").strip() or "düşük"
    return v if v in bot.TIER_ORDER else "düşük"


def _line(x: dict, hg=None, ag=None) -> str:
    h, a = bot._names(x)
    sc = f"{hg}-{ag}" if hg is not None else "-"
    return f"{bot._e(h)} <b>{sc}</b> {bot._e(a)}"


def load_records(days: list[dt.date]) -> dict:
    out = {}
    for d in days:
        p = bot.STORE / f"{d.isoformat()}.json"
        if p.exists():
            out[p] = json.loads(p.read_text())
    return out


def save_records(files: dict) -> None:
    for p, items in files.items():
        p.write_text(json.dumps(items, ensure_ascii=False, indent=1))


def _state() -> dict:
    return json.loads(STATE.read_text()) if STATE.exists() else {}


def _save_state(s: dict) -> None:
    bot.STORE.mkdir(exist_ok=True)
    STATE.write_text(json.dumps(s))


# -------------------------------------------------------------- bir tur
def process(files: dict, ctx: bot.Context, now: dt.datetime) -> list[str]:
    """Bir tur: ESPN'den güncel durumu alır, kayıtları günceller, gönderilecek satırları döndürür."""
    msgs = {"recheck": [], "live": [], "settled": [], "ft": []}
    cache: dict = {}
    min_tier = _min_tier()
    for items in files.values():
        for x in items:
            if finished(x) or not x.get("espn_id"):
                continue
            ko = kickoff(x)
            if ko - now > dt.timedelta(minutes=WAKE_BEFORE_MIN):
                continue
            key = x.get("slug") or espn.SLUGS.get(x["div"]) or x["div"]
            try:
                e = next((e for e in bot._espn_day(key, ko.date(), cache) if e["id"] == x["espn_id"]), None)
            except Exception as err:
                print(f"[uyarı] ESPN {key}: {err}")
                continue
            if e is None:
                continue
            comp = x["div"]

            # 1) maça 1 saat kala yeniden kontrol
            if e["state"] == "pre" and not x.get("kontrol") and ko - now <= dt.timedelta(minutes=RECHECK_MIN):
                x["kontrol"] = True
                new = bot.predict_event(comp, e, ctx)
                if new:
                    old_pick, old_tier, old_pmax = x["pick"], x["tier"], max(x["p"])
                    old_tip, new_tip = kupon.ana_tahmin(x), new.get("tip")
                    note = None
                    if (old_tip or {}).get("sel") != (new_tip or {}).get("sel"):
                        note = (f"🔄 Tahmin değişti: {bot.pick_text(x) if old_tip else 'yok'} → <b>"
                                + (f"{bot.pick_text(new)}</b> (%{round(100 * new_tip['p'])})" if new_tip
                                   else "tahmin yok</b> (oran 1.30 altına düştü)"))
                    elif bot.TIER_ORDER[new["tier"]] > bot.TIER_ORDER[min_tier] >= bot.TIER_ORDER[old_tier]:
                        note = f"⚠️ Geri çekildi: güven %{round(100*old_pmax)} → %{round(100*max(new['p']))}"
                        x["geri_cekildi"] = True
                    elif max(new["p"]) < old_pmax - 0.07:
                        note = f"⚠️ Güven düştü: %{round(100*old_pmax)} → %{round(100*max(new['p']))}"
                    if note:
                        x["ilk"] = {"pick": old_pick, "p": x["p"], "score": x["score"], "tier": old_tier}
                        msgs["recheck"].append(f"{x['time_tr']}  {_line(x)}\n      {note}, yeni skor tahmini "
                                               f"{new['score'][0]}-{new['score'][1]}")
                    for k in ("score", "pick", "tier", "p", "over25", "btts", "xg", "odds", "odds_src", "bahis", "source", "tip"):
                        x[k] = new[k]

            # 2-3) canlı
            if e["state"] in LIVE_STATES and e["live_hg"] is not None:
                hg, ag = e["live_hg"], e["live_ag"]
                halftime = e["status"] == "STATUS_HALFTIME"
                tips = x.setdefault("canli", [])
                for t in tips:
                    if t.get("market") and t.get("kind") and t.get("hit") is None:
                        r = tip_result(tuple(t["kind"]), hg, ag, final=False)
                        if r is None:
                            t.pop("bekle", None)
                            continue
                        if t.get("bekle") != [hg, ag]:  # gol VAR ile iptal edilebilir: bir tur bekle
                            t["bekle"] = [hg, ag]
                            continue
                        t.pop("bekle", None)
                        if r is not None:
                            t["hit"] = r
                            mark = "✅ tuttu" if r else "❌ yattı"
                            msgs["settled"].append(f"{mark}: {_line(x, hg, ag)} — {t['market']} ({e['display_clock']})")
                done = {t["cp"] for t in tips}
                used = {t["market"] for t in tips}
                for label, at in CHECKPOINTS:
                    if label in done:
                        continue
                    if at is None:
                        due = halftime
                    else:  # geç kalınmışsa (ör. 85') artık anlamlı değil: atla
                        due = e["period"] >= 2 and at <= e["clock"] <= at + 10
                    if not due:
                        continue
                    try:
                        stats = espn.match_stats(key, e["id"])
                    except Exception:
                        stats = None
                    if stats:
                        stats["goals"] = hg + ag
                    elapsed = 45.0 if halftime else e["clock"]
                    xg_live = adjust_xg(x["xg"][0], x["xg"][1], stats, elapsed)
                    m = live_matrix(xg_live[0], xg_live[1], hg, ag, e["clock"],
                                    e["red_home"], e["red_away"], halftime)
                    ng = next_goal(*rates(xg_live[0], xg_live[1], e["clock"], e["red_home"], e["red_away"], halftime))
                    tip = next_tip(ng, hg, ag) if at is not None else best_tip(m, hg, ag, used)
                    rec = {"cp": label, "minute": round(e["clock"]), "score": [hg, ag], "market": None,
                           "stats": stats, "xg_live": [round(v, 2) for v in xg_live]}
                    if tip:
                        rec.update({"market": tip[0], "kind": list(tip[1]), "prob": round(tip[2], 3), "hit": None})
                        used.add(tip[0])
                        red = f" 🟥{e['red_home']}-{e['red_away']}" if (e["red_home"] or e["red_away"]) else ""
                        when = "Devre arası" if halftime else f"{round(e['clock'])}'"
                        fair = 1 / tip[2]
                        plain, iddaa = tip_plain(tuple(tip[1]), x, hg, ag)
                        st_line = ""
                        if stats:
                            h_, a_ = stats["home"], stats["away"]
                            st_line = (f"\n📈 <i>Şut {h_['shots']}–{a_['shots']} · "
                                       f"isabetli {h_['sot']}–{a_['sot']}</i>")
                        msgs["live"].append(
                            f"⏱ <b>{when}</b>{red} · {_line(x, hg, ag)}\n"
                            f"👉 <b>{bot._e(plain)}</b> · %{round(100 * tip[2])}\n"
                            f"      İddaa: {iddaa} · oran <b>{fair:.2f}</b> ve üstüyse değerli"
                            f"{st_line}")
                    tips.append(rec)
                    done.add(label)

            # 4) maç sonu
            if e["status"] in bot.CANCEL_STATUSES:
                x["iptal"] = e["status"]
                continue
            if e["completed"] and e["hg"] is not None:
                if e["status"] in bot.DONE_STATUSES:
                    try:
                        rs = espn.regulation_score(key, e["id"], e["home_espn"], e["away_espn"])
                    except Exception:
                        rs = None
                    if rs is None:
                        x["iptal"] = "90dk-skoru-belirsiz"
                        continue
                    hg, ag = rs
                    x["final"], x["final_note"] = [e["hg"], e["ag"]], ("pen." if e["status"] == "STATUS_FINAL_PEN" else "uzt.")
                else:
                    hg, ag = e["hg"], e["ag"]
                bot._grade(x, hg, ag)
                x["bitti"] = True
                for t in x.get("canli", []):
                    if t.get("market") and t.get("hit") is None:
                        t.pop("bekle", None)
                        t["hit"] = tip_result(tuple(t["kind"]), hg, ag, final=True)
                msgs["ft"].append(bot.result_block(x, hg, ag))
    out = []
    if msgs["recheck"]:
        out.append("🕐 <b>Maça 1 saat kala kontrol</b>\n" + "\n".join(msgs["recheck"]))
    if msgs["live"]:
        out.append("🔴 <b>Canlı tahmin</b>\n\n" + "\n\n".join(msgs["live"]))
    if msgs["settled"]:
        out.append("⚡ <b>Canlı tahmin sonucu</b>\n" + "\n".join(msgs["settled"]))
    if msgs["ft"]:
        out.append("🏁 <b>Maç sonu</b>\n\n" + "\n\n".join(msgs["ft"]))
    return out


def active(files: dict, now: dt.datetime) -> bool:
    """Yakında başlayacak ya da süren maç var mı?"""
    for items in files.values():
        for x in items:
            if not finished(x) and x.get("espn_id"):
                ko = kickoff(x)
                if ko - now <= dt.timedelta(minutes=WAKE_BEFORE_MIN) and now - ko <= dt.timedelta(hours=4):
                    return True
    return False


# ------------------------------------------------------------------ komutlar
HELP = ("🤖 <b>Komutlar</b>\n/bugun — günün tahminleri (güncel)\n/canli — süren maçlar ve canlı olasılıklar\n"
        "/karne — son 7 günün karnesi\n/id — chat id'n\n/yardim — bu mesaj\n\n"
        "<i>Bot maç saatlerinde açıktır ve hemen cevap verir; diğer saatlerde cevap gecikebilir "
        "(08:00–01:30 arası en geç yarım saat).</i>")


def cmd_live(files: dict, now: dt.datetime) -> str:
    cache, lines = {}, []
    for items in files.values():
        for x in items:
            if finished(x) or not x.get("espn_id") or kickoff(x) > now:
                continue
            key = x.get("slug") or espn.SLUGS.get(x["div"]) or x["div"]
            try:
                e = next((e for e in bot._espn_day(key, kickoff(x).date(), cache) if e["id"] == x["espn_id"]), None)
            except Exception:
                e = None
            if not e or e["state"] not in LIVE_STATES or e["live_hg"] is None:
                continue
            hg, ag = e["live_hg"], e["live_ag"]
            ht = e["status"] == "STATUS_HALFTIME"
            try:
                stats = espn.match_stats(key, e["id"])
            except Exception:
                stats = None
            xg_live = adjust_xg(x["xg"][0], x["xg"][1], stats, 45.0 if ht else e["clock"])
            m = live_matrix(xg_live[0], xg_live[1], hg, ag, e["clock"], e["red_home"], e["red_away"], ht)
            p = [_p(m, lambda i, j: i > j), _p(m, lambda i, j: i == j), _p(m, lambda i, j: i < j)]
            pg = goal_prob(m, hg, ag)
            block = (f"⏱ <b>{e['display_clock']}</b>  {_line(x, hg, ag)}\n"
                     + (f"📈 {stats_text(stats)}\n" if stats else "")
                     + f"1 %{round(100*p[0])} · X %{round(100*p[1])} · 2 %{round(100*p[2])} · "
                       f"kalan sürede gol %{round(100*pg)}")
            lines.append(block)
    return "🔴 <b>Süren maçlar</b>\n\n" + "\n\n".join(lines) if lines else "Şu an süren (takip edilen) maç yok."


def cmd_report(today: dt.date) -> str:
    items = []
    for d in range(1, 8):
        p = bot.STORE / f"{(today - dt.timedelta(days=d)).isoformat()}.json"
        if p.exists():
            items += [x for x in json.loads(p.read_text()) if x.get("result") is not None]
    if not items:
        return "Son 7 günde puanlanmış tahmin yok."
    return "🗓 <b>Son 7 gün</b>\n\n" + bot._summary(items)


def _reply(text: str, chat: str) -> None:
    try:
        telegram.send(text, chat=chat)
    except Exception as err:
        print(f"[uyarı] komut cevabı gönderilemedi: {str(err)[:120]}")


ACILIS = Path(__file__).resolve().parent.parent / "assets" / "acilis_ikili.mp4"


def handle_commands(files: dict, timeout: int, state: dict) -> int:
    """Telegram komutlarını okur ve cevaplar. Okunan komut sayısını döndürür."""
    allowed = set(telegram.chat_ids())
    if not os.environ.get("TELEGRAM_BOT_TOKEN") or not allowed:
        if timeout:
            time.sleep(timeout)
        return 0
    try:
        updates = telegram.get_updates(state.get("offset"), timeout)
    except Exception as err:
        print(f"[uyarı] Telegram okunamadı: {err}")
        time.sleep(min(timeout, 30))
        return 0
    n = 0
    for u in updates:
        state["offset"] = u["update_id"] + 1
        msg = u.get("message") or {}
        chat = str((msg.get("chat") or {}).get("id"))
        text = (msg.get("text") or "").strip().split("@")[0].split(" ")[0].lower()
        if not text.startswith("/"):
            continue
        if text == "/start":  # karşılama: açılış animasyonu + komutlar (listede değilse chat id)
            who = (msg.get("from") or {}).get("first_name") or ""
            cap = HELP if chat in allowed else (f"Merhaba {bot._e(who)}! Chat id'n: <code>{chat}</code>\n"
                                                "Tahminleri alabilmen için botun sahibine bu numarayı ilet.")
            try:
                telegram.send_animation(ACILIS, cap, chat)
            except Exception as err:
                print(f"[uyarı] açılış animasyonu gönderilemedi: {str(err)[:120]}")
                _reply(cap, chat)
            n += 1
            continue
        if text == "/id" or chat not in allowed:
            # listede olmayanlara yalnız kendi chat id'leri söylenir (eklenebilmeleri için)
            who = (msg.get("from") or {}).get("first_name") or ""
            if chat not in allowed:
                # not: Actions çıktıları public depoda herkese açık; chat id/ad yazdırılmaz
                reply = (f"Merhaba {bot._e(who)}! Chat id'n: <code>{chat}</code>\n"
                         "Tahminleri alabilmen için botun sahibine bu numarayı ilet.")
            else:
                reply = f"Chat id'n: <code>{chat}</code>"
            _reply(reply, chat)
            n += 1
            continue
        now = now_tr()
        if text in ("/bugun", "/bugün"):
            day = now.date()
            recs = [x for its in load_records([day]).values() for x in its]
            reply = bot.format_daily(recs, day, _min_tier())
        elif text in ("/canli", "/canlı"):
            reply = cmd_live(files, now)
        elif text == "/karne":
            reply = cmd_report(now.date())
        else:
            reply = HELP
        _reply(reply, chat)
        n += 1
    _save_state(state)
    return n


# ------------------------------------------------------------------- döngü
AKSAM = dt.time(18, 45)  # bu saatten sonra kuponlar güncel oranlarla bir kez tazelenir
AKSAM_BONUS = 16         # tazeleme için günlük kredi sınırının üstüne izin (~8 turnuva)
PRED_KEYS = ("score", "pick", "tier", "p", "over25", "btts", "xg", "odds", "odds_src", "bahis", "source")


def _coupon_sig(cs: list[dict]) -> list:
    return sorted((c["tur"], tuple((l["id"], l["sel"], round(l["odd"], 2)) for l in c["legs"])) for c in cs)


def evening_coupons(files: dict, p: Params, now: dt.datetime) -> str | None:
    """Akşam kupon tazelemesi: başlamamış maçların güncel oranlarıyla kuponları yeniden kurar.
    İçinde başlamış maç olan sabah kuponu korunur; kuponlar değişmediyse mesaj atılmaz."""
    day = now.date()
    log = bot.STORE / "gonderim.json"
    sent = json.loads(log.read_text()) if log.exists() else {}
    if now.time() < AKSAM or sent.get("aksam_kupon") == day.isoformat():
        return None
    sent["aksam_kupon"] = day.isoformat()  # hata olsa da bir kez denensin
    log.write_text(json.dumps(sent))
    ctx = bot.Context(p)
    ctx.oa.bonus = AKSAM_BONUS  # sabah sınırı doldurduysa da güncel oran alınabilsin
    preds = [x for x in bot.predict_day(p, day, ctx) if x["date_tr"] == day.isoformat()]
    if not preds:
        return None
    # güncel çok büro oranlarını kayıtlara da işle (maç öncesi kontrol bunları kullanır)
    fresh = {x["espn_id"]: x for x in preds if x.get("espn_id")}
    for items in files.values():
        for x in items:
            n = fresh.get(x.get("espn_id"))
            if n and x.get("result") is None and str(n.get("odds_src") or "").startswith("oddsapi"):
                x.update({k: n[k] for k in PRED_KEYS if k in n})
    saved = kupon.load(day.isoformat()) or []
    new = {c["tur"]: c for c in kupon.build(preds)}
    started = lambda c: any(kickoff(l) <= now for l in c["legs"])
    final = []
    for kind, *_ in kupon.KINDS:
        old = next((c for c in saved if c["tur"] == kind), None)
        if old and started(old):
            final.append(old)
        elif kind in new:
            final.append(new[kind])
        elif old:
            final.append(old)
    if not final or _coupon_sig(final) == _coupon_sig(saved):
        print("Akşam kupon tazelemesi: değişiklik yok, mesaj atılmadı.")
        return None
    kupon.save(day.isoformat(), final)
    parts = bot.coupons_section(final)
    parts[0] = parts[0].replace("🎟 <b>KUPONLAR</b>\n", "")
    head = (bot.update_head("kuponların") + f"🎟 <b>Akşam kuponları</b>\n📅 {bot.tr_date(day)} · güncel oranlarla\n"
            "<i>Oranlar tahmini İddaa oranıdır</i>")
    return "\n\n".join([head] + parts + ["<i>İstatistiksel tahmindir, bahis tavsiyesi değildir.</i>"])


def run(p: Params, max_minutes: float = 330, once: bool = False) -> None:
    start = time.monotonic()
    ctx = bot.Context(p)
    ctx.prefer_stored = True
    state = _state()
    while True:
        now = now_tr()
        files = load_records([now.date() - dt.timedelta(days=1), now.date()])
        try:
            msg = evening_coupons(files, p, now)
            if msg:
                telegram.send(msg)
        except Exception:
            traceback.print_exc()
        try:
            for text in process(files, ctx, now):
                telegram.send(text)
        except Exception:  # bir hata döngüyü (ve komutları) durdurmasın
            traceback.print_exc()
        save_records(files)
        is_active = active(files, now)
        elapsed = (time.monotonic() - start) / 60
        if once or not is_active or elapsed > max_minutes:
            handle_commands(files, 0, state)
            print(f"Döngü bitti: {'maç yok' if not is_active else 'süre doldu'} ({elapsed:.0f} dk)")
            return
        try:
            handle_commands(files, POLL_SEC, state)
        except Exception:
            traceback.print_exc()
            time.sleep(30)
