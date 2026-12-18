"""The Odds API (the-odds-api.com): Avrupa bürolarının oranları, tek yerde.

Her büronun oranından o büronun marjı ayrı ayrı çıkarılır, sonra büroların gerçek
olasılıkları ortalanır (tek büroya göre daha az sapma). Anahtar ODDS_API_KEY ortam
değişkeninden okunur; yoksa modül sessizce devre dışı kalır.

Ücretsiz plan ayda 500 kredi verir; bir turnuva için 1X2 + 2.5 Alt/Üst = 2 kredi.
Kalan kredi, ayın kalan günlerine bölünerek günlük bir sınır uygulanır. Kullanım
tahminler/oran_kota.json dosyasında tutulur.
"""
from __future__ import annotations

import calendar
import datetime as dt
import json
import os
import time
from pathlib import Path

import pandas as pd
import requests

BASE = "https://api.the-odds-api.com/v4"
QUOTA_FILE = Path(__file__).resolve().parent.parent / "tahminler" / "oran_kota.json"
REGIONS = "eu"
MARKETS = "h2h,totals"
CREDITS_PER_CALL = 2          # bölge sayısı x pazar sayısı
RESERVE = 10                  # ay sonuna bırakılacak kredi
CACHE_MIN = 45                # aynı turnuva için bu kadar dakika yeniden sorgulama

# Bizim yarışma kodumuz -> The Odds API spor anahtarı (aday listesi; ilk bulunan kullanılır)
SPORT_KEYS = {
    "T1": ["soccer_turkey_super_league"],
    "E0": ["soccer_epl"],
    "SP1": ["soccer_spain_la_liga"],
    "D1": ["soccer_germany_bundesliga"],
    "I1": ["soccer_italy_serie_a"],
    "F1": ["soccer_france_ligue_one"],
    "N1": ["soccer_netherlands_eredivisie"],
    "P1": ["soccer_portugal_primeira_liga"],
    "uefa.champions": ["soccer_uefa_champs_league"],
    "uefa.europa": ["soccer_uefa_europa_league"],
    "uefa.europa.conf": ["soccer_uefa_europa_conference_league"],
    "eng.fa": ["soccer_fa_cup"],
    "eng.league_cup": ["soccer_england_efl_cup"],
    "esp.copa_del_rey": ["soccer_spain_copa_del_rey"],
    "ger.dfb_pokal": ["soccer_germany_dfb_pokal"],
    "ita.coppa_italia": ["soccer_italy_coppa_italia"],
    "fra.coupe_de_france": ["soccer_france_coupe_de_france"],
    "ned.cup": ["soccer_netherlands_knvb_cup", "soccer_netherlands_knvb_beker"],
    "por.taca.portugal": ["soccer_portugal_taca_de_portugal", "soccer_portugal_cup"],
}
# Anahtar listede yoksa başlıkta aranacak kelimeler
TITLE_HINTS = {
    "ned.cup": ["knvb"], "por.taca.portugal": ["taça", "taca"],
    "esp.copa_del_rey": ["copa del rey"], "ita.coppa_italia": ["coppa italia"],
    "ger.dfb_pokal": ["dfb"], "fra.coupe_de_france": ["coupe de france"],
    "eng.league_cup": ["efl cup", "league cup", "carabao"], "eng.fa": ["fa cup"],
}


def api_key() -> str | None:
    k = os.environ.get("ODDS_API_KEY", "").strip()
    return k or None


# ------------------------------------------------------------------ kota
def _quota() -> dict:
    return json.loads(QUOTA_FILE.read_text()) if QUOTA_FILE.exists() else {}


def _save_quota(q: dict) -> None:
    QUOTA_FILE.parent.mkdir(exist_ok=True)
    QUOTA_FILE.write_text(json.dumps(q, ensure_ascii=False, indent=1))


