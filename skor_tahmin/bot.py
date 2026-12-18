"""Günlük tahmin mesajı + sonuçlanan maçların karnesi.

Tahminler tahminler/YYYY-MM-DD.json dosyalarında saklanır (Türkiye saatine göre maç günü).
Fikstür ve sonuçlar ESPN'den; bahis oranları önce football-data.co.uk'den (çok şirketin
ortalaması), yoksa ESPN'den (DraftKings) alınır.

Lig maçları: Dixon-Coles modeli + oranlar.
Kupa / Avrupa maçları: iki takım aynı ligdense model + oranlar; değilse (farklı ligler,
alt lig takımı) yalnız oranlardan skor dağılımı. Kupa tahminleri 90 dakika içindir.
"""
from __future__ import annotations

import datetime as dt
import html
import json
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd

from . import analiz, espn, kupon
from .oddsapi import OddsAPI
from .adlar import display
from .data import load_fixtures, load_league
from .leagues import LEAGUES, current_season_end_year
from .model import DixonColes, Params
from .predict import TIERS, predict_market, predict_match, tier_of

ROOT = Path(__file__).resolve().parent.parent
STORE = ROOT / "tahminler"
TR = ZoneInfo("Europe/Istanbul")
UK = ZoneInfo("Europe/London")
FLAGS = {"T1": "🇹🇷", "E0": "🏴󠁧󠁢󠁥󠁮󠁧󠁿", "SP1": "🇪🇸", "D1": "🇩🇪", "I1": "🇮🇹", "F1": "🇫🇷", "N1": "🇳🇱", "P1": "🇵🇹"}
ORDER = list(LEAGUES) + list(espn.CUPS)
ICON = {name: icon for _, name, icon in TIERS}
TIER_ORDER = {name: i for i, (_, name, _) in enumerate(TIERS)}
MARKET_ICON = "📈"
DONE_STATUSES = ("STATUS_FINAL_AET", "STATUS_FINAL_PEN")
CANCEL_STATUSES = ("STATUS_POSTPONED", "STATUS_CANCELED", "STATUS_ABANDONED")


def today_tr() -> dt.date:
    return dt.datetime.now(TR).date()


def comp_title(key: str) -> tuple[str, str]:
    if key in LEAGUES:
        return FLAGS.get(key, ""), LEAGUES[key]
    name, flag = espn.CUPS.get(key, (key, "⚽"))
    return flag, name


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


def _num(v):
    return None if v is None or (isinstance(v, float) and pd.isna(v)) else v


def _record(**kw) -> dict:
    rec = _record_base(**kw)
    rec["tip"] = kupon.ana_tahmin(rec)
    if rec["tip"]:
        rec["tier"] = tier_of(rec["tip"]["p"])[0]
    return rec


def _record_base(*, comp: str, slug: str | None, date_uk: dt.date, date_tr: dt.date, time_tr: str,
            home: str, away: str, home_disp: str, away_disp: str, r: dict,
            odds: dict | None, source: str, espn_id: str | None, cup: bool,
            odds_src: str | None = None) -> dict:
    return {
        "div": comp, "slug": slug, "cup": cup, "source": source,
        "date": date_uk.isoformat(), "date_tr": date_tr.isoformat(), "time_tr": time_tr,
        "home": home, "away": away, "home_disp": home_disp, "away_disp": away_disp,
        "score": list(r["score"]), "pick": r["pick"], "tier": r["tier"],
        "p": [round(float(x), 4) for x in (r["p_home"], r["p_draw"], r["p_away"])],
        "over25": round(r["over25"], 4), "btts": round(r["btts"], 4),
        "xg": [round(r["xg_home"], 2), round(r["xg_away"], 2)],
        "odds": [round(float(odds[k]), 2) for k in "HDA"] if odds else None,
        "odds_src": odds_src if odds else None,
        "bahis": _bahis(odds),
        "low_data": bool(r.get("low_data")),
        "espn_id": espn_id,
        "result": None,
    }


def _bahis(odds: dict | None) -> dict | None:
    """Mesajda gösterilecek ve kuponda kullanılacak gerçek bahis oranları.
    The Odds API'de büroların ortalama oranı ('raw'), diğer kaynaklarda doğrudan oranlar."""
    if not odds:
        return None
    raw = odds.get("raw") or odds
    keys = {"1": "H", "X": "D", "2": "A", "ust": "O", "alt": "U"}
    out = {k: round(float(raw[v]), 2) for k, v in keys.items() if raw.get(v) and float(raw[v]) > 1}
    return out or None


class Models:
    """Lig modellerini bir kez kurup paylaşır."""

    def __init__(self, p: Params, ref_date: pd.Timestamp | None = None,
                 history: dict[str, pd.DataFrame] | None = None):
        self.p, self.ref, self.history, self._m = p, ref_date, history, {}

    def __getitem__(self, div: str) -> DixonColes:
        if div not in self._m:
            hist = self.history[div] if self.history else load_league(div)
            ref = self.ref or pd.Timestamp(today_tr())
            self._m[div] = DixonColes(self.p).fit(hist[hist["Date"] < ref], ref_date=ref)
        return self._m[div]


