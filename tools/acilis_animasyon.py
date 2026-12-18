"""Botun açılış animasyonu: dönen top çekilir, ekrana doğru uçar, patlar; dolarlar ve
altın paralar fışkırır. Çıktı: assets/acilis.mp4 (640x360, sessiz MP4 = Telegram'da GIF gibi oynar).

Çalıştırma: python tools/acilis_animasyon.py   (ffmpeg gerekir)
"""
from __future__ import annotations

import math
import random
import shutil
import subprocess
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

W, H, S = 640, 360, 2          # çıktı boyutu ve kenar yumuşatma için 2 kat çizim
FPS, SEC = 30, 4.6
N = int(FPS * SEC)
ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "assets" / "acilis.mp4"
FONT_B = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
random.seed(7)

T_KICK, T_BOOM = 1.25, 1.95    # vuruş ve patlama anı (saniye)
BALL_X0, BALL_Y0 = 190, 262    # topun ilk yeri (çıktı pikseli)
BOOM_X, BOOM_Y = 400, 165      # patlama yeri


def font(size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(FONT_B, size * S)


# ------------------------------------------------------------------ arka plan
def pitch() -> Image.Image:
    img = Image.new("RGB", (W * S, H * S))
    d = ImageDraw.Draw(img)
    for y in range(H * S):  # gece stadyumu: üstte koyu, aşağı doğru çim
        t = y / (H * S)
        d.line([(0, y), (W * S, y)], fill=(int(8 + 10 * t), int(20 + 70 * t), int(30 + 20 * t)))
    horizon = int(H * S * 0.52)
    for i in range(10):  # perspektifli çim şeritleri
        y0 = horizon + int((H * S - horizon) * (i / 10) ** 1.6)
        y1 = horizon + int((H * S - horizon) * ((i + 1) / 10) ** 1.6)
        c = (22, 112, 48) if i % 2 else (28, 128, 56)
        d.rectangle([0, y0, W * S, y1], fill=c)
    # orta saha çizgisi ve yuvarlağı (perspektif)
    lc = (210, 235, 215)
    d.line([(W * S * 0.5, horizon), (W * S * 0.5, H * S)], fill=lc, width=3 * S)
    d.ellipse([W * S * 0.5 - 150 * S, H * S * 0.66, W * S * 0.5 + 150 * S, H * S * 0.98], outline=lc, width=3 * S)
    d.line([(0, horizon), (W * S, horizon)], fill=lc, width=2 * S)
    # projektör ışıkları
    glow = Image.new("RGB", img.size, (0, 0, 0))
    g = ImageDraw.Draw(glow)
    for x in (90, 550):
        g.ellipse([(x - 60) * S, 10 * S, (x + 60) * S, 70 * S], fill=(255, 250, 220))
    glow = glow.filter(ImageFilter.GaussianBlur(40 * S))
    img = Image.blend(img, Image.eval(glow, lambda v: v), 0.0)
    return Image.composite(glow, img, glow.convert("L").point(lambda v: min(255, v)))


# ------------------------------------------------------------------ top
PHI = (1 + 5 ** 0.5) / 2
ICO = [(0, s1, s2 * PHI) for s1 in (-1, 1) for s2 in (-1, 1)] + \
      [(s1, s2 * PHI, 0) for s1 in (-1, 1) for s2 in (-1, 1)] + \
      [(s2 * PHI, 0, s1) for s1 in (-1, 1) for s2 in (-1, 1)]
ICO = [tuple(c / math.sqrt(1 + PHI ** 2) for c in v) for v in ICO]


def rot(v, a, b):
    x, y, z = v
    x, z = x * math.cos(a) + z * math.sin(a), -x * math.sin(a) + z * math.cos(a)
    y, z = y * math.cos(b) - z * math.sin(b), y * math.sin(b) + z * math.cos(b)
    return x, y, z


def draw_ball(img: Image.Image, cx: float, cy: float, r: float, ang: float) -> None:
    """Gölgeli futbol topu; beşgenler küre üzerinde döner (ikosahedron köşeleri)."""
    cx, cy, r = cx * S, cy * S, r * S
    size = int(2 * r) + 4
    ball = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(ball)
    o = size / 2
    d.ellipse([o - r, o - r, o + r, o + r], fill=(245, 245, 245, 255))
    for v in ICO:
        x, y, z = rot(v, ang, 0.45)
        if z <= 0.05:
            continue
        pr = r * 0.36 * (0.35 + 0.65 * z)  # kenara yaklaştıkça basıklaşır
        px, py = o + x * r * 0.97, o + y * r * 0.97
        tilt = math.atan2(y, x)
        pts = []
        for k in range(5):
            t = tilt + k * 2 * math.pi / 5
            dx, dy = math.cos(t) * pr, math.sin(t) * pr
            # küre üzerinde merkeze doğru basıklık
            along = dx * math.cos(tilt) + dy * math.sin(tilt)
            perp = -dx * math.sin(tilt) + dy * math.cos(tilt)
            along *= max(z, 0.25)
            pts.append((px + along * math.cos(tilt) - perp * math.sin(tilt),
                        py + along * math.sin(tilt) + perp * math.cos(tilt)))
        d.polygon(pts, fill=(25, 25, 30, 255))
    # gölgelendirme: sol üstten ışık
    shade = Image.new("L", (size, size), 0)
    sd = ImageDraw.Draw(shade)
    for i in range(24):
        k = i / 24
        rr = r * (1 - k)
        sx, sy = o - r * 0.35 * k, o - r * 0.35 * k
        sd.ellipse([sx - rr, sy - rr, sx + rr, sy + rr], fill=int(150 * (1 - k) ** 2))
    dark = Image.new("RGBA", (size, size), (0, 10, 30, 0))
    dark.putalpha(Image.eval(shade, lambda v: v))
    mask = Image.new("L", (size, size), 0)
    ImageDraw.Draw(mask).ellipse([o - r, o - r, o + r, o + r], fill=255)
    ball = Image.alpha_composite(ball, Image.composite(dark, Image.new("RGBA", (size, size)), mask))
    hl = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    ImageDraw.Draw(hl).ellipse([o - r * 0.55, o - r * 0.6, o - r * 0.1, o - r * 0.2], fill=(255, 255, 255, 90))
    ball = Image.alpha_composite(ball, hl.filter(ImageFilter.GaussianBlur(r * 0.08)))
    img.alpha_composite(ball, (int(cx - o), int(cy - o)))


# ------------------------------------------------------------------ para
def bill(w: int = 46, h: int = 22) -> Image.Image:
    b = Image.new("RGBA", (w * S, h * S), (0, 0, 0, 0))
    d = ImageDraw.Draw(b)
    d.rounded_rectangle([0, 0, w * S - 1, h * S - 1], radius=3 * S, fill=(118, 178, 96, 255),
                        outline=(40, 95, 45, 255), width=2 * S)
    d.rounded_rectangle([4 * S, 4 * S, w * S - 5 * S, h * S - 5 * S], radius=2 * S, outline=(70, 130, 70, 255), width=S)
    d.ellipse([w * S / 2 - 8 * S, h * S / 2 - 8 * S, w * S / 2 + 8 * S, h * S / 2 + 8 * S], fill=(160, 205, 140, 255))
    d.text((w * S / 2, h * S / 2), "$", font=font(14), fill=(30, 80, 35, 255), anchor="mm")
    return b


def coin(r: int = 11) -> Image.Image:
    c = Image.new("RGBA", (2 * r * S + 2, 2 * r * S + 2), (0, 0, 0, 0))
    d = ImageDraw.Draw(c)
    d.ellipse([0, 0, 2 * r * S, 2 * r * S], fill=(250, 196, 40, 255), outline=(190, 130, 10, 255), width=2 * S)
    d.ellipse([3 * S, 3 * S, 2 * r * S - 3 * S, 2 * r * S - 3 * S], outline=(255, 225, 120, 255), width=S)
    d.text((r * S, r * S), "$", font=font(13), fill=(170, 110, 0, 255), anchor="mm")
    return c


BILL, COIN = bill(), coin()


class Piece:
    def __init__(self, kind: str):
        self.kind = kind
        a = random.uniform(0, 2 * math.pi)
        sp = random.uniform(160, 520)
        self.vx, self.vy = math.cos(a) * sp, math.sin(a) * sp - random.uniform(60, 200)
        self.rot = random.uniform(0, 360)
        self.vrot = random.uniform(-420, 420)
        self.flip = random.uniform(0, 2 * math.pi)
        self.vflip = random.uniform(5, 14)
        self.scale = random.uniform(0.75, 1.25)

    def state(self, t: float):
        g = 380  # yerçekimi; banknotlar havada süzülsün diye sürtünme
        drag = 1.6 if self.kind == "bill" else 0.6
        k = (1 - math.exp(-drag * t)) / drag
        x = BOOM_X + self.vx * k
        y = BOOM_Y + self.vy * k + 0.5 * g * t * t * (0.55 if self.kind == "bill" else 1.0)
        return x, y, self.rot + self.vrot * t, abs(math.cos(self.flip + self.vflip * t))


PIECES = [Piece("bill") for _ in range(34)] + [Piece("coin") for _ in range(30)]


class Rain:
    """Patlamadan sonra yukarıdan süzülerek yağan paralar."""
    def __init__(self):
        self.kind = random.choice(["bill", "bill", "coin"])
        self.x = random.uniform(20, W - 20)
        self.t0 = random.uniform(0.3, 2.4)
        self.v = random.uniform(70, 130)
        self.sway = random.uniform(15, 35)
        self.ph = random.uniform(0, 6.3)
        self.scale = random.uniform(0.6, 1.0)
        self.vflip = random.uniform(3, 8)


RAIN = [Rain() for _ in range(40)]


def draw_rain(img: Image.Image, p: Rain, t: float) -> None:
    src = BILL if p.kind == "bill" else COIN
    fl = abs(math.cos(p.ph + p.vflip * t))
    w, h = src.size
    im = src.resize((max(2, int(w * p.scale * (0.25 + 0.75 * fl))), max(2, int(h * p.scale))), Image.BICUBIC)
    im = im.rotate(20 * math.sin(p.ph + 3 * t), expand=True, resample=Image.BICUBIC)
    x = p.x + p.sway * math.sin(p.ph + 2.5 * t)
    y = -20 + p.v * t
    img.alpha_composite(im, (int(x * S - im.width / 2), int(y * S - im.height / 2)))


def draw_piece(img: Image.Image, p: Piece, t: float) -> None:
    x, y, ang, fl = p.state(t)
    src = BILL if p.kind == "bill" else COIN
    w, h = src.size
    sx = max(2, int(w * p.scale * (0.25 + 0.75 * fl)))
    im = src.resize((sx, max(2, int(h * p.scale))), Image.BICUBIC).rotate(ang, expand=True, resample=Image.BICUBIC)
    img.alpha_composite(im, (int(x * S - im.width / 2), int(y * S - im.height / 2)))


# ------------------------------------------------------------------ yazılar
def title(img: Image.Image, alpha: float, t: float) -> None:
    if alpha <= 0:
        return
    layer = Image.new("RGBA", img.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    pulse = 1 + 0.03 * math.sin(t * 6)
    f = font(int(46 * pulse))
    a = int(255 * alpha)
    d.text((W * S / 2 + 3 * S, 70 * S + 3 * S), "SkorMaster", font=f, fill=(0, 0, 0, int(a * 0.6)), anchor="mm")
    d.text((W * S / 2, 70 * S), "SkorMaster", font=f, fill=(255, 214, 64, a), anchor="mm",
           stroke_width=2 * S, stroke_fill=(120, 70, 0, a))
    d.text((W * S / 2, 112 * S), "Günün tahminleri hazır!", font=font(18), fill=(255, 255, 255, a), anchor="mm",
           stroke_width=S, stroke_fill=(0, 0, 0, a))
    img.alpha_composite(layer)


# ------------------------------------------------------------------ sahne
def ease_in(x: float) -> float:
    return x * x * x


def frame(i: int, bg: Image.Image) -> Image.Image:
    t = i / FPS
    img = bg.convert("RGBA")
    fx = Image.new("RGBA", img.size, (0, 0, 0, 0))  # yarı saydam çizimler (iz, gölge, kıvılcım)
    d = ImageDraw.Draw(fx)

    if t < T_BOOM:
        if t < T_KICK:  # yerinde dönüp hafifçe zıplıyor
            hop = abs(math.sin(t * 5.2)) * 22 * (1 - t / T_KICK * 0.4)
            x, y, r = BALL_X0, BALL_Y0 - hop, 30
            ang = t * 7
        else:           # vuruş: ekrana doğru hızla büyüyerek uçar
            k = ease_in((t - T_KICK) / (T_BOOM - T_KICK))
            x = BALL_X0 + (BOOM_X - BALL_X0) * k
            y = BALL_Y0 + (BOOM_Y - BALL_Y0) * k - 40 * math.sin(math.pi * k)
            r = 30 + 85 * k
            ang = T_KICK * 7 + (t - T_KICK) * 40
            for j in range(1, 7):  # hız izi
                kj = ease_in(max(0, (t - T_KICK) / (T_BOOM - T_KICK) - j * 0.05))
                xj = BALL_X0 + (BOOM_X - BALL_X0) * kj
                yj = BALL_Y0 + (BOOM_Y - BALL_Y0) * kj - 40 * math.sin(math.pi * kj)
                rj = (30 + 85 * kj) * 0.85
                d.ellipse([(xj - rj) * S, (yj - rj) * S, (xj + rj) * S, (yj + rj) * S],
                          fill=(255, 255, 255, int(45 / j)))
            for j in range(5):  # rüzgâr çizgileri
                yy = y + (j - 2) * r * 0.35
                d.line([((x - r * 1.2 - 60) * S, (yy + 25) * S), ((x - r * 0.9) * S, yy * S)],
                       fill=(255, 255, 255, 120), width=2 * S)
        # gölge
        sh = 30 if t < T_KICK else 30 * (1 - (t - T_KICK) / (T_BOOM - T_KICK))
        if sh > 2:
            d.ellipse([(BALL_X0 - sh) * S, (BALL_Y0 + 26) * S, (BALL_X0 + sh) * S, (BALL_Y0 + 34) * S],
                      fill=(0, 0, 0, 90))
        if T_KICK - 0.08 < t < T_KICK + 0.12:  # vuruş anı kıvılcımı
            for k in range(10):
                a = k * 2 * math.pi / 10
                d.line([((BALL_X0 - 34) * S, BALL_Y0 * S),
                        ((BALL_X0 - 34 + math.cos(a) * 26) * S, (BALL_Y0 + math.sin(a) * 26) * S)],
                       fill=(255, 240, 160, 230), width=3 * S)
        img.alpha_composite(fx.filter(ImageFilter.GaussianBlur(2 * S)))
        draw_ball(img, x, y, r, ang)
    else:
        tb = t - T_BOOM
        # patlama: parlama + şok dalgası
        if tb < 0.6:
            fl = Image.new("RGBA", img.size, (0, 0, 0, 0))
            fd = ImageDraw.Draw(fl)
            rr = 40 + 520 * tb
            fd.ellipse([(BOOM_X - rr) * S, (BOOM_Y - rr) * S, (BOOM_X + rr) * S, (BOOM_Y + rr) * S],
                       outline=(255, 230, 150, int(255 * (1 - tb / 0.6))), width=int(10 * S * (1 - tb / 0.6)) + 1)
            core = 140 * (1 - tb / 0.6) + 20
            fd.ellipse([(BOOM_X - core) * S, (BOOM_Y - core) * S, (BOOM_X + core) * S, (BOOM_Y + core) * S],
                       fill=(255, 245, 200, int(240 * max(0.0, 1 - tb / 0.3))))
            for k in range(16):
                a = k * 2 * math.pi / 16 + 0.2
                l1, l2 = 30 + 300 * tb, 90 + 600 * tb
                fd.line([((BOOM_X + math.cos(a) * l1) * S, (BOOM_Y + math.sin(a) * l1) * S),
                         ((BOOM_X + math.cos(a) * l2) * S, (BOOM_Y + math.sin(a) * l2) * S)],
                        fill=(255, 200, 60, int(220 * (1 - tb / 0.6))), width=4 * S)
            img.alpha_composite(fl.filter(ImageFilter.GaussianBlur(3 * S)))
            if tb < 0.08:  # ilk karelerde ekran beyaza parlar
                img.alpha_composite(Image.new("RGBA", img.size, (255, 255, 255, int(200 * (1 - tb / 0.08)))))
        for p in PIECES:
            draw_piece(img, p, tb)
        for p in RAIN:
            if tb > p.t0:
                draw_rain(img, p, tb - p.t0)
        title(img, min(1.0, max(0.0, (tb - 0.35) / 0.4)), t)

    out = img.convert("RGB").resize((W, H), Image.LANCZOS)
    if T_BOOM <= t < T_BOOM + 0.25:  # sarsıntı
        dx = int(6 * math.sin(t * 90))
        out = out.transform(out.size, Image.AFFINE, (1, 0, dx, 0, 1, 0))
    return out


def main() -> None:
    bg = pitch()
    tmp = Path(tempfile.mkdtemp())
    for i in range(N):
        frame(i, bg).save(tmp / f"f{i:04d}.png")
    OUT.parent.mkdir(exist_ok=True)
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-framerate", str(FPS), "-i", str(tmp / "f%04d.png"),
                    "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "20", "-preset", "slow",
                    "-movflags", "+faststart", "-an", str(OUT)], check=True)
    for k in (15, 40, 56, 62, 75, 110):  # önizleme kareleri
        shutil.copy(tmp / f"f{k:04d}.png", OUT.parent / f"_onizleme_{k}.png")
    shutil.rmtree(tmp)
    print(f"{OUT} ({OUT.stat().st_size // 1024} KB, {N} kare)")


if __name__ == "__main__":
    main()
