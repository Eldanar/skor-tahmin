#!/usr/bin/env python3
"""Skor Tahmin — Türkiye ve Avrupa ligleri için maç skoru tahmin botu.

Kullanım örnekleri:
  python tahmin.py fikstur                     # önümüzdeki maçlar (tüm ligler)
  python tahmin.py fikstur --lig T1 E0
  python tahmin.py mac T1 Galatasaray Fenerbahce
  python tahmin.py mac T1 Galatasaray Fenerbahce --oran 2.10 3.40 3.30
  python tahmin.py guc T1                      # takım güç sıralaması
  python tahmin.py test --ayarla               # geriye dönük test + parametre ayarı
  python tahmin.py gunluk [--gonder]           # günün tahminleri (Telegram'a)
  python tahmin.py karne  [--gonder]           # sonuçlanan maçların karnesi
  python tahmin.py canli  [--dongu]            # canlı takip (maç saatlerinde)
"""
from __future__ import annotations

import argparse
import datetime as dt
import itertools
import json
import sys
from pathlib import Path

import pandas as pd

from skor_tahmin.backtest import evaluate, market_only, walk_forward
from skor_tahmin.data import load_fixtures, load_league
from skor_tahmin.leagues import LEAGUES, current_season_end_year, resolve
from skor_tahmin.model import DixonColes, Params
from skor_tahmin.predict import format_match, predict_match

CONFIG = Path(__file__).resolve().parent / "config.json"


def load_params() -> Params:
    if CONFIG.exists():
        return Params(**json.loads(CONFIG.read_text()))
    return Params()


def fit_league(div: str, p: Params) -> DixonColes:
    df = load_league(div)
    return DixonColes(p).fit(df, ref_date=pd.Timestamp.today().normalize())


def odds_of(row) -> dict | None:
    o = {"H": row.get("AvgH"), "D": row.get("AvgD"), "A": row.get("AvgA")}
    return o if all(pd.notna(v) for v in o.values()) else None


# ------------------------------------------------------------------ komutlar
def cmd_fikstur(a):
    p = load_params()
    divs = [resolve(x) for x in a.lig] if a.lig else list(LEAGUES)
    fx = load_fixtures(divs)
    if fx.empty:
        print("Seçilen liglerde fixtures.csv içinde yaklaşan maç yok.\n"
              "football-data.co.uk listeyi genelde hafta içi günceller; "
              "tek maç için: python tahmin.py mac T1 EvSahibi Deplasman")
        return
    models, rows = {}, []
    for _, g in fx.iterrows():
        div = g["Div"]
        if div not in models:
            models[div] = fit_league(div, p)
        try:
            r = predict_match(models[div], g["HomeTeam"], g["AwayTeam"], odds_of(g))
        except KeyError as e:
            print(f"[atlandı] {e}")
            continue
        hdr = f"{LEAGUES[div]} · {g['Date']:%d.%m.%Y} {g.get('Time', '') or ''}"
        print(format_match(r, hdr))
        print()
        rows.append({"Lig": div, "Tarih": g["Date"].date(), "Ev": r["home"], "Dep": r["away"],
                     "Skor": f"{r['score'][0]}-{r['score'][1]}",
                     "1": round(r["p_home"], 3), "X": round(r["p_draw"], 3), "2": round(r["p_away"], 3),
                     "2.5Ü": round(r["over25"], 3), "KG": round(r["btts"], 3),
                     "xG_ev": round(r["xg_home"], 2), "xG_dep": round(r["xg_away"], 2)})
    if a.csv and rows:
        pd.DataFrame(rows).to_csv(a.csv, index=False)
        print(f"CSV yazıldı: {a.csv}")


def cmd_mac(a):
    p = load_params()
    div = resolve(a.lig)
    model = fit_league(div, p)
    odds = dict(zip("HDA", a.oran)) if a.oran else None
    r = predict_match(model, a.ev, a.dep, odds)
    print(format_match(r, LEAGUES[div]))
    if a.matris:
        m = pd.DataFrame(r["matrix"][:6, :6] * 100, index=[f"{r['home'][:10]} {i}" for i in range(6)],
                         columns=[f"{j}" for j in range(6)])
        print("\n  Skor olasılık matrisi (%, satır=ev, sütun=deplasman):")
        print(m.round(1).to_string())


