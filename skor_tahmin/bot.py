"""Günlük tahmin mesajı + sonuçlanan maçların karnesi.

Tahminler tahminler/YYYY-MM-DD.json dosyalarında saklanır (Türkiye saatine göre maç günü). Karne, sonucu açıklanmış ama henüz puanlanmamış tahminleri
football-data.co.uk sonuçlarıyla karşılaştırır.
"""
from __future__ import annotations

import datetime as dt
import html
import json
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd

from . import espn
from .data import load_fixtures, load_league
from .leagues import LEAGUES, current_season_end_year
from .model import DixonColes, Params
from .predict import TIERS, predict_match

ROOT = Path(__file__).resolve().parent.parent
STORE = ROOT / "tahminler"
TR = ZoneInfo("Europe/Istanbul")
UK = ZoneInfo("Europe/London")
FLAGS = {"T1": "🇹🇷", "E0": "🏴󠁧󠁢󠁥󠁮󠁧󠁿", "SP1": "🇪🇸", "D1": "🇩🇪", "I1": "🇮🇹", "F1": "🇫🇷", "N1": "🇳🇱", "P1": "🇵🇹"}
ICON = {name: icon for _, name, icon in TIERS}
TIER_ORDER = {name: i for i, (_, name, _) in enumerate(TIERS)}
FOOTER = "🟢 yüksek güven  🟡 orta  ⚪ düşük\n<i>İstatistiksel tahmindir, bahis tavsiyesi değildir.</i>"


def today_tr() -> dt.date:
    return dt.datetime.now(TR).date()


def _tr_kickoff(date: pd.Timestamp, time_str) -> tuple[dt.date, str]:
    """football-data saatleri İngiltere saatidir; Türkiye saatine çevir."""
    if not isinstance(time_str, str) or ":" not in time_str:
        return date.date(), "--:--"
    hh, mm = map(int, time_str.split(":")[:2])
    uk = dt.datetime(date.year, date.month, date.day, hh, mm, tzinfo=UK)
    tr = uk.astimezone(TR)
    return tr.date(), tr.strftime("%H:%M")


def _e(s) -> str:
    return html.escape(str(s), quote=False)


# ------------------------------------------------------------------ tahmin
def predict_rows(rows: pd.DataFrame, p: Params, ref_date: pd.Timestamp | None = None,
                 history: dict[str, pd.DataFrame] | None = None) -> list[dict]:
    """Fikstür satırlarını tahmin edip kaydedilecek sözlüklere çevirir."""
    out, models = [], {}
    for _, g in rows.iterrows():
        div = g["Div"]
        if div not in models:
            hist = history[div] if history else load_league(div)
            ref = ref_date or pd.Timestamp(today_tr())
            models[div] = DixonColes(p).fit(hist[hist["Date"] < ref], ref_date=ref)
        odds = {"H": g.get("AvgH"), "D": g.get("AvgD"), "A": g.get("AvgA")}
        odds = odds if all(pd.notna(v) for v in odds.values()) else None
        try:
            r = predict_match(models[div], g["HomeTeam"], g["AwayTeam"], odds)
        except KeyError as e:
            print(f"[atlandı] {e}")
            continue
        d_tr, t_tr = _tr_kickoff(g["Date"], g.get("Time"))
        out.append({
            "div": div, "date": g["Date"].strftime("%Y-%m-%d"), "date_tr": d_tr.isoformat(), "time_tr": t_tr,
            "home": r["home"], "away": r["away"],
            "score": list(r["score"]), "pick": r["pick"], "tier": r["tier"],
            "p": [round(float(x), 4) for x in (r["p_home"], r["p_draw"], r["p_away"])],
            "over25": round(r["over25"], 4), "btts": round(r["btts"], 4),
            "xg": [round(r["xg_home"], 2), round(r["xg_away"], 2)],
            "odds": [round(float(odds[k]), 2) for k in "HDA"] if odds else None,
            "low_data": bool(r["low_data"]),
            "espn_id": g.get("espn_id") if isinstance(g.get("espn_id"), str) else None,
            "result": None,
        })
    return out


