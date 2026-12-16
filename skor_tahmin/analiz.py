"""Maç öncesi bağlam analizi: maç yoğunluğu (dinlenme günü, Avrupa/kupa dönüşü) ve
puan durumundaki baskı (zirve yarışı, Avrupa yarışı, düşme hattı, rahat orta sıra).

Kaynak: ESPN skor servisi (son 7 günün ve önümüzdeki 4 günün maçları) ve ESPN puan
durumu (bölge bilgileriyle: Şampiyonlar Ligi, düşme vb.).

Notlar mesajda gösterilir. Kuponda, yorgunluk ya da (sezonun son haftalarında) motivasyon
dezavantajı olan takımın galibiyeti seçilmez. Olasılıklar değiştirilmez: bahis oranları
bu bilgilerin çoğunu zaten içerir.
"""
from __future__ import annotations

import datetime as dt
from concurrent.futures import ThreadPoolExecutor
from zoneinfo import ZoneInfo

import requests

from . import espn

TR = ZoneInfo("Europe/Istanbul")
STAND_URL = "https://site.api.espn.com/apis/v2/sports/soccer/{slug}/standings"
SKIP_STATUS = ("STATUS_POSTPONED", "STATUS_CANCELED", "STATUS_ABANDONED")
EURO = {"uefa.champions", "uefa.europa", "uefa.europa.conf"}
EURO_NAME = {"uefa.champions": "Şampiyonlar Ligi", "uefa.europa": "Avrupa Ligi",
             "uefa.europa.conf": "Konferans Ligi"}
DAYS_BACK, DAYS_AHEAD = 7, 4
TIRED_REST = 3          # en fazla bu kadar gün dinlenmiş takım...
TIRED_GAP = 2           # ...rakibinden en az bu kadar gün az dinlenmişse "yorgun" sayılır
MOTIV_LAST_GAMES = 10   # motivasyon dezavantajı yalnız sezonun son bu kadar maçında
MIN_PLAYED = 8          # puan durumu notları için en az oynanmış maç
CLOSE = 2               # bir bölgeye "yakın" sayılan puan farkı
COMFY = 7               # iki bölgeye de en az bu kadar uzaksa "rahat"


def _safe_events(key: str, day: dt.date):
    try:
        return espn.events(key, day)
    except Exception:
        return None


class Analyzer:
    def __init__(self, day: dt.date, cache: dict | None = None):
        cache = cache if cache is not None else {}
        keys = list(espn.SLUGS) + list(espn.CUPS)
        days = [day + dt.timedelta(days=i) for i in range(-DAYS_BACK - 1, DAYS_AHEAD + 2)]
        jobs = [(k, d) for k in keys for d in days if (k, d) not in cache]
        with ThreadPoolExecutor(8) as ex:
            for (k, d), res in zip(jobs, ex.map(lambda kd: _safe_events(*kd), jobs)):
                if res is not None:
                    cache[(k, d)] = res
        uniq = {}
        for k in keys:
            for d in days:
                for e in cache.get((k, d), []):
                    uniq[e["id"]] = e
        self.events = list(uniq.values())
        self._stand: dict[str, dict] = {}

    # ------------------------------------------------------------ yoğunluk
    def _last(self, team_id: str, ko) -> dict | None:
        past = [e for e in self.events if team_id in (e.get("home_id"), e.get("away_id"))
                and e["kickoff"] < ko - dt.timedelta(hours=12) and e.get("status") not in SKIP_STATUS]
        return max(past, key=lambda e: e["kickoff"]) if past else None

    def _next_euro(self, team_id: str, ko) -> dict | None:
        nxt = [e for e in self.events if e["slug"] in EURO and team_id in (e.get("home_id"), e.get("away_id"))
               and ko + dt.timedelta(hours=12) < e["kickoff"] <= ko + dt.timedelta(days=DAYS_AHEAD)]
        return min(nxt, key=lambda e: e["kickoff"]) if nxt else None

    # ------------------------------------------------------------ puan durumu
    def standings(self, key: str) -> dict:
        slug = espn.SLUGS.get(key)
        if not slug:
            return {}
        if slug not in self._stand:
            try:
                r = requests.get(STAND_URL.format(slug=slug), headers=espn.UA, timeout=30)
                r.raise_for_status()
                self._stand[slug] = _parse_standings(r.json())
            except Exception as err:
                print(f"[uyarı] puan durumu alınamadı ({slug}): {err}")
                self._stand[slug] = {}
        return self._stand[slug]

    # ------------------------------------------------------------ analiz
    def analyze(self, key: str, e: dict, home: str, away: str) -> dict:
        ko = e["kickoff"]
        ko_day = ko.tz_convert(TR).date()
        notes: list[str] = []
        dez: dict[str, list[str]] = {"1": [], "2": []}
        side = {"1": (e.get("home_id"), home), "2": (e.get("away_id"), away)}

        rest = {}
        for s, (tid, _) in side.items():
            last = self._last(tid, ko) if tid else None
            rest[s] = (ko_day - last["kickoff"].tz_convert(TR).date()).days if last else None
            side[s] = side[s] + (last,)
        for s, o in (("1", "2"), ("2", "1")):
            tid, name, last = side[s]
            r, ro = rest[s], rest[o]
            if r is None or r > TIRED_REST:
                continue
            ro_eff = ro if ro is not None else DAYS_BACK + 1
            euro = last["slug"] in EURO
            if ro_eff - r >= TIRED_GAP or euro:
                where = "Avrupa'da" if euro else ("kupada" if last["slug"] in espn.CUPS else "ligde")
                venue = "deplasmanda" if last.get("away_id") == tid else "evinde"
                other = side[o][1]
                o_txt = f"{other} {ro} gündür dinleniyor" if ro is not None else f"{other} {DAYS_BACK}+ gündür dinleniyor"
                notes.append(f"🔋 {name} {r} gün önce {where} {venue} oynadı; {o_txt}")
                if ro_eff - r >= TIRED_GAP:
                    dez[s].append("yorgunluk")
        for s in ("1", "2"):
            tid, name, _ = side[s]
            nxt = self._next_euro(tid, ko) if tid else None
            if nxt:
                days = (nxt["kickoff"].tz_convert(TR).date() - ko_day).days
                notes.append(f"🔄 {name}: {days} gün sonra {EURO_NAME[nxt['slug']]} maçı var (rotasyon olabilir)")

        st = self.standings(key) if key in espn.SLUGS else {}
        tags = {s: _tag(st, side[s][0]) for s in ("1", "2")} if st else {}
        if tags and any(t for t in tags.values()):
            parts = [f"{side[s][1]} {tags[s]['text']}" for s in ("1", "2") if tags[s]]
            notes.append("📊 " + " · ".join(parts))
            for s, o in (("1", "2"), ("2", "1")):
                t, to = tags[s], tags[o]
                if t and to and t["kind"] == "rahat" and to["kind"] in ("dusme", "dusme_yakin", "zirve") \
                        and t["remaining"] <= MOTIV_LAST_GAMES:
                    dez[s].append("motivasyon")
        return {"notlar": notes, "dez": dez, "dinlenme": [rest["1"], rest["2"]]}