# ------------------------------------------------------------- lig maçları
def predict_rows(rows: pd.DataFrame, p: Params, ref_date: pd.Timestamp | None = None,
                 history: dict[str, pd.DataFrame] | None = None, models: Models | None = None) -> list[dict]:
    """Lig fikstür satırlarını (football-data biçimi) tahmin edip kayıtlara çevirir."""
    models = models or Models(p, ref_date, history)
    out = []
    for _, g in rows.iterrows():
        div = g["Div"]
        odds = {"H": _num(g.get("AvgH")), "D": _num(g.get("AvgD")), "A": _num(g.get("AvgA"))}
        odds = odds if all(v is not None for v in odds.values()) else None
        try:
            r = predict_match(models[div], g["HomeTeam"], g["AwayTeam"], odds)
        except KeyError as e:
            print(f"[atlandı] {e}")
            continue
        d_tr, t_tr = _tr_kickoff(g["Date"], g.get("Time"))
        eid = g.get("espn_id")
        out.append(_record(
            comp=div, slug=espn.SLUGS.get(div), date_uk=g["Date"].date(), date_tr=d_tr, time_tr=t_tr,
            home=r["home"], away=r["away"],
            home_disp=display(div, r["home"], _num(g.get("HomeEspn"))),
            away_disp=display(div, r["away"], _num(g.get("AwayEspn"))),
            r=r, odds=odds, source="model+oran" if odds else "model",
            espn_id=eid if isinstance(eid, str) else None, cup=False))
    return out


def _espn_day(key: str, day: dt.date, cache: dict) -> list[dict]:
    """ESPN günü ABD saatine göre olduğu için komşu günlerle birlikte çekip kimliğe göre birleştirir."""
    out = {}
    for d in (day - dt.timedelta(days=1), day, day + dt.timedelta(days=1)):
        if (key, d) not in cache:
            cache[(key, d)] = espn.events(key, d)
        for e in cache[(key, d)]:
            out[e["id"]] = e
    return list(out.values())


def _team_index() -> dict[str, tuple[str, str]]:
    """ESPN adı -> (lig, football-data adı), takip edilen 8 lig için."""
    return {en: (div, fd) for div, m in espn.load_names().items() for en, fd in m.items()}


class Context:
    """Bir çalışma boyunca paylaşılan şeyler: modeller, isim tabloları, football-data oranları."""

    def __init__(self, p: Params, models: Models | None = None):
        self.p = p
        self.models = models or Models(p)
        self.names = espn.load_names()
        self.idx = _team_index()
        self.cache: dict = {}
        self._teams: dict[str, list[str]] = {}
        self._fdx = None
        self.oa = OddsAPI()

    def market_odds(self, key: str, e: dict) -> tuple[dict | None, str | None]:
        """Oranlar: önce The Odds API (çok büro ortalaması), yoksa ESPN (DraftKings)."""
        if self.oa.enabled:
            o = self.oa.odds_for(key, e, today_tr())
            if o:
                return o, f"oddsapi:{o.get('books', 0)}"
        o = _espn_odds(e)
        return (o, "espn") if o else (None, None)

    def fdx(self) -> pd.DataFrame:
        if self._fdx is None:
            try:
                self._fdx = load_fixtures(list(LEAGUES), refresh_hours=1)
            except Exception as e:
                print(f"[uyarı] football-data oranları alınamadı: {e}")
                self._fdx = pd.DataFrame()
        return self._fdx

    def teams(self, div: str) -> list[str]:
        if div not in self._teams:
            fd = load_league(div, n_seasons=2)
            self._teams[div] = sorted(set(fd["HomeTeam"]) | set(fd["AwayTeam"]))
        return self._teams[div]


def _espn_odds(e: dict) -> dict | None:
    o = e.get("odds")
    return o if o and o.get("H") and o.get("D") and o.get("A") else None