def save_predictions(preds: list[dict]) -> list[Path]:
    """Maç tarihine göre dosyalara yazar; puanlanmış kayıtlara dokunmaz."""
    STORE.mkdir(exist_ok=True)
    by_day: dict[str, list[dict]] = {}
    for x in preds:
        by_day.setdefault(x["date_tr"], []).append(x)
    paths = []
    for day, items in by_day.items():
        path = STORE / f"{day}.json"
        old = json.loads(path.read_text()) if path.exists() else []
        key = lambda x: (x["div"], x["home"], x["away"])
        merged = {key(x): x for x in old}
        for x in items:
            if key(x) not in merged or merged[key(x)].get("result") is None:
                merged[key(x)] = x
        path.write_text(json.dumps(sorted(merged.values(), key=lambda x: (x["time_tr"], x["div"])),
                                   ensure_ascii=False, indent=1))
        paths.append(path)
    return paths


def format_daily(preds: list[dict], day: dt.date, min_tier: str = "düşük") -> str:
    head = f"⚽ <b>Günün Tahminleri — {day:%d.%m.%Y}</b>"
    if not preds:
        return head + "\n\nBugün takip edilen liglerde maç yok (ya da fikstür henüz yayınlanmadı)."
    shown = [x for x in preds if TIER_ORDER[x["tier"]] <= TIER_ORDER[min_tier]]
    parts = [head]
    for div in LEAGUES:
        games = sorted([x for x in shown if x["div"] == div], key=lambda x: x["time_tr"])
        if not games:
            continue
        lines = [f"{FLAGS.get(div, '')} <b>{_e(LEAGUES[div])}</b>"]
        for x in games:
            p1, px, p2 = (round(100 * v) for v in x["p"])
            lines.append(
                f"{ICON[x['tier']]} {x['time_tr']}  {_e(x['home'])} <b>{x['score'][0]}-{x['score'][1]}</b> {_e(x['away'])}\n"
                f"      1 %{p1} · X %{px} · 2 %{p2} | 2.5Ü %{round(100*x['over25'])} | KG %{round(100*x['btts'])}"
                + ("  ⚠️ az veri" if x["low_data"] else ""))
        parts.append("\n".join(lines))
    hidden = len(preds) - len(shown)
    if hidden:
        parts.append(f"<i>{hidden} maç güven eşiğinin altında kaldığı için gösterilmedi.</i>")
    parts.append(FOOTER)
    return "\n\n".join(parts)


def _espn_day(div: str, day: dt.date, cache: dict) -> list[dict]:
    """ESPN günü ABD saatine göre olduğu için komşu günlerle birlikte çekip kimliğe göre birleştirir."""
    out = {}
    for d in (day - dt.timedelta(days=1), day, day + dt.timedelta(days=1)):
        if (div, d) not in cache:
            cache[(div, d)] = espn.events(div, d)
        for e in cache[(div, d)]:
            out[e["id"]] = e
    return list(out.values())