def cmd_guc(a):
    div = resolve(a.lig)
    model = fit_league(div, load_params())
    cur = load_league(div, n_seasons=1)
    teams = set(cur["HomeTeam"]) | set(cur["AwayTeam"])
    r = model.ratings()
    r = r[r["Takım"].isin(teams)].reset_index(drop=True)
    r.index += 1
    print(f"{LEAGUES[div]} — güç sıralaması (0 = model ortalaması)\n"
          f"Ev sahibi avantajı: +{model.home:.2f} (log), rho={model.rho:.3f}")
    print(r.round(3).to_string())


def cmd_test(a):
    divs = [resolve(x) for x in a.lig] if a.lig else list(LEAGUES)
    end = current_season_end_year()
    tune_year, test_years = end - 2, [end - 1, end]
    p = load_params()

    if a.ayarla:
        print(f"Parametre ayarı {tune_year - 1}/{tune_year % 100} sezonunda yapılıyor ...")
        best = None
        for xi, alpha in itertools.product([0.0015, 0.0025, 0.004], [1.0, 0.6, 0.3]):
            pp = Params(xi=xi, alpha=alpha)
            recs = sum((walk_forward(d, tune_year, pp) for d in divs), [])
            for mw in (0.0, 0.25, 0.5, 0.75, 0.9):
                s = evaluate(recs, mw)
                print(f"  xi={xi:<7} alpha={alpha:<4} piyasa={mw:<5} RPS={s['RPS']:.4f} "
                      f"LogLoss={s['LogLoss']:.4f} 1X2=%{s['1X2 isabet %']:.1f} skor=%{s['Tam skor %']:.1f}")
                if best is None or s["RPS"] < best[0]:
                    best = (s["RPS"], Params(xi=xi, alpha=alpha, market_w=mw))
        p = best[1]
        CONFIG.write_text(json.dumps(p.__dict__, indent=2))
        print(f"\nEn iyi: {p}  → {CONFIG.name} dosyasına yazıldı\n")

    for y in test_years:
        print(f"=== Test sezonu {y - 1}/{y % 100} (ayardan bağımsız, haftalık walk-forward) ===")
        all_recs = []
        table = []
        for d in divs:
            recs = walk_forward(d, y, p)
            all_recs += recs
            if recs:
                s = evaluate(recs, p.market_w)
                table.append({"Lig": d, **s})
        table.append({"Lig": "TOPLAM", **evaluate(all_recs, p.market_w)})
        print(pd.DataFrame(table).round(3).to_string(index=False))
        mo = market_only(all_recs)
        mm = evaluate(all_recs, 0.0)
        print(f"  Karşılaştırma → sadece model: RPS {mm['RPS']:.4f}, 1X2 %{mm['1X2 isabet %']:.1f} | "
              f"sadece piyasa: RPS {mo['RPS']:.4f}, 1X2 %{mo['1X2 isabet %']:.1f}\n")


def parse_date(s: str) -> dt.date:
    """'2026-12-19', '19.12.2026', '19/12/2026' veya '19.12' kabul eder."""
    s = s.strip()
    for fmt in ("%Y-%m-%d", "%d.%m.%Y", "%d/%m/%Y", "%d-%m-%Y"):
        try:
            return dt.datetime.strptime(s, fmt).date()
        except ValueError:
            pass
    try:
        d = dt.datetime.strptime(s, "%d.%m").date()
        return d.replace(year=dt.date.today().year)
    except ValueError:
        raise SystemExit(f"Tarih anlaşılamadı: {s!r}. Örnek: 19.12.2026 veya 2026-12-19")