def predict_event(key: str, e: dict, ctx: Context) -> dict | None:
    """Bir ESPN maçını tahmin edip kayda çevirir (lig, kupa ya da Avrupa)."""
    uk, tr = e["kickoff"].tz_convert(UK), e["kickoff"].tz_convert(TR)
    common = dict(slug=espn.SLUGS.get(key, key), date_uk=uk.date(), date_tr=tr.date(),
                  time_tr=tr.strftime("%H:%M"), espn_id=e["id"])
    if key in LEAGUES:
        teams = ctx.teams(key)
        h, sh = espn.to_fd(key, e["home_espn"], teams, ctx.names)
        a, sa = espn.to_fd(key, e["away_espn"], teams, ctx.names)
        if not h or not a:
            print(f"[atlandı] isim eşleşmedi: {e['home_espn']} - {e['away_espn']}")
            return None
        if min(sh, sa) < 1.0:
            print(f"[uyarı] benzerlikle eşleşti: {e['home_espn']}→{h}, {e['away_espn']}→{a}")
        odds, src = None, None
        fdx = ctx.fdx()
        if not fdx.empty:
            m = fdx[(fdx["Div"] == key) & (fdx["HomeTeam"] == h) & (fdx["AwayTeam"] == a)]
            if not m.empty and pd.notna(m.iloc[0].get("AvgH")):
                odds = {k: float(m.iloc[0][c]) for k, c in zip("HDA", ("AvgH", "AvgD", "AvgA"))}
                if pd.notna(m.iloc[0].get("Avg>2.5")) and pd.notna(m.iloc[0].get("Avg<2.5")):
                    odds.update({"O": float(m.iloc[0]["Avg>2.5"]), "U": float(m.iloc[0]["Avg<2.5"])})
                src = "football-data"
        if odds is None:
            odds, src = ctx.market_odds(key, e)
        try:
            r = predict_match(ctx.models[key], h, a, odds)
        except KeyError as err:
            print(f"[atlandı] {err}")
            return None
        return _record(comp=key, home=r["home"], away=r["away"],
                       home_disp=display(key, r["home"], e["home_espn"]),
                       away_disp=display(key, r["away"], e["away_espn"]),
                       r=r, odds=odds, odds_src=src, source="model+oran" if odds else "model", cup=False, **common)

    hk, ak = ctx.idx.get(e["home_espn"]), ctx.idx.get(e["away_espn"])
    if not hk and not ak:
        return None  # iki takım da takip edilen liglerin dışında
    odds, src = ctx.market_odds(key, e)
    r, source = None, None
    if hk and ak and hk[0] == ak[0]:
        try:
            r = predict_match(ctx.models[hk[0]], hk[1], ak[1], odds)
            source = "model+oran" if odds else "model"
        except KeyError:
            r = None
    if r is None and odds:
        r, source = predict_market(odds), "oran"
    if r is None:
        print(f"[atlandı] oran yok ve iki takım aynı takip edilen ligden değil: {e['home_espn']} - {e['away_espn']}")
        return None
    return _record(comp=key, home=hk[1] if hk else e["home_espn"], away=ak[1] if ak else e["away_espn"],
                   home_disp=display(hk[0] if hk else None, hk[1] if hk else None, e["home_espn"]),
                   away_disp=display(ak[0] if ak else None, ak[1] if ak else None, e["away_espn"]),
                   r=r, odds=odds, odds_src=src, source=source, cup=True, **common)


def fixtures_fallback() -> pd.DataFrame:
    """ESPN tamamen çalışmazsa: football-data fikstürü (yalnız ligler)."""
    try:
        fdx = load_fixtures(list(LEAGUES), refresh_hours=1)
    except Exception as e:
        print(f"[uyarı] football-data fikstürü de alınamadı: {e}")
        return pd.DataFrame()
    return fdx[fdx["Div"].isin(list(LEAGUES))]


# ------------------------------------------------------------ kayıt / mesaj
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


def _names(x: dict) -> tuple[str, str]:
    div = x["div"] if x["div"] in LEAGUES else None
    return (x.get("home_disp") or display(div, x["home"]), x.get("away_disp") or display(div, x["away"]))


GUNLER = ["Pazartesi", "Salı", "Çarşamba", "Perşembe", "Cuma", "Cumartesi", "Pazar"]
AYLAR = ["Ocak", "Şubat", "Mart", "Nisan", "Mayıs", "Haziran", "Temmuz", "Ağustos",
         "Eylül", "Ekim", "Kasım", "Aralık"]
TIER_LABEL = {"yüksek": "yüksek", "orta": "orta", "düşük": "düşük"}


def tr_upper(t: str) -> str:
    return t.replace("i", "İ").replace("ı", "I").upper()


def tr_date(d: dt.date) -> str:
    return f"{d.day} {AYLAR[d.month - 1]} {GUNLER[d.weekday()]}"


def pick_text(x: dict) -> str:
    """Verilen tahmini cümleyle: 'Fenerbahçe kazanır' / 'Beraberlik' / '2.5 Üst'."""
    h, a = _names(x)
    t = kupon.ana_tahmin(x)
    sel = t["sel"] if t else x["pick"]
    return {"1": f"{h} kazanır", "X": "Beraberlik", "2": f"{a} kazanır",
            "ust": "2.5 Üst (en az 3 gol)", "alt": "2.5 Alt (en fazla 2 gol)"}[sel]


def tip_tier(x: dict) -> str | None:
    """Verilen tahminin güven seviyesi (tahmin verilmediyse None)."""
    t = kupon.ana_tahmin(x)
    return tier_of(t["p"])[0] if t else None


def tip_hit(x: dict) -> bool | None:
    """Verilen tahmin tuttu mu (tahmin verilmediyse ya da sonuç yoksa None)."""
    t = kupon.ana_tahmin(x)
    if not t or x.get("result") is None:
        return None
    return kupon.leg_hit(t["sel"], *x["result"])


def given(items: list[dict]) -> list[dict]:
    """Tahmin verilen maçlar (oranı 1.30'un altında kalıp tahmin verilmeyenler hariç)."""
    return [x for x in items if kupon.ana_tahmin(x)]


