"""Telegram'a mesaj gönderme. Anahtar yoksa mesajı ekrana basar (deneme modu)."""
from __future__ import annotations

import os

import requests

LIMIT = 3900  # Telegram sınırı 4096 karakter


def _pieces(text: str):
    """Metni sınırı aşmayan parçalara böler: önce boş satırdan, sığmazsa satır satır, en son zorla."""
    for block in text.split("\n\n"):
        if len(block) <= LIMIT:
            yield block, "\n\n"
            continue
        for i, line in enumerate(block.split("\n")):
            sep = "\n\n" if i == 0 else "\n"
            while len(line) > LIMIT:
                yield line[:LIMIT], sep
                line, sep = line[LIMIT:], ""
            yield line, sep


def _chunks(text: str):
    buf = ""
    for piece, sep in _pieces(text):
        if buf and len(buf) + len(sep) + len(piece) > LIMIT:
            yield buf
            buf = ""
        buf = f"{buf}{sep}{piece}" if buf else piece
    if buf:
        yield buf


def chat_ids() -> list[str]:
    """TELEGRAM_CHAT_ID: bir ya da virgülle ayrılmış birden çok chat id (ör. "123,456,-100789")."""
    raw = os.environ.get("TELEGRAM_CHAT_ID", "")
    return [c for c in (x.strip() for x in raw.replace(";", ",").replace(" ", ",").split(",")) if c]


def _post(token: str, chat: str, text: str) -> None:
    for part in _chunks(text):
        r = requests.post(f"https://api.telegram.org/bot{token}/sendMessage",
                          json={"chat_id": chat, "text": part, "parse_mode": "HTML",
                                "disable_web_page_preview": True}, timeout=30)
        if not r.ok:
            raise RuntimeError(f"Telegram hatası {r.status_code}: {r.text[:300]}")


def send(text: str, send_for_real: bool = True, chat: str | None = None) -> None:
    """Mesajı gönderir: chat verilmişse yalnız ona, yoksa listedeki herkese.
    Bir kişiye gönderilemezse (ör. botu engellemiş) diğerlerine gönderilmeye devam edilir."""
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    targets = [chat] if chat else chat_ids()
    if not send_for_real or not token or not targets:
        if send_for_real:
            print("[uyarı] TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID tanımlı değil; mesaj sadece ekrana yazılıyor.")
        print(text)
        return
    errors = []
    for c in targets:
        try:
            _post(token, c, text)
        except Exception as e:
            print(f"[uyarı] listedeki sohbetlerden birine gönderilemedi: {str(e)[:120]}")
            errors.append(e)
    if errors and len(errors) == len(targets):
        raise errors[0]


def send_animation(path, caption: str, chat: str) -> None:
    """Sessiz MP4/GIF animasyonu açıklamasıyla gönderir (ör. /start karşılama)."""
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    if not token:
        print(caption)
        return
    with open(path, "rb") as f:
        r = requests.post(f"https://api.telegram.org/bot{token}/sendAnimation",
                          data={"chat_id": chat, "caption": caption[:1024], "parse_mode": "HTML"},
                          files={"animation": ("acilis.mp4", f, "video/mp4")}, timeout=60)
    if not r.ok:
        raise RuntimeError(f"Telegram hatası {r.status_code}: {r.text[:300]}")


def find_chat_ids() -> list[tuple[str, str]]:
    """Bota son 24 saatte mesaj atan sohbetleri listeler (chat id bulmak için)."""
    token = os.environ["TELEGRAM_BOT_TOKEN"].strip()
    r = requests.get(f"https://api.telegram.org/bot{token}/getUpdates", timeout=30)
    r.raise_for_status()
    seen = {}
    for u in r.json().get("result", []):
        msg = u.get("message") or u.get("channel_post") or u.get("my_chat_member") or {}
        chat = msg.get("chat") or {}
        if "id" in chat:
            name = chat.get("title") or " ".join(filter(None, [chat.get("first_name"), chat.get("last_name")]))
            seen[str(chat["id"])] = f"{name} ({chat.get('type')})"
    return list(seen.items())


def get_updates(offset: int | None, timeout: int) -> list[dict]:
    """Bota gelen yeni mesajlar (long polling: yeni mesaj gelene ya da süre dolana kadar bekler)."""
    token = os.environ["TELEGRAM_BOT_TOKEN"].strip()
    params = {"timeout": int(timeout), "allowed_updates": '["message"]'}
    if offset is not None:
        params["offset"] = offset
    r = requests.get(f"https://api.telegram.org/bot{token}/getUpdates", params=params, timeout=timeout + 30)
    r.raise_for_status()
    return r.json().get("result", [])