def daily_cap(remaining: int | None, today: dt.date) -> int:
    """Bugün harcanabilecek kredi: kalanın ayın kalan günlerine bölümü."""
    if remaining is None:
        return 40  # henüz bilinmiyor: ilk gün ölçülü başla
    days_left = calendar.monthrange(today.year, today.month)[1] - today.day + 1
    return max(0, (remaining - RESERVE) // days_left)


def can_spend(today: dt.date, credits: int = CREDITS_PER_CALL, bonus: int = 0) -> bool:
    q = _quota()
    used_today = q.get("used_today", 0) if q.get("day") == today.isoformat() else 0
    if q.get("remaining") is not None and q["remaining"] - credits < RESERVE:
        return False
    return used_today + credits <= daily_cap(q.get("remaining"), today) + bonus


def _record_usage(resp: requests.Response, today: dt.date) -> None:
    q = _quota()
    if q.get("day") != today.isoformat():
        q["day"], q["used_today"] = today.isoformat(), 0
    last = int(resp.headers.get("x-requests-last", CREDITS_PER_CALL) or 0)
    q["used_today"] = q.get("used_today", 0) + last
    rem = resp.headers.get("x-requests-remaining")
    if rem is not None:
        q["remaining"] = int(float(rem))
    used = resp.headers.get("x-requests-used")
    if used is not None:
        q["used_total"] = int(float(used))
    q["updated"] = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
    _save_quota(q)


# --------------------------------------------------------------- istemci
class OddsAPI:
    """Bir çalışma boyunca kullanılan istemci (spor listesi + turnuva bazında önbellek)."""

    def __init__(self, key: str | None = None, session: requests.Session | None = None):
        self.key = key or api_key()
        self.http = session or requests.Session()
        self._sports: dict[str, dict] | None = None
        self._cache: dict[str, tuple[float, list[dict]]] = {}
        self.bonus = 0  # günlük sınırın üstüne izin verilen ek kredi (akşam kupon tazelemesi)

    @property
    def enabled(self) -> bool:
        return bool(self.key)

    def sports(self) -> dict[str, dict]:
        """Spor listesi (kota harcamaz)."""
        if self._sports is None:
            r = self.http.get(f"{BASE}/sports", params={"apiKey": self.key, "all": "true"}, timeout=30)
            r.raise_for_status()
            self._sports = {s["key"]: s for s in r.json()}
        return self._sports

    def sport_key(self, comp: str) -> str | None:
        try:
            sports = self.sports()
        except Exception as e:
            print(f"[uyarı] The Odds API spor listesi alınamadı: {e}")
            return None
        for k in SPORT_KEYS.get(comp, []):
            if k in sports:
                return k
        for hint in TITLE_HINTS.get(comp, []):
            for k, s in sports.items():
                if k.startswith("soccer_") and hint in (s.get("title", "") + " " + s.get("description", "")).lower():
                    return k
        return None

    def events(self, comp: str, today: dt.date) -> list[dict]:
        """Turnuvanın önümüzdeki ~36 saatteki maçları, büro ortalamalı olasılıklarla."""
        if not self.enabled:
            return []
        hit = self._cache.get(comp)
        if hit and time.monotonic() - hit[0] < CACHE_MIN * 60:
            return hit[1]
        sk = self.sport_key(comp)
        if not sk:
            self._cache[comp] = (time.monotonic(), [])
            return []
        if not can_spend(today, bonus=self.bonus):
            print(f"[bilgi] The Odds API günlük kredi sınırı doldu; {comp} için ESPN oranı kullanılacak.")
            return []
        now = dt.datetime.now(dt.timezone.utc).replace(microsecond=0)
        params = {"apiKey": self.key, "regions": REGIONS, "markets": MARKETS, "oddsFormat": "decimal",
                  "dateFormat": "iso",
                  "commenceTimeFrom": (now - dt.timedelta(hours=3)).strftime("%Y-%m-%dT%H:%M:%SZ"),
                  "commenceTimeTo": (now + dt.timedelta(hours=36)).strftime("%Y-%m-%dT%H:%M:%SZ")}
        try:
            r = self.http.get(f"{BASE}/sports/{sk}/odds", params=params, timeout=30)
            if r.status_code in (401, 429):
                print(f"[uyarı] The Odds API {r.status_code}: {r.text[:200]}")
                self.key = None if r.status_code == 401 else self.key
                return []
            r.raise_for_status()
        except Exception as e:
            print(f"[uyarı] The Odds API {comp}: {e}")
            return []
        _record_usage(r, today)
        evs = [x for x in (parse_event(ev) for ev in r.json()) if x]
        self._cache[comp] = (time.monotonic(), evs)
        return evs

    def odds_for(self, comp: str, espn_event: dict, today: dt.date) -> dict | None:
        """ESPN maçına karşılık gelen ortalama oranlar ya da None."""
        evs = self.events(comp, today)
        m = match_event(espn_event, evs)
        return m["odds"] if m else None


# ----------------------------------------------------------- ayrıştırma
def parse_event(ev: dict) -> dict | None:
    """Bir The Odds API maçını büro ortalamalı, marjsız olasılıklara çevirir."""
    home, away = ev.get("home_team"), ev.get("away_team")
    ph, pd_, pa, pover, n1, n2 = [], [], [], [], 0, 0
    raw: dict[str, list[float]] = {"H": [], "D": [], "A": [], "O": [], "U": []}  # gerçek (marjlı) oranlar
    for b in ev.get("bookmakers", []):
        for m in b.get("markets", []):
            outs = m.get("outcomes", [])
            if m.get("key") == "h2h":
                price = {o.get("name"): o.get("price") for o in outs}
                h, d, a = price.get(home), price.get("Draw"), price.get(away)
                if all(isinstance(v, (int, float)) and v > 1 for v in (h, d, a)):
                    inv = [1 / h, 1 / d, 1 / a]
                    s = sum(inv)
                    ph.append(inv[0] / s), pd_.append(inv[1] / s), pa.append(inv[2] / s)
                    raw["H"].append(h), raw["D"].append(d), raw["A"].append(a)
                    n1 += 1
            elif m.get("key") == "totals":
                o = next((x for x in outs if x.get("name") == "Over" and x.get("point") == 2.5), None)
                u = next((x for x in outs if x.get("name") == "Under" and x.get("point") == 2.5), None)
                if o and u and o.get("price", 0) > 1 and u.get("price", 0) > 1:
                    io, iu = 1 / o["price"], 1 / u["price"]
                    pover.append(io / (io + iu))
                    raw["O"].append(o["price"]), raw["U"].append(u["price"])
                    n2 += 1
    if not n1:
        return None
    p = [sum(ph) / n1, sum(pd_) / n1, sum(pa) / n1]
    odds = {"H": 1 / p[0], "D": 1 / p[1], "A": 1 / p[2], "books": n1}
    if n2:
        po = sum(pover) / n2
        odds.update({"O": 1 / po, "U": 1 / (1 - po)})
    odds["raw"] = {k: sum(v) / len(v) for k, v in raw.items() if v}
    return {"home": home, "away": away, "kickoff": pd.Timestamp(ev["commence_time"]).tz_convert("UTC"),
            "odds": odds}


def match_event(e: dict, evs: list[dict]) -> dict | None:
    """ESPN maçını saat (±90 dk) ve takım adı benzerliğiyle eşleştirir."""
    from .espn import _sim
    best, best_s = None, 0.0
    for x in evs:
        if abs((x["kickoff"] - e["kickoff"]).total_seconds()) > 90 * 60:
            continue
        sh, sa = _sim(e["home_espn"], x["home"]), _sim(e["away_espn"], x["away"])
        if max(sh, sa) < 0.85:  # en az bir takım adı net eşleşmeli
            continue
        if sh + sa > best_s:
            best, best_s = x, sh + sa
    return best if best_s >= 1.2 else None