def _match_block(x: dict) -> str:
    h, a = _names(x)
    p1, px, p2 = (round(100 * v) for v in x["p"])
    t = kupon.ana_tahmin(x)
    pmax = round(100 * t["p"])
    tier = tip_tier(x)
    ou = (f"2.5 Üst %{round(100 * x['over25'])}" if x["over25"] >= 0.5
          else f"2.5 Alt %{round(100 * (1 - x['over25']))}")
    kg = (f"KG Var %{round(100 * x['btts'])}" if x["btts"] >= 0.5
          else f"KG Yok %{round(100 * (1 - x['btts']))}")
    notes = []
    if x.get("source") == "oran":
        notes.append(MARKET_ICON)
    if x.get("low_data"):
        notes.append("⚠️ az veri")
    note = ("  " + " ".join(notes)) if notes else ""
    b = kupon.bahis(x)
    odd = lambda k: f" ({b[k]:.2f})" if b.get(k) else ""
    pick_odd = f" · İddaa <b>{t['odd']:.2f}</b>" if t.get("odd") else ""
    swap = (f"\n<i>Maç sonucu oranı {b[x['pick']]:.2f} (1.30 altı), bunun yerine gol tahmini</i>"
            if t["sel"] != x["pick"] and b.get(x["pick"]) else "")
    ou_odd = odd("ust" if x["over25"] >= 0.5 else "alt")
    notes = "".join(f"\n{_e(n)}" for n in (x.get("analiz") or {}).get("notlar", []))
    return (f"<b>{x['time_tr']}</b>  {_e(h)} – {_e(a)}\n"
            f"{ICON[tier]} <b>{_e(pick_text(x))}</b> · %{pmax}{pick_odd}{note}{swap}\n"
            f"Skor <b>{x['score'][0]}-{x['score'][1]}</b> · {ou}{ou_odd} · {kg}\n"
            f"<i>1 %{p1}{odd('1')} · X %{px}{odd('X')} · 2 %{p2}{odd('2')}</i>{notes}")


def sel_text(leg: dict) -> str:
    """Kupon seçimini cümleyle: 'Liverpool kazanır', 'Beraberlik', '2.5 Üst'."""
    h, a = _names(leg)
    return {"1": f"{h} kazanır", "2": f"{a} kazanır"}.get(leg["sel"]) or kupon.SEL_LABEL[leg["sel"]]


def coupon_block(c: dict) -> str:
    kind = {k: (icon, name) for k, icon, name, _ in kupon.KINDS}[c["tur"]]
    lines = [f"{kind[0]} <b>{kind[1]}</b> · toplam oran <b>{c['oran']:.2f}</b> · tutma ihtimali %{round(100 * c['p'])}"]
    for leg in c["legs"]:
        h, a = _names(leg)
        lines.append(f"• <b>{_e(sel_text(leg))}</b> · {leg['odd']:.2f} · %{round(100 * leg['p'])}\n"
                     f"   <i>{leg['time_tr']} {_e(h)} – {_e(a)}</i>"
                     + "".join(f"\n   {_e(n)}" for n in leg.get("notlar", [])))
    return "\n".join(lines)


def update_head(what: str) -> str:
    """Aynı gün tekrar gönderilen mesajın başına konan uyarı."""
    return f"🔄 <b>GÜNCELLEME</b>\n<i>Bugün daha önce gönderilen {what} yerine geçer.</i>\n\n"


def run_coupons(p: Params, day: dt.date | None = None) -> str:
    """Yalnız kupon mesajı: henüz başlamamış maçların güncel oranlarıyla (kayıtlara dokunmaz)."""
    day = day or today_tr()
    preds = [x for x in predict_day(p, day) if x["date_tr"] == day.isoformat()]
    coupons = kupon.build(preds)
    head = f"🎟 <b>Kuponlar</b>\n📅 {tr_date(day)} · başlamamış maçlardan"
    if kupon.load(day.isoformat()) is not None:
        head = update_head("kuponların") + head
    if not coupons:
        return head + "\n\nBaşlamamış maçlardan uygun kupon çıkmadı."
    kupon.save(day.isoformat(), coupons)
    parts = coupons_section(coupons)
    parts[0] = parts[0].replace("━━━━━━━━━━━━━━\n🎟 <b>GÜNÜN KUPONLARI</b>\n\n", "")
    return "\n\n".join([head] + parts + ["<i>İstatistiksel tahmindir, bahis tavsiyesi değildir.</i>"])


def coupons_section(coupons: list[dict]) -> list[str]:
    if not coupons:
        return []
    have = {c["tur"] for c in coupons}
    missing = [f"{icon} {name}" for k, icon, name, _ in kupon.KINDS if k not in have]
    miss = ([f"<i>{', '.join(missing)}: bugün yeterli sayıda uygun maç yok, kupon çıkmadı.</i>"]
            if missing else [])
    return (["━━━━━━━━━━━━━━\n🎟 <b>GÜNÜN KUPONLARI</b>\n\n" + coupon_block(coupons[0])]
            + [coupon_block(c) for c in coupons[1:]] + miss
            + ["<i>Banko 2, standart 3, yüksek oranlı 4 maçtır; her seçimin oranı en az 1.30'dur. Kupona yalnız "
               "botun beklediği sonuçlar girer (oran yüksek diye az olası taraf seçilmez). Bot, yorgun (rakibinden az dinlenmiş) "
               "ya da sezon sonunda motivasyonu düşük takımın galibiyetini kupona koymaz. Oranlar tahmini İddaa "
               "oranlarıdır (Avrupa sitelerinden hesaplanır, birkaç kuruş sapabilir).</i>"])