def cmd_gunluk(a):
    from skor_tahmin import bot, telegram
    day = parse_date(a.tarih) if a.tarih else bot.today_tr()
    log = bot.STORE / "gonderim.json"
    sent = json.loads(log.read_text()) if log.exists() else {}
    if a.gonder and not a.zorla and sent.get("gunluk") == day.isoformat():
        print(f"{day} günlük mesajı zaten gönderildi (yedek zamanlama); atlanıyor.")
        return
    msg = bot.run_daily(load_params(), day, a.min_guven)
    if sent.get("gunluk") == day.isoformat():
        msg = bot.update_head("tahmin mesajının") + msg
    telegram.send(msg, a.gonder)
    if a.gonder:
        bot.STORE.mkdir(exist_ok=True)
        log.write_text(json.dumps({**sent, "gunluk": day.isoformat()}))


def cmd_kupon(a):
    from skor_tahmin import bot, telegram
    day = parse_date(a.tarih) if a.tarih else bot.today_tr()
    telegram.send(bot.run_coupons(load_params(), day), a.gonder)


def cmd_karne(a):
    from skor_tahmin import bot, telegram
    from skor_tahmin import kupon
    items = bot.grade_pending()
    msg = bot.format_report(items, kupon.grade(bot.all_records()))
    if msg:
        telegram.send(msg, a.gonder)
    else:
        print("Yeni sonuçlanan tahmin yok.")
    weekly = bot.weekly_due()
    if weekly:
        telegram.send(weekly, a.gonder)


def cmd_canli(a):
    from skor_tahmin import canli
    canli.run(load_params(), max_minutes=a.sure, once=not a.dongu)


def cmd_oran_test(a):
    """The Odds API bağlantı testi: anahtar, kota, turnuva eşlemesi, örnek maçlar."""
    from skor_tahmin import bot, espn, oddsapi
    oa = oddsapi.OddsAPI()
    if not oa.enabled:
        print("ODDS_API_KEY tanımlı değil. GitHub'da Settings → Secrets → Actions altına ekleyin.")
        return
    try:
        sports = oa.sports()
    except Exception as e:
        print(f"Bağlantı/anahtar hatası: {e}")
        return
    print(f"Anahtar çalışıyor. Futbol turnuvası sayısı: {sum(k.startswith('soccer_') for k in sports)}")
    print("\nTurnuva eşlemesi:")
    for comp in list(LEAGUES) + list(espn.CUPS):
        sk = oa.sport_key(comp)
        active = sports.get(sk, {}).get("active") if sk else None
        print(f"  {comp:22} → {sk or 'YOK'}{'' if sk is None else (' (aktif)' if active else ' (şu an pasif)')}")
    day = bot.today_tr()
    comps = [resolve(a.lig)] if a.lig and a.lig.upper() in LEAGUES else ([a.lig] if a.lig else list(espn.CUPS) + list(LEAGUES))
    for comp in comps:
        evs = [e for d in (day, day + dt.timedelta(days=1)) for e in espn.events(comp, d) if e["state"] == "pre"]
        if not evs:
            continue
        print(f"\nÖrnek: {comp} ({len(evs)} maç) — 2 kredi harcanır")
        got = oa.events(comp, day)
        print(f"  The Odds API'den gelen maç: {len(got)}")
        for e in evs[:12]:
            m = oddsapi.match_event(e, got)
            esp = e.get("odds") or {}
            if m:
                o = m["odds"]
                print(f"  ✓ {e['home_espn']} - {e['away_espn']}  ←  {m['home']} - {m['away']} | {o['books']} büro | "
                      f"adil oran {o['H']:.2f} {o['D']:.2f} {o['A']:.2f}"
                      + (f" | ESPN {esp.get('H')} {esp.get('D')} {esp.get('A')}" if esp else ""))
            else:
                print(f"  ✗ {e['home_espn']} - {e['away_espn']}  (eşleşmedi)")
        break
    print(f"\nKota: {oddsapi._quota()}")


def cmd_isim(a):
    from skor_tahmin import espn
    names = espn.load_names()
    for div in ([resolve(x) for x in a.lig] if a.lig else list(LEAGUES)):
        fd = load_league(div, n_seasons=1)
        m = espn.learn_names(div, fd)
        names[div] = dict(sorted({**names.get(div, {}), **m}.items()))
        teams = set(fd["HomeTeam"]) | set(fd["AwayTeam"])
        missing = sorted(teams - set(names[div].values()))
        print(f"{div}: {len(m)} isim eşleşti" + (f", eşleşmeyen: {missing}" if missing else ""))
    espn.NAMES_FILE.write_text(json.dumps(names, ensure_ascii=False, indent=1))
    print(f"Yazıldı: {espn.NAMES_FILE}")