def fixtures_for(day: dt.date) -> pd.DataFrame:
    """Günün maçları: ESPN'den (Türkiye saatine göre o gün), oranlar football-data'dan."""
    try:
        odds = load_fixtures(list(LEAGUES), refresh_hours=1)
    except Exception as e:  # oran yoksa da tahmin yapılır
        print(f"[uyarı] football-data fikstür/oran alınamadı: {e}")
        odds = pd.DataFrame()
    names, rows, cache = espn.load_names(), [], {}
    for div in LEAGUES:
        try:
            evs = _espn_day(div, day, cache)
        except Exception as e:
            print(f"[uyarı] ESPN {div} alınamadı: {e}")
            continue
        teams = None
        for e in evs:
            if e["kickoff"].tz_convert(TR).date() != day or e["state"] != "pre":
                continue
            if teams is None:
                fd = load_league(div, n_seasons=2)
                teams = sorted(set(fd["HomeTeam"]) | set(fd["AwayTeam"]))
            h, sh = espn.to_fd(div, e["home_espn"], teams, names)
            a, sa = espn.to_fd(div, e["away_espn"], teams, names)
            if not h or not a:
                print(f"[atlandı] isim eşleşmedi: {e['home_espn']} - {e['away_espn']}")
                continue
            if min(sh, sa) < 1.0:
                print(f"[uyarı] benzerlikle eşleşti: {e['home_espn']}→{h}, {e['away_espn']}→{a}")
            uk = e["kickoff"].tz_convert(UK)
            row = {"Div": div, "Date": pd.Timestamp(uk.date()), "Time": uk.strftime("%H:%M"),
                   "HomeTeam": h, "AwayTeam": a, "espn_id": e["id"]}
            if not odds.empty:
                m = odds[(odds["Div"] == div) & (odds["HomeTeam"] == h) & (odds["AwayTeam"] == a)]
                if not m.empty:
                    for c in ("AvgH", "AvgD", "AvgA"):
                        row[c] = m.iloc[0].get(c)
            rows.append(row)
    if rows:
        return pd.DataFrame(rows)
    # ESPN tamamen başarısız olursa football-data fikstürüne dön
    return odds[odds["Div"].isin(list(LEAGUES))] if not odds.empty else odds


def run_daily(p: Params, day: dt.date | None = None, min_tier: str = "düşük") -> str:
    day = day or today_tr()
    fx = fixtures_for(day)
    preds = predict_rows(fx, p) if not fx.empty else []
    if preds:
        save_predictions(preds)
    todays = [x for x in preds if x["date_tr"] == day.isoformat()]
    return format_daily(todays, day, min_tier)


# ------------------------------------------------------------------- karne
def _outcome(hg: int, ag: int) -> str:
    return "1" if hg > ag else ("X" if hg == ag else "2")


def _grade(x: dict, hg: int, ag: int) -> None:
    x["result"] = [hg, ag]
    x["hit_1x2"] = x["pick"] == _outcome(hg, ag)
    x["hit_score"] = x["score"] == [hg, ag]
    x["hit_ou"] = (x["over25"] > 0.5) == (hg + ag >= 3)
    x["hit_btts"] = (x["btts"] > 0.5) == (hg > 0 and ag > 0)


def grade_pending(today: dt.date | None = None) -> list[dict]:
    """Sonucu çıkmış, puanlanmamış tahminleri puanlar. Yeni puanlananları döndürür."""
    today = today or today_tr()
    newly, results_cache, espn_cache = [], {}, {}
    for path in sorted(STORE.glob("20*.json")):
        items = json.loads(path.read_text())
        changed = False
        for x in items:
            if x.get("result") is not None or x.get("iptal") or x["date_tr"] >= today.isoformat():
                continue
            if x.get("espn_id"):
                try:
                    evs = _espn_day(x["div"], dt.date.fromisoformat(x["date_tr"]), espn_cache)
                    e = next((e for e in evs if e["id"] == x["espn_id"]), None)
                except Exception as err:
                    print(f"[uyarı] ESPN sonucu alınamadı: {err}")
                    e = None
                if e and e["completed"] and e["hg"] is not None:
                    _grade(x, e["hg"], e["ag"])
                    newly.append(x)
                    changed = True
                    continue
                if e and e["status"] in ("STATUS_POSTPONED", "STATUS_CANCELED", "STATUS_ABANDONED"):
                    x["iptal"] = e["status"]
                    changed = True
                    continue
            d = pd.Timestamp(x["date"])
            ck = (x["div"], current_season_end_year(d.date()))
            if ck not in results_cache:
                results_cache[ck] = load_league(x["div"], n_seasons=1, end_year=ck[1], refresh_hours=1)
            df = results_cache[ck]
            row = df[(df["Date"] == d) & (df["HomeTeam"] == x["home"]) & (df["AwayTeam"] == x["away"])]
            if row.empty:
                continue
            _grade(x, int(row.iloc[0]["FTHG"]), int(row.iloc[0]["FTAG"]))
            newly.append(x)
            changed = True
        if changed:
            path.write_text(json.dumps(items, ensure_ascii=False, indent=1))
    return newly