def format_daily(preds: list[dict], day: dt.date, min_tier: str = "düşük",
                 coupons: list[dict] | None = None) -> str:
    head = f"⚽ <b>Günün Tahminleri</b>\n📅 {tr_date(day)}"
    if not preds:
        return head + "\n\nBugün takip edilen lig ve kupalarda maç yok."
    low_odd = [x for x in preds if not kupon.ana_tahmin(x)]
    shown = [x for x in given(preds) if TIER_ORDER[tip_tier(x)] <= TIER_ORDER[min_tier]]
    counts = {name: sum(tip_tier(x) == name for x in shown) for _, name, _ in TIERS}
    summary = f"{len(shown)} maç  ·  " + "  ".join(f"{ICON[n]} {c} {TIER_LABEL[n]}" for n, c in counts.items() if c)
    parts = [head + "\n" + summary]

    top = sorted([x for x in shown if tip_tier(x) != "düşük"], key=lambda x: -kupon.ana_tahmin(x)["p"])[:5]
    if len(shown) >= 4 and top:
        lines = ["⭐ <b>Öne çıkanlar</b>"]
        for x in top:
            t = kupon.ana_tahmin(x)
            odd = f" · {t['odd']:.2f}" if t.get("odd") else ""
            lines.append(f"{ICON[tip_tier(x)]} {x['time_tr']} <b>{_e(pick_text(x))}</b> %{round(100 * t['p'])}{odd}\n"
                         f"      <i>{_e(' – '.join(_names(x)))}</i>")
        parts.append("\n".join(lines))

    if coupons is None:
        saved = kupon.load(day.isoformat())
        coupons = saved if saved is not None else kupon.build(preds)
    parts.extend(coupons_section(coupons))

    for key in ORDER:
        games = sorted([x for x in shown if x["div"] == key], key=lambda x: (x["time_tr"], x["home"]))
        if not games:
            continue
        flag, name = comp_title(key)
        blocks = [_match_block(x) for x in games]
        # başlık ilk maçla aynı parçada kalsın (uzun mesaj bölünürken ayrılmasın)
        parts.append(f"━━━━━━━━━━━━━━\n{flag} <b>{_e(tr_upper(name))}</b>\n\n" + blocks[0])
        parts.extend(blocks[1:])

    hidden = len(preds) - len(shown) - len(low_odd)
    if hidden:
        parts.append(f"<i>{hidden} maç güven eşiğinin altında kaldığı için gösterilmedi.</i>")
    if low_odd:
        names = ", ".join(" – ".join(_names(x)) for x in low_odd)
        parts.append(f"<i>Oranı 1.30'un altında kaldığı için tahmin verilmeyen maçlar: {_e(names)}</i>")
    legend = ["━━━━━━━━━━━━━━",
              "🟢 yüksek (≥%70)  🟡 orta (%55-70)  ⚪ düşük",
              "Yüzde: tahminin gerçekleşme olasılığı",
              "Oranlar tahmini İddaa oranlarıdır (Avrupa sitelerinden hesaplanır, birkaç kuruş sapabilir)"]
    if any(x.get("source") == "oran" for x in shown):
        legend.append(f"{MARKET_ICON} takımlar farklı liglerden: yalnız oranlardan hesaplandı")
    if any(x.get("cup") for x in shown):
        legend.append("🏆 Kupa tahminleri 90 dakika içindir")
    if any((x.get("analiz") or {}).get("notlar") for x in shown):
        legend.append("🔋 maç yoğunluğu · 🔄 yakında Avrupa maçı · 📊 puan durumu")
    legend.append("<i>İstatistiksel tahmindir, bahis tavsiyesi değildir.</i>")
    parts.append("\n".join(legend))
    return "\n\n".join(parts)


def _add_analysis(rec: dict, key: str, e: dict, day: dt.date, ctx: Context) -> None:
    """Maç yoğunluğu ve puan durumu notları (hata olursa tahmini etkilemez)."""
    try:
        if getattr(ctx, "analyzer", None) is None or ctx.analyzer_day != day:
            ctx.analyzer, ctx.analyzer_day = analiz.Analyzer(day, ctx.cache), day
        rec["analiz"] = ctx.analyzer.analyze(key, e, *_names(rec))
    except Exception as err:
        print(f"[uyarı] analiz yapılamadı ({rec['home']} - {rec['away']}): {err}")