def _parse_standings(js: dict) -> dict:
    out = {}
    groups = js.get("children") or [js]
    for g in groups:
        entries = (g.get("standings") or {}).get("entries", [])
        n = len(entries)
        rows = []
        for en in entries:
            stv = {x.get("name"): x.get("value") for x in en.get("stats", [])}
            desc = ((en.get("note") or {}).get("description") or "").lower()
            zone = ("euro" if any(w in desc for w in ("champions", "europa", "conference")) else
                    "rel" if "relegat" in desc else None)
            rows.append({"id": str(en["team"]["id"]), "rank": int(stv.get("rank") or 0),
                         "pts": int(stv.get("points") or 0), "played": int(stv.get("gamesPlayed") or 0),
                         "zone": zone, "n": n})
        if not rows:
            continue
        n_euro = sum(r["zone"] == "euro" for r in rows)
        lead = max(r["pts"] for r in rows)
        euro = [r["pts"] for r in rows if r["zone"] == "euro"]
        rel = [r["pts"] for r in rows if r["zone"] == "rel"]
        for r in rows:
            r.update({"leader_pts": lead, "euro_last": min(euro) if euro else None,
                      "rel_top": max(rel) if rel else None, "n_euro": n_euro,
                      "remaining": max(0, (n - 1) * 2 - r["played"])})
            out[r["id"]] = r
    return out


def _tag(st: dict, tid: str | None) -> dict | None:
    r = st.get(tid or "")
    if not r or r["played"] < MIN_PLAYED:
        return None
    rk, pts = r["rank"], r["pts"]
    base = {"remaining": r["remaining"], "rank": rk}
    if rk == 1:
        return {**base, "kind": "zirve", "text": "lider"}
    if rk <= 4 and r["leader_pts"] - pts <= 6:
        return {**base, "kind": "zirve", "text": f"zirve yarışında ({rk}., lidere {r['leader_pts'] - pts} puan)"}
    if r["zone"] == "rel":
        return {**base, "kind": "dusme", "text": f"düşme hattında ({rk}.)"}
    if r["rel_top"] is not None and pts - r["rel_top"] <= CLOSE:
        gap = pts - r["rel_top"]
        txt = f"düşme hattıyla puanı eşit ({rk}.)" if gap == 0 else f"düşme hattının {gap} puan üstünde ({rk}.)"
        return {**base, "kind": "dusme_yakin", "text": txt}
    if r["zone"] == "euro":
        return {**base, "kind": "avrupa", "text": f"Avrupa kupaları sırasında ({rk}.)"}
    if r["euro_last"] is not None and r["euro_last"] - pts <= CLOSE and rk <= r["n_euro"] + 3:
        gap = r["euro_last"] - pts
        txt = f"Avrupa sırasına {gap} puan uzakta ({rk}.)" if gap > 0 else f"Avrupa yarışında ({rk}.)"
        return {**base, "kind": "avrupa", "text": txt}
    far_rel = r["rel_top"] is None or pts - r["rel_top"] >= COMFY
    far_eu = r["euro_last"] is None or r["euro_last"] - pts >= COMFY
    if far_rel and far_eu:
        return {**base, "kind": "rahat", "text": f"orta sırada, baskısız ({rk}.)"}
    return None