def _summary(items: list[dict]) -> str:
    n = len(items)
    pct = lambda k: f"{sum(x[k] for x in items)}/{n} (%{round(100 * sum(x[k] for x in items) / n)})"
    lines = [f"1X2: <b>{pct('hit_1x2')}</b>", f"Tam skor: {pct('hit_score')}",
             f"2.5 Alt/Üst: {pct('hit_ou')}", f"KG Var/Yok: {pct('hit_btts')}"]
    by = []
    for _, name, icon in TIERS:
        t = [x for x in items if x["tier"] == name]
        if t:
            h = sum(x["hit_1x2"] for x in t)
            by.append(f"{icon} {name}: {h}/{len(t)} (%{round(100 * h / len(t))})")
    if by:
        lines.append("Güvene göre 1X2: " + " · ".join(by))
    return "\n".join(lines)


def format_report(items: list[dict]) -> str | None:
    if not items:
        return None
    days = sorted({x["date_tr"] for x in items})
    rng = (f"{dt.date.fromisoformat(days[0]):%d.%m}" if len(days) == 1 else
           f"{dt.date.fromisoformat(days[0]):%d.%m} – {dt.date.fromisoformat(days[-1]):%d.%m}")
    parts = [f"📋 <b>Karne — {rng} maçları</b>"]
    for div in LEAGUES:
        games = [x for x in items if x["div"] == div]
        if not games:
            continue
        lines = [f"{FLAGS.get(div, '')} <b>{_e(LEAGUES[div])}</b>"]
        for x in sorted(games, key=lambda x: (x["date_tr"], x["time_tr"])):
            mark = "✅" if x["hit_1x2"] else "❌"
            star = " 🎯" if x["hit_score"] else ""
            lines.append(f"{mark} {_e(x['home'])} <b>{x['result'][0]}-{x['result'][1]}</b> {_e(x['away'])}"
                         f"  <i>(tahmin {x['score'][0]}-{x['score'][1]}, {x['pick']})</i>{star}")
        parts.append("\n".join(lines))
    parts.append(_summary(items))
    parts.append("✅/❌ = 1X2 tuttu mu · 🎯 = tam skor bildi")
    return "\n\n".join(parts)


def weekly_due(today: dt.date | None = None) -> str | None:
    """Geçen haftanın (Pzt–Paz) karnesi: o haftanın tüm maçları puanlanınca ya da
    en geç perşembe günü bir kez gönderilir. Gönderilen haftalar kayıt altında tutulur."""
    today = today or today_tr()
    start = today - dt.timedelta(days=today.weekday() + 7)
    end = start + dt.timedelta(days=6)
    log_path = STORE / "haftalik.json"
    sent = json.loads(log_path.read_text()) if log_path.exists() else []
    if start.isoformat() in sent:
        return None
    items = []
    for path in STORE.glob("20*.json"):
        for x in json.loads(path.read_text()):
            if start.isoformat() <= x["date_tr"] <= end.isoformat() and not x.get("iptal"):
                items.append(x)
    if not items:
        return None
    graded = [x for x in items if x.get("result") is not None]
    if len(graded) < len(items) and today.weekday() < 3:
        return None  # sonuçların gelmesini bekle (en geç perşembe)
    if not graded:
        return None
    sent.append(start.isoformat())
    log_path.write_text(json.dumps(sent))
    return (f"📊 <b>Haftalık Karne — {start:%d.%m} – {end:%d.%m}</b>\n"
            f"{len(graded)} maç puanlandı\n\n" + _summary(graded))