def predict_day(p: Params, day: dt.date, ctx: Context | None = None) -> list[dict]:
    ctx = ctx or Context(p)
    preds, espn_ok = [], False
    for key in ORDER:
        try:
            evs = _espn_day(key, day, ctx.cache)
            espn_ok = True
        except Exception as e:
            print(f"[uyarı] ESPN {key} alınamadı: {e}")
            continue
        for e in evs:
            if e["kickoff"].tz_convert(TR).date() != day or e["state"] != "pre":
                continue
            rec = predict_event(key, e, ctx)
            if rec:
                _add_analysis(rec, key, e, day, ctx)
                preds.append(rec)
    if not espn_ok:
        fx = fixtures_fallback()
        preds = predict_rows(fx, p, models=ctx.models) if not fx.empty else []
    return preds


def run_daily(p: Params, day: dt.date | None = None, min_tier: str = "düşük") -> str:
    day = day or today_tr()
    preds = predict_day(p, day)
    if preds:
        save_predictions(preds)
    todays = [x for x in preds if x["date_tr"] == day.isoformat()]
    coupons = kupon.build(todays)
    if coupons:
        kupon.save(day.isoformat(), coupons)
    return format_daily(todays, day, min_tier, coupons)


# ------------------------------------------------------------------- karne
def _outcome(hg: int, ag: int) -> str:
    return "1" if hg > ag else ("X" if hg == ag else "2")


def _grade(x: dict, hg: int, ag: int) -> None:
    x["result"] = [hg, ag]
    x["hit_1x2"] = x["pick"] == _outcome(hg, ag)
    x["hit_score"] = x["score"] == [hg, ag]
    x["hit_ou"] = (x["over25"] > 0.5) == (hg + ag >= 3)
    x["hit_btts"] = (x["btts"] > 0.5) == (hg > 0 and ag > 0)


def _grade_espn(x: dict, cache: dict) -> bool:
    """ESPN sonucuyla puanlar. Değişiklik olduysa True."""
    key = x.get("slug") or espn.SLUGS.get(x["div"]) or x["div"]
    try:
        evs = _espn_day(key, dt.date.fromisoformat(x["date_tr"]), cache)
        e = next((e for e in evs if e["id"] == x["espn_id"]), None)
    except Exception as err:
        print(f"[uyarı] ESPN sonucu alınamadı: {err}")
        return False
    if not e:
        return False
    if e["status"] in CANCEL_STATUSES:
        x["iptal"] = e["status"]
        return True
    if not e["completed"] or e["hg"] is None:
        return False
    if e["status"] in DONE_STATUSES:  # uzatma/penaltı: 90 dakika skorunu bul
        try:
            rs = espn.regulation_score(key, e["id"], e["home_espn"], e["away_espn"])
        except Exception as err:
            print(f"[uyarı] 90 dk skoru alınamadı: {err}")
            return False
        if rs is None:
            x["iptal"] = "90dk-skoru-belirsiz"
            return True
        _grade(x, *rs)
        x["final"] = [e["hg"], e["ag"]]
        x["final_note"] = "pen." if e["status"] == "STATUS_FINAL_PEN" else "uzt."
        return True
    _grade(x, e["hg"], e["ag"])
    return True


def all_records() -> list[dict]:
    out = []
    for path in sorted(STORE.glob("20*.json")):
        out += json.loads(path.read_text())
    return out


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
            if x.get("espn_id") and _grade_espn(x, espn_cache):
                changed = True
                continue
            if x["div"] not in LEAGUES:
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
            changed = True
        # karnede henüz yer almamış puanlı maçlar (canlı döngünün puanladıkları dahil)
        for x in items:
            if x.get("result") is not None and not x.get("raporlandi") and x["date_tr"] < today.isoformat():
                x["raporlandi"] = True
                newly.append(x)
                changed = True
        if changed:
            path.write_text(json.dumps(items, ensure_ascii=False, indent=1))
    return newly


def _bar(h: int, n: int, width: int = 10) -> str:
    k = round(width * h / n) if n else 0
    return "▰" * k + "▱" * (width - k)


def _stat(label: str, h: int, n: int, bold: bool = False) -> str:
    val = f"{h}/{n}"
    val = f"<b>{val}</b>" if bold else val
    return f"{label}\n{_bar(h, n)}  {val} · %{round(100 * h / n) if n else 0}"


def _summary(items: list[dict]) -> str:
    n = len(items)
    cnt = lambda k: sum(bool(x[k]) for x in items)
    g = given(items)
    lines = ["📊 <b>Özet</b>",
             _stat("Verilen tahminler", sum(bool(tip_hit(x)) for x in g), len(g), bold=True),
             _stat("Maç sonucu (1-X-2, tüm maçlar)", cnt("hit_1x2"), n),
             _stat("2.5 Alt/Üst", cnt("hit_ou"), n),
             _stat("KG Var/Yok", cnt("hit_btts"), n),
             _stat("Tam skor", cnt("hit_score"), n)]
    tips = [t for x in items for t in x.get("canli", []) if t.get("market") and t.get("hit") is not None]
    if tips:
        lines.append(_stat("Canlı tahminler", sum(bool(t["hit"]) for t in tips), len(tips)))
    by = []
    for _, name, icon in TIERS:
        t = [x for x in g if tip_tier(x) == name]
        if t:
            h = sum(bool(tip_hit(x)) for x in t)
            by.append(f"{icon} {name}: {h}/{len(t)} · %{round(100 * h / len(t))}")
    if by:
        lines.append("<b>Güvene göre verilen tahminler</b>\n" + "\n".join(by))
    return "\n\n".join([lines[0] + "\n" + lines[1]] + lines[2:])


