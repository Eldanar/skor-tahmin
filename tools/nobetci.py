"""Nöbetçi: GitHub'ın zamanlanmış işleri (cron) sık sık saatlerce gecikiyor ya da hiç çalışmıyor.
Bu betik GitHub Actions'ta sürekli açık kalır ve 5 dakikada bir saate bakar:
  * 08:15'ten sonra o günün tahmin/karne mesajı gönderilmemişse "Günlük tahmin ve karne"yi başlatır,
  * 08:00–01:40 arası "Canlı takip" kapalıysa yarım saatte bir onu başlatır (komutlar + canlı maçlar).
~5,5 saat sonra kendini yeniden başlatıp kapanır; zincir koparsa cron yedekleri yeniden kurar.
Public depoda Actions dakikaları ücretsizdir. GH_TOKEN ve GH_REPO ortam değişkenleri gerekir.
"""
from __future__ import annotations

import datetime as dt
import json
import subprocess
import time

TR = dt.timezone(dt.timedelta(hours=3))  # Türkiye: yaz saati yok, hep UTC+3
SURE_DK = 330
ARALIK_SN = 300
GUNLUK_SAAT = dt.time(8, 15)
CANLI_ARALIK_DK = 28
GUNLUK_TEKRAR_DK = 25
GUNLUK_EN_FAZLA = 4  # aynı gün en fazla bu kadar deneme


def gh(*args: str) -> str:
    return subprocess.run(["gh", *args], check=True, capture_output=True, text=True).stdout


def son_calisma(wf: str) -> dict | None:
    out = json.loads(gh("run", "list", "--workflow", wf, "-L", "1", "--json", "status,createdAt"))
    return out[0] if out else None


def aktif(run: dict | None) -> bool:
    return bool(run) and run["status"] in ("queued", "in_progress", "waiting", "pending", "requested")


def yas_dk(run: dict | None, now: dt.datetime) -> float:
    if not run:
        return 1e9
    t = dt.datetime.fromisoformat(run["createdAt"].replace("Z", "+00:00"))
    return (now - t).total_seconds() / 60


def gonderim() -> dict:
    try:
        return json.loads(gh("api", "-H", "Accept: application/vnd.github.raw",
                             "repos/{owner}/{repo}/contents/tahminler/gonderim.json"))
    except Exception as err:
        print(f"[uyarı] gonderim.json okunamadı: {str(err)[:100]}")
        return {}


def canli_saati(t: dt.time) -> bool:
    return t >= dt.time(8, 0) or t <= dt.time(1, 40)


def tur(state: dict) -> None:
    now = dt.datetime.now(dt.timezone.utc)
    tr = now.astimezone(TR)
    bugun = tr.date().isoformat()
    # 1) Sabah mesajı (karne + günün tahminleri)
    if GUNLUK_SAAT <= tr.time() <= dt.time(23, 0) and gonderim().get("gunluk") != bugun:
        run = son_calisma("gunluk.yml")
        deneme = state.setdefault(bugun, 0)
        if not aktif(run) and yas_dk(run, now) >= GUNLUK_TEKRAR_DK and deneme < GUNLUK_EN_FAZLA:
            gh("workflow", "run", "gunluk.yml", "--ref", "main", "-f", "zorla=false")
            state[bugun] = deneme + 1
            print(f"{tr:%H:%M} sabah mesajı gitmemiş: Günlük tahmin ve karne başlatıldı ({deneme + 1}. deneme)")
    # 2) Canlı takip (komut cevapları + canlı maçlar)
    if canli_saati(tr.time()):
        run = son_calisma("canli.yml")
        if not aktif(run) and yas_dk(run, now) >= CANLI_ARALIK_DK:
            gh("workflow", "run", "canli.yml", "--ref", "main")
            print(f"{tr:%H:%M} canlı takip kapalıydı: başlatıldı")


def main() -> None:
    bas = time.monotonic()
    state: dict = {}
    while time.monotonic() - bas < SURE_DK * 60:
        try:
            tur(state)
        except Exception as err:  # tek bir turun hatası nöbeti bitirmesin
            print(f"[uyarı] tur hatası: {str(err)[:200]}")
        time.sleep(ARALIK_SN)
    gh("workflow", "run", "nobetci.yml", "--ref", "main")
    print("Nöbet bitti; yeni nöbetçi başlatıldı.")


if __name__ == "__main__":
    main()
