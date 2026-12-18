"""Günün kuponları: banko, standart ve yüksek oranlı.

Banko tek maç (yalnız İddaa'da tek oynanabilen maçlardan), standart 3, yüksek oranlı 4 maçtan oluşur. Seçimler maç sonucu (1/X/2) ve
2.5 Alt/Üst olabilir; yalnız botun beklediği taraf ve oranı en az 1.30 olanlar. Toplam oran
eşiği yoktur: her tür için o sayıda maçla modelin en olası bulduğu kombinasyon seçilir
(maçlar birbirinden bağımsız varsayılır). Kuponlar
tahminler/kuponlar.json'a kaydedilir ve maçlar bitince karnede puanlanır.
"""
from __future__ import annotations

import itertools
import json
from pathlib import Path

KINDS = [  # (anahtar, simge, ad, maç sayısı)
    ("banko", "🔒", "Banko", 1),
    ("standart", "⚖️", "Standart", 3),
    ("yuksek", "🚀", "Yüksek oranlı", 4),
]
MIN_ODD = 1.30      # İddaa oranı bundan düşük seçimler verilmez (tek oran kuralı)
ESIK = MIN_ODD  # tahmini İddaa oranı bunun altındaysa seçim alınmaz
TOP_LEGS = 30       # arama bu kadar en olası seçim arasında yapılır

SEL_LABEL = {"1": None, "X": "Beraberlik", "2": None, "ust": "2.5 Üst", "alt": "2.5 Alt"}


def _store() -> Path:
    from .bot import STORE
    return STORE / "kuponlar.json"


IDDAA_MARJ = 1.17      # İddaa'nın payı: tek maç oynanabilen (MBS 1) maçlar, ekran görüntülerinden ölçüldü
IDDAA_MARJ_ALT = 1.215  # alt lig takımlı ulusal kupa maçları (MBS 2-3)
EU_MARJ = 1.06          # grubun tüm oranları yoksa Avrupa sitelerinin ortalama payı varsayılır


def avrupa(x: dict) -> dict:
    """Kaydın Avrupa bahis sitelerindeki ortalama oranları: {1, X, 2, ust, alt}. Eski kayıtlarda yalnız 1X2."""
    if x.get("bahis"):
        return x["bahis"]
    o = x.get("odds")
    return dict(zip(("1", "X", "2"), o)) if o else {}


def _marj(x: dict) -> float:
    if x.get("source") == "oran" and x.get("cup") and not str(x.get("div", "")).startswith("uefa"):
        return IDDAA_MARJ_ALT
    return IDDAA_MARJ


def bahis(x: dict) -> dict:
    """Tahmini İddaa oranları: Avrupa oranlarından payları çıkarılıp İddaa'nın payı eklenerek.
    İddaa payı bütün seçeneklere orantılı dağıtıyor (18.12.2026 ekran görüntüleriyle doğrulandı)."""
    b, m, out = avrupa(x), _marj(x), {}
    for grp in (("1", "X", "2"), ("alt", "ust")):
        vals = [b.get(k) for k in grp]
        total = sum(1 / v for v in vals) if all(vals) else None
        for k, v in zip(grp, vals):
            if v:
                fair = (1 / v) / (total or EU_MARJ)
                out[k] = round(max(1.01, 1 / (fair * m)), 2)
    return out


def _match_id(x: dict) -> str:
    return x.get("espn_id") or f"{x['div']}|{x['home']}|{x['away']}"


def ana_tahmin(x: dict) -> dict | None:
    """Maçın mesajda verilen tahmini: {"sel", "p", "odd"}.
    Önce maç sonucu (1/X/2); oranı 1.30'un altındaysa botun beklediği 2.5 Alt/Üst tarafı;
    o da 1.30'un altındaysa tahmin verilmez (None)."""
    b = bahis(x) or {}  # her seferinde kayıttaki oranlardan hesaplanır (kayıt birleşince oranlar güncellenebilir)
    o = b.get(x["pick"])
    if o is None or o >= ESIK:
        return {"sel": x["pick"], "p": round(max(x["p"]), 4), "odd": o}
    ou = "ust" if x["over25"] >= 0.5 else "alt"
    o2 = b.get(ou)
    if o2 and o2 >= ESIK:
        return {"sel": ou, "p": round(x["over25"] if ou == "ust" else 1 - x["over25"], 4), "odd": o2}
    return None