def result_block(x: dict, hg: int | None = None, ag: int | None = None) -> str:
    """Bir maçın sonucu + tahmini + canlı tahminleri (karne ve maç sonu bildirimi için)."""
    h, a = _names(x)
    hg, ag = (x["result"] if hg is None else (hg, ag))
    t = kupon.ana_tahmin(x)
    hit = tip_hit(x) if hg is None else (kupon.leg_hit(t["sel"], hg, ag) if t else None)
    mark = "➖" if t is None else ("✅" if hit else "❌")
    extra = f"  <i>({x['final_note']} {x['final'][0]}-{x['final'][1]})</i>" if x.get("final") else ""
    star = "  🎯 tam skor!" if x["hit_score"] else ""
    lines = [f"{mark} {_e(h)} <b>{hg}-{ag}</b> {_e(a)}{extra}",
             (f"      Tahmin: {_e(pick_text(x))} %{round(100 * t['p'])}"
              + (f" · {t['odd']:.2f}" if t.get("odd") else "") if t else
              "      Tahmin verilmedi (oran 1.30 altı)")
             + f" · skor {x['score'][0]}-{x['score'][1]}{star}"]
    tips = [t for t in x.get("canli", []) if t.get("market")]
    if tips:
        lines.append("      Canlı: " + " · ".join(
            f"{t['market']} {'✅' if t.get('hit') else ('❌' if t.get('hit') is False else '⏳')}" for t in tips))
    return "\n".join(lines)


def _day_range(days: list[str]) -> str:
    d0, d1 = dt.date.fromisoformat(days[0]), dt.date.fromisoformat(days[-1])
    if d0 == d1:
        return tr_date(d0)
    if d0.month == d1.month:
        return f"{d0.day}–{d1.day} {AYLAR[d1.month - 1]}"
    return f"{d0.day} {AYLAR[d0.month - 1]} – {d1.day} {AYLAR[d1.month - 1]}"


def coupon_result_block(day: str, c: dict) -> str:
    icon, name = {k: (i, n) for k, i, n, _ in kupon.KINDS}[c["tur"]]
    res = {"tuttu": "✅ TUTTU", "yattı": "❌ YATTI", "iade": "↩️ İADE"}[c["sonuc"]]
    d = dt.date.fromisoformat(day)
    lines = [f"{icon} <b>{name}</b> ({d.day} {AYLAR[d.month - 1]}) · oran {c.get('gercek_oran', c['oran']):.2f} · <b>{res}</b>"]
    for leg in c["legs"]:
        h, a = _names(leg)
        mark = "↩️" if leg.get("hit") is None else ("✅" if leg["hit"] else "❌")
        score = f" <b>{leg['result'][0]}-{leg['result'][1]}</b> " if leg.get("result") else " – "
        lines.append(f"{mark} {_e(sel_text(leg))} · {leg['odd']:.2f}\n      <i>{_e(h)}{score}{_e(a)}</i>")
    return "\n".join(lines)


def live_tips(items: list[dict]) -> list[tuple[dict, dict]]:
    """Kayıtlardaki canlı tahminler: [(maç, tahmin), ...] (tahmin yapılmayan kontrol noktaları hariç)."""
    return [(x, t) for x in items for t in x.get("canli", []) if t.get("market")]


def live_stats(tips: list[tuple[dict, dict]]) -> dict | None:
    done = [t for _, t in tips if t.get("hit") is not None]
    if not done:
        return None
    hit = sum(bool(t["hit"]) for t in done)
    probs = [t["prob"] for t in done if t.get("prob")]
    by = {}
    for cp, name in (("İY", "Devre arası"), ("70'", "70. dakika")):
        d = [t for t in done if t.get("cp") == cp]
        if d:
            by[name] = (sum(bool(t["hit"]) for t in d), len(d))
    return {"hit": hit, "n": len(done), "avg_p": sum(probs) / len(probs) if probs else None, "by": by}


def live_summary_lines(st: dict) -> list[str]:
    lines = [_stat("Canlı tahmin isabeti", st["hit"], st["n"], bold=True)]
    if st["avg_p"] is not None:
        real = 100 * st["hit"] / st["n"]
        exp = 100 * st["avg_p"]
        verdict = ("bot iddiasıyla uyumlu" if abs(real - exp) <= 10 else
                   "bot fazla iyimser" if real < exp else "bot temkinli kalmış")
        lines.append(f"Bot ortalama %{exp:.0f} ihtimal dedi, %{real:.0f} tuttu → <i>{verdict}</i>")
    if st["by"]:
        lines.append(" · ".join(f"{k}: {h}/{n}" for k, (h, n) in st["by"].items()))
    return lines