def cmd_chatid(a):
    from skor_tahmin import telegram
    ids = telegram.find_chat_ids()
    if not ids:
        print("Hiç mesaj bulunamadı. Telegram'da botuna /start yaz, sonra tekrar çalıştır.")
    for cid, name in ids:
        print(f"TELEGRAM_CHAT_ID = {cid}   ← {name}")


def main(argv=None):
    ap = argparse.ArgumentParser(description="Maç skoru tahmin botu")
    sub = ap.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("fikstur", help="yaklaşan maçları tahmin et")
    s.add_argument("--lig", nargs="*", help=f"lig kodları ({', '.join(LEAGUES)})")
    s.add_argument("--csv", help="sonuçları CSV'ye yaz")
    s.set_defaults(f=cmd_fikstur)

    s = sub.add_parser("mac", help="tek maç tahmini")
    s.add_argument("lig")
    s.add_argument("ev")
    s.add_argument("dep")
    s.add_argument("--oran", nargs=3, type=float, metavar=("1", "X", "2"), help="bahis oranları (opsiyonel)")
    s.add_argument("--matris", action="store_true", help="skor olasılık matrisini göster")
    s.set_defaults(f=cmd_mac)

    s = sub.add_parser("guc", help="takım güç sıralaması")
    s.add_argument("lig")
    s.set_defaults(f=cmd_guc)

    s = sub.add_parser("test", help="geriye dönük test")
    s.add_argument("--lig", nargs="*")
    s.add_argument("--ayarla", action="store_true", help="parametreleri önceki sezonda ayarla")
    s.set_defaults(f=cmd_test)

    s = sub.add_parser("gunluk", help="günün tahminlerini üret, kaydet, (Telegram'a) gönder")
    s.add_argument("--gonder", action="store_true", help="Telegram'a gönder")
    s.add_argument("--tarih", help="YYYY-AA-GG (varsayılan: bugün, Türkiye saati)")
    s.add_argument("--min-guven", default="düşük", choices=["yüksek", "orta", "düşük"],
                   help="bu güvenin altındaki maçları mesajda gösterme")
    s.add_argument("--zorla", action="store_true", help="bugün gönderilmiş olsa da yeniden gönder")
    s.set_defaults(f=cmd_gunluk)

    s = sub.add_parser("kupon", help="başlamamış maçlardan günün kuponlarını üret ve gönder")
    s.add_argument("--gonder", action="store_true")
    s.add_argument("--tarih")
    s.set_defaults(f=cmd_kupon)

    s = sub.add_parser("karne", help="sonuçlanan tahminleri puanla ve karne gönder")
    s.add_argument("--gonder", action="store_true")
    s.set_defaults(f=cmd_karne)

    s = sub.add_parser("canli", help="canlı takip: 1 saat kala kontrol, canlı tahmin, maç sonu, komutlar")
    s.add_argument("--dongu", action="store_true", help="maç kalmayana kadar ~3 dakikada bir tekrarla")
    s.add_argument("--sure", type=float, default=330, help="en fazla kaç dakika çalışsın")
    s.set_defaults(f=cmd_canli)

    s = sub.add_parser("oran-test", help="The Odds API bağlantı testi (ODDS_API_KEY gerekli)")
    s.add_argument("--lig", help="denenecek turnuva (ör. T1, uefa.europa.conf); boş = bugün maçı olan ilk kupa")
    s.set_defaults(f=cmd_oran_test)

    s = sub.add_parser("isim-esle", help="ESPN→football-data takım adı tablosunu yeniden üret (sezon başında)")
    s.add_argument("--lig", nargs="*")
    s.set_defaults(f=cmd_isim)

    s = sub.add_parser("chatid", help="Telegram chat id'ni bul (TELEGRAM_BOT_TOKEN gerekli)")
    s.set_defaults(f=cmd_chatid)

    a = ap.parse_args(argv)
    a.f(a)


if __name__ == "__main__":
    sys.exit(main())