def candidates(preds: list[dict]) -> list[dict]:
    out = []
    for x in preds:
        if x.get("low_data") or x.get("geri_cekildi"):
            continue
        b = bahis(x)
        an = x.get("analiz") or {}
        dez = an.get("dez") or {}
        probs = {"1": x["p"][0], "X": x["p"][1], "2": x["p"][2],
                 "ust": x["over25"], "alt": 1 - x["over25"]}
        for sel, p in probs.items():
            o = b.get(sel)
            if not o or o < ESIK:
                continue
            # yalnız botun beklediği taraf: maç sonucunda en olası sonuç, Alt/Üst'te %50'yi geçen taraf
            # (oran yüksek diye botun kendisinin de az olası gördüğü seçim kupona girmez)
            if sel in ("ust", "alt") and p < 0.5 or sel in ("1", "X", "2") and sel != x["pick"]:
                continue
            if dez.get(sel):  # yorgun / motivasyonu düşük takımın galibiyeti kupona girmez
                continue
            out.append({"id": _match_id(x), "date_tr": x["date_tr"], "time_tr": x["time_tr"],
                        "div": x["div"], "home": x["home"], "away": x["away"],
                        "home_disp": x.get("home_disp"), "away_disp": x.get("away_disp"),
                        "sel": sel, "p": round(p, 4), "odd": round(float(o), 2),
                        "notlar": an.get("notlar", []), "tek": _marj(x) == IDDAA_MARJ})
    return out


def build(preds: list[dict]) -> list[dict]:
    legs = sorted(candidates(preds), key=lambda c: -c["p"])[:TOP_LEGS]
    coupons, chosen = [], {}
    for kind, _, _, n in KINDS:
        best = None
        # tek maçlık kupon yalnız İddaa'da tek oynanabilen (MBS 1) maçlardan
        pool = [x for x in legs if x.get("tek", True)] if n == 1 else legs
        for c in itertools.combinations(pool, n):
            if len({x["id"] for x in c}) < n:
                continue  # aynı maçtan iki seçim olmaz
            # kuponlar arası aynı maçta çelişen seçim olmasın
            if any(chosen.get(x["id"], x["sel"]) != x["sel"] for x in c):
                continue
            p = odd = 1.0
            for x in c:
                p *= x["p"]
                odd *= x["odd"]
            if best is None or (p, odd) > best[:2]:
                best = (p, odd, c)
        if best is None:
            continue
        p, odd, c = best
        chosen.update({x["id"]: x["sel"] for x in c})
        legs_sorted = sorted(c, key=lambda x: (x["time_tr"], x["home"]))
        coupons.append({"tur": kind, "oran": round(odd, 2), "p": round(p, 4), "legs": list(legs_sorted)})
    return coupons


# ------------------------------------------------------------------ kayıt
def _load_all() -> dict:
    p = _store()
    return json.loads(p.read_text()) if p.exists() else {}


def load(day: str) -> list[dict] | None:
    return _load_all().get(day)


def save(day: str, coupons: list[dict]) -> None:
    data = _load_all()
    old = data.get(day) or []
    if any(c.get("sonuc") for c in old):
        return  # puanlanmış kuponların üzerine yazma
    data[day] = coupons
    p = _store()
    p.parent.mkdir(exist_ok=True)
    p.write_text(json.dumps(data, ensure_ascii=False, indent=1))


# ------------------------------------------------------------------ puanlama
def leg_hit(sel: str, hg: int, ag: int) -> bool:
    return {"1": hg > ag, "X": hg == ag, "2": hg < ag,
            "ust": hg + ag >= 3, "alt": hg + ag <= 2}[sel]


def grade(records: list[dict]) -> list[tuple[str, dict]]:
    """Maçları bitmiş, henüz raporlanmamış kuponları puanlar. [(gün, kupon), ...]"""
    by_id = {_match_id(x): x for x in records}
    data, out, changed = _load_all(), [], False
    for day, coupons in sorted(data.items()):
        for c in coupons:
            if c.get("raporlandi"):
                continue
            states = []
            for leg in c["legs"]:
                x = by_id.get(leg["id"])
                if x is None or (x.get("result") is None and not x.get("iptal")):
                    states = None
                    break
                if x.get("iptal"):
                    leg["hit"] = None  # ertelendi/iptal: seçim yok sayılır (oran 1)
                else:
                    leg["hit"] = leg_hit(leg["sel"], *x["result"])
                    leg["result"] = list(x["result"])
                states.append(leg["hit"])
            if states is None:
                continue
            live = [s for s in states if s is not None]
            c["sonuc"] = "iade" if not live else ("tuttu" if all(live) else "yattı")
            c["gercek_oran"] = round(_prod(l["odd"] for l in c["legs"] if l.get("hit") is not None), 2)
            c["raporlandi"] = True
            out.append((day, c))
            changed = True
    if changed:
        _store().write_text(json.dumps(data, ensure_ascii=False, indent=1))
    return out


def _prod(vals) -> float:
    r = 1.0
    for v in vals:
        r *= v
    return r


def week_stats(start: str, end: str) -> list[tuple[str, str, int, int, float]]:
    """Haftanın puanlanmış kuponları: (simge, ad, tutan, toplam, net birim)."""
    rows = []
    data = _load_all()
    for kind, icon, name, _ in KINDS:
        cs = [c for d, cl in data.items() if start <= d <= end for c in cl
              if c["tur"] == kind and c.get("sonuc") in ("tuttu", "yattı")]
        if cs:
            won = [c for c in cs if c["sonuc"] == "tuttu"]
            net = sum(c.get("gercek_oran", c["oran"]) for c in won) - len(cs)
            rows.append((icon, name, len(won), len(cs), net))
    return rows
