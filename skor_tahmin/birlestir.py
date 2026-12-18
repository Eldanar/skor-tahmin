"""İki iş aynı anda (ya da biri eski kayıtlarla) tahminler/ klasörünü değiştirdiğinde
kayıtları maç maç birleştirir; hiçbir sonuç, canlı tahmin ya da "raporlandı" işareti kaybolmaz.

Kullanım (iş akışlarının kayıt adımında):
    python -m skor_tahmin.birlestir BIZIM_KLASOR DEPODAKI_KLASOR
Sonuç DEPODAKI_KLASOR'a yazılır.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

FLAGS = ("kontrol", "bitti", "raporlandi", "geri_cekildi")


def _key(x: dict) -> tuple:
    return (x.get("div"), x.get("home"), x.get("away"))


def _merge_tips(a: list | None, b: list | None) -> list | None:
    if not a and not b:
        return a if a is not None else b
    by = {}
    for t in (b or []) + (a or []):  # a (bizim) sonra gelir
        cp = t.get("cp")
        old = by.get(cp)
        if old is None:
            by[cp] = t
            continue
        # sonuçlanmış olanı, yoksa tahmin içeren olanı tercih et
        score = lambda z: (z.get("hit") is not None, bool(z.get("market")))
        by[cp] = t if score(t) >= score(old) else old
    order = {"İY": 0, "70'": 1}
    return sorted(by.values(), key=lambda t: order.get(t.get("cp"), 9))


def merge_record(ours: dict, theirs: dict) -> dict:
    # temel: sonucu olan; ikisinde de varsa/yoksa bizimki (en son hesaplanan)
    if theirs.get("result") is not None and ours.get("result") is None:
        base, other = dict(theirs), ours
    else:
        base, other = dict(ours), theirs
    for k, v in other.items():
        if base.get(k) is None and v is not None:
            base[k] = v
    for f in FLAGS:
        if ours.get(f) or theirs.get(f):
            base[f] = ours.get(f) or theirs.get(f)
    base["canli"] = _merge_tips(ours.get("canli"), theirs.get("canli"))
    if base["canli"] is None:
        base.pop("canli")
    return base


def merge_day(ours: list, theirs: list) -> list:
    t_by = {_key(x): x for x in theirs}
    out = {}
    for x in ours:
        k = _key(x)
        out[k] = merge_record(x, t_by[k]) if k in t_by else x
    for k, x in t_by.items():
        out.setdefault(k, x)
    return sorted(out.values(), key=lambda x: (x.get("time_tr") or "", x.get("div") or ""))


def merge_coupons(ours: dict, theirs: dict) -> dict:
    out = dict(theirs)
    for day, cs in ours.items():
        tc = theirs.get(day)
        if tc and any(c.get("raporlandi") or c.get("sonuc") for c in tc) and \
                not any(c.get("raporlandi") or c.get("sonuc") for c in cs):
            continue  # depodaki puanlanmış kuponları koru
        out[day] = cs
    return out


def merge_file(name: str, ours, theirs):
    if name[:2] == "20" and isinstance(ours, list):
        return merge_day(ours, theirs if isinstance(theirs, list) else [])
    if name == "kuponlar.json":
        return merge_coupons(ours, theirs or {})
    if name == "bot_durum.json":
        return {**(theirs or {}), **ours, "offset": max((theirs or {}).get("offset", 0), ours.get("offset", 0))}
    if name == "gonderim.json":
        out = dict(theirs or {})
        for k, v in ours.items():
            out[k] = max(v, out.get(k, v))
        return out
    if name == "haftalik.json":
        return sorted(set(theirs or []) | set(ours))
    return ours  # oran_kota.json vb.: bizimki


def main(ours_dir: str, repo_dir: str) -> None:
    ours_p, repo_p = Path(ours_dir), Path(repo_dir)
    repo_p.mkdir(exist_ok=True)
    for f in sorted(ours_p.glob("*.json")):
        target = repo_p / f.name
        ours = json.loads(f.read_text())
        if not target.exists():
            merged = ours
        else:
            try:
                merged = merge_file(f.name, ours, json.loads(target.read_text()))
            except Exception as err:  # beklenmedik biçim: bizimkini yaz, ama haber ver
                print(f"[uyarı] {f.name} birleştirilemedi ({err}); bizim sürüm yazıldı")
                merged = ours
        target.write_text(json.dumps(merged, ensure_ascii=False, indent=1))
    for f in ours_p.iterdir():  # .gitkeep vb.
        if f.suffix != ".json" and not (repo_p / f.name).exists():
            (repo_p / f.name).write_bytes(f.read_bytes())


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
