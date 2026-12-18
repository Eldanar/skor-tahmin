"""Günün kuponları: banko, standart ve yüksek oranlı.

Her kupon 2-4 maçtan oluşur. Seçimler maç sonucu (1/X/2) ve 2.5 Alt/Üst olabilir.
Her kupon türü için, toplam oran eşiği aşan kombinasyonlar arasından modelin en olası
bulduğu seçilir (maçlar birbirinden bağımsız varsayılır). Kuponlar
tahminler/kuponlar.json'a kaydedilir ve maçlar bitince karnede puanlanır.
"""
from __future__ import annotations

import itertools
import json
from pathlib import Path

KINDS = [  # (anahtar, simge, ad, en düşük toplam oran)
    ("banko", "🔒", "Banko", 2.0),
    ("standart", "⚖️", "Standart", 4.0),
    ("yuksek", "🚀", "Yüksek oranlı", 10.0),
]
MIN_LEGS, MAX_LEGS = 2, 4
MIN_P = 0.30        # modelin bu olasılığın altında gördüğü seçimler kupona girmez
MIN_ODD = 1.30      # bundan düşük oranlı seçimler kupona alınmaz
MIN_VALUE = 0.88    # olasılık × oran; model ile piyasanın çok ayrıştığı (zararlı) seçimler elenir
TOP_LEGS = 30       # arama bu kadar en olası seçim arasında yapılır

SEL_LABEL = {"1": None, "X": "Beraberlik", "2": None, "ust": "2.5 Üst", "alt": "2.5 Alt"}


def _store() -> Path:
    from .bot import STORE
    return STORE / "kuponlar.json"


def bahis(x: dict) -> dict:
    """Kaydın gerçek bahis oranları: {1, X, 2, ust, alt}. Eski kayıtlarda yalnız 1X2."""
    if x.get("bahis"):
        return x["bahis"]
    o = x.get("odds")
    return dict(zip(("1", "X", "2"), o)) if o else {}


def _match_id(x: dict) -> str:
    return x.get("espn_id") or f"{x['div']}|{x['home']}|{x['away']}"


def ana_tahmin(x: dict) -> dict | None:
    """Maçın mesajda verilen tahmini: {"sel", "p", "odd"}.
    Önce maç sonucu (1/X/2); oranı 1.30'un altındaysa botun beklediği 2.5 Alt/Üst tarafı;
    o da 1.30'un altındaysa tahmin verilmez (None)."""
    if "tip" in x:
        return x["tip"]
    b = bahis(x) or {}
    o = b.get(x["pick"])
    if o is None or o >= MIN_ODD:
        return {"sel": x["pick"], "p": round(max(x["p"]), 4), "odd": o}
    ou = "ust" if x["over25"] >= 0.5 else "alt"
    o2 = b.get(ou)
    if o2 and o2 >= MIN_ODD:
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
            if not o or p < MIN_P or o < MIN_ODD or p * o < MIN_VALUE:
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
                        "notlar": an.get("notlar", [])})
    return out


def build(preds: list[dict]) -> list[dict]:
    legs = sorted(candidates(preds), key=lambda c: -c["p"])[:TOP_LEGS]
    combos = []
    for n in range(MIN_LEGS, MAX_LEGS + 1):
        for c in itertools.combinations(legs, n):
            if len({x["id"] for x in c}) < n:
                continue
            p = odd = 1.0
            for x in c:
                p *= x["p"]
                odd *= x["odd"]
            combos.append((p, odd, c))
    coupons, used, chosen = [], set(), {}
    for kind, _, _, min_odd in KINDS:
        # aynı maçta kuponlar arası çelişen seçim olmasın (biri Alt, öteki Üst gibi)
        ok = [t for t in combos if t[1] >= min_odd
              and frozenset((x["id"], x["sel"]) for x in t[2]) not in used
              and all(chosen.get(x["id"], x["sel"]) == x["sel"] for x in t[2])]
        if not ok:
            continue
        p, odd, c = max(ok, key=lambda t: (t[0], -t[1]))
        used.add(frozenset((x["id"], x["sel"]) for x in c))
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