def live_tip_line(x: dict, t: dict) -> str:
    from .canli import tip_plain
    h, a = _names(x)
    sh, sa = t.get("score") or (0, 0)
    try:
        plain, _ = tip_plain(tuple(t["kind"]), x, sh, sa)
    except Exception:
        plain = t["market"]
    mark = "✅" if t.get("hit") else ("❌" if t.get("hit") is False else "❔")
    when = "İY" if t.get("cp") == "İY" else f"{t.get('minute', 70)}'"
    prob = f" · %{round(100 * t['prob'])} (adil {1 / t['prob']:.2f})" if t.get("prob") else ""
    final = f" → son {x['result'][0]}-{x['result'][1]}" if x.get("result") else ""
    return (f"{mark} <b>{when}</b> {_e(h)} {sh}-{sa} {_e(a)}\n"
            f"      {_e(plain)}{prob}{final}")


def live_section(items: list[dict]) -> list[str]:
    tips = live_tips(items)
    st = live_stats(tips)
    if not st:
        return []
    head = (f"━━━━━━━━━━━━━━\n🔴 <b>CANLI TAHMİNLER</b>  ·  {st['hit']}/{st['n']} tuttu\n\n"
            + "\n".join(live_summary_lines(st)))
    tips = sorted(tips, key=lambda xt: (xt[0]["date_tr"], xt[0]["time_tr"], xt[1].get("minute", 0)))
    return [head, "\n\n".join(live_tip_line(x, t) for x, t in tips),
            "<i>Adil oran: o an İddaa bundan yüksek oran veriyorsa bahis bota göre değerliydi.</i>"]


def format_report(items: list[dict], coupons: list[tuple[str, dict]] | None = None) -> str | None:
    if not items and not coupons:
        return None
    if not items:
        return "\n\n".join(["🎟 <b>Kupon Sonuçları</b>"] + [coupon_result_block(d, c) for d, c in coupons])
    days = sorted({x["date_tr"] for x in items})
    g = given(items)
    n = len(g)
    hit = sum(bool(tip_hit(x)) for x in g)
    exact = sum(bool(x["hit_score"]) for x in items)
    head = (f"📋 <b>Karne</b>\n📅 {_day_range(days)} maçları\n"
            f"{n} maç  ·  ✅ {hit} tuttu  ❌ {n - hit} yattı" + (f"  🎯 {exact} tam skor" if exact else ""))
    parts = [head, _summary(items)]
    if coupons:
        won = sum(c["sonuc"] == "tuttu" for _, c in coupons)
        parts.append(f"━━━━━━━━━━━━━━\n🎟 <b>KUPONLAR</b>  ·  {won}/{len(coupons)} tuttu\n\n"
                     + coupon_result_block(*coupons[0]))
        parts.extend(coupon_result_block(d, c) for d, c in coupons[1:])
    parts.extend(live_section(items))
    for key in ORDER:
        games = sorted([x for x in items if x["div"] == key], key=lambda x: (x["date_tr"], x["time_tr"]))
        if not games:
            continue
        flag, name = comp_title(key)
        blocks = [result_block(x) for x in games]
        parts.append(f"━━━━━━━━━━━━━━\n{flag} <b>{_e(tr_upper(name))}</b>\n\n" + blocks[0])
        parts.extend(blocks[1:])
    legend = ["━━━━━━━━━━━━━━", "✅/❌ verilen tahmin tuttu mu · 🎯 skoru da bildi · ➖ oran 1.30 altı, tahmin yok"]
    if any(x.get("cup") for x in items):
        legend.append("🏆 Kupada 90 dakika skoru esas alınır")
    parts.append("\n".join(legend))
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
    g = given(graded)
    league = [x for x in g if not x.get("cup")]
    cups = [x for x in g if x.get("cup")]
    hit = sum(bool(tip_hit(x)) for x in g)
    msg = (f"🗓 <b>Haftalık Karne</b>\n📅 {_day_range([start.isoformat(), end.isoformat()])}\n"
           f"{len(g)} tahmin  ·  ✅ {hit} tuttu  ❌ {len(g) - hit} yattı\n\n" + _summary(graded))
    if league and cups:
        lh = sum(bool(tip_hit(x)) for x in league)
        ch = sum(bool(tip_hit(x)) for x in cups)
        msg += (f"\n\n<b>Lig ve kupa ayrı</b>\n"
                f"⚽ Lig maçları: {lh}/{len(league)} · %{round(100 * lh / len(league))}\n"
                f"🏆 Kupa / Avrupa: {ch}/{len(cups)} · %{round(100 * ch / len(cups))}")
    lst = live_stats(live_tips(graded))
    if lst:
        msg += "\n\n<b>🔴 Canlı tahminler</b>\n" + "\n".join(live_summary_lines(lst))
    rows = kupon.week_stats(start.isoformat(), end.isoformat())
    if rows:
        msg += "\n\n<b>Kuponlar</b>\n" + "\n".join(
            f"{icon} {name}: {w}/{n} tuttu · her kupona 1 birim: {'+' if net >= 0 else ''}{net:.2f}"
            for icon, name, w, n, net in rows)
    return msg
