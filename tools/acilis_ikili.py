"""İkili şut açılış animasyonu: iki oyuncu (yüz fotoğraflı) iki yandan topa koşar, aynı anda
havalanıp vurur; top ekrana uçar, patlar, dolarlar fışkırır, oyuncular sevinir.

Yüz fotoğrafları depoya KONMAZ (depo herkese açık); dosya yolları komut satırından verilir:
  python tools/acilis_ikili.py YUZ1.png x0,y0,x1,y1 YUZ2.png x0,y0,x1,y1 CIKTI.mp4
(x0,y0,x1,y1: fotoğrafta kafayı içine alan elips kutusu)
"""
from __future__ import annotations

import math
import random
import subprocess
import sys
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageOps

sys.path.insert(0, str(Path(__file__).resolve().parent))
import acilis_animasyon as A  # noqa: E402

W, H, S = A.W, A.H, A.S
FPS, SEC = 30, 5.8
N = int(FPS * SEC)
T_RUN, T_KICK, T_BOOM = 1.7, 2.2, 2.75
BALL = (320, 292)
GROUND = 318
A.BOOM_X, A.BOOM_Y = 320, 150
random.seed(11)


def face(path: str, box: str, r: int) -> Image.Image:
    x0, y0, x1, y1 = (int(v) for v in box.split(","))
    im = ImageOps.exif_transpose(Image.open(path)).convert("RGB").crop((x0, y0, x1, y1))
    w, h = int(2 * r * S), int(2 * r * S * (y1 - y0) / (x1 - x0))
    im = im.resize((w, h), Image.LANCZOS)
    mask = Image.new("L", (w, h), 0)
    ImageDraw.Draw(mask).ellipse([2 * S, 2 * S, w - 2 * S, h - 2 * S], fill=255)
    mask = mask.filter(ImageFilter.GaussianBlur(2 * S))
    out = Image.new("RGBA", (w + 6 * S, h + 6 * S), (0, 0, 0, 0))
    ring = Image.new("L", out.size, 0)
    ImageDraw.Draw(ring).ellipse([0, 0, out.width - 1, out.height - 1], fill=255)
    out.paste((20, 20, 20, 255), (0, 0), ring)  # ince koyu kenar çizgisi (çizgi film havası)
    out.paste(im, (3 * S, 3 * S), mask)
    return out


class Player:
    def __init__(self, head: Image.Image, shirt, shorts, side: int):
        self.head, self.shirt, self.shorts, self.side = head, shirt, shorts, side  # side: -1 sol, +1 sağ

    def draw(self, img: Image.Image, x: float, gy: float, pose: str, ph: float, k: float = 0.0):
        """pose: run | kick (k: 0→1 havalanıp vurma) | cheer"""
        d = ImageDraw.Draw(img)
        f = -self.side  # baktığı yön: soldaki sağa (+1), sağdaki sola (-1) bakar
        lift = 0.0
        if pose == "run":
            sw = math.sin(ph)
            lean = 8 * f
            legs = [(28 * sw, 20 * max(0, -sw)), (-28 * sw, 20 * max(0, sw))]  # (uyluk açısı, diz bükümü)
            arms = [(-40 * sw, 60), (40 * sw, 60)]
            lift = 4 * abs(math.cos(ph))
        elif pose == "kick":
            lift = 70 * math.sin(math.pi * min(1, k) * 0.5 + 0.0) if k < 1 else 70
            lean = -14 * f
            legs = [(-75 + 160 * k, 0), (-30, 40)]       # vuran bacak geriden öne savrulur
            arms = [(120, 30), (-100, 30)]
        else:  # cheer
            lean = 0
            hop = abs(math.sin(ph)) * 10
            lift = hop
            legs = [(10, 0), (-10, 0)]
            wig = 8 * math.sin(ph * 2)
            arms = [(105 + wig, -80), (-105 - wig, 80)]  # yanlara açık, eller kafanın iki yanında yukarıda
        hip = (x, gy - 50 - lift)
        sh = (x + lean, gy - 90 - lift)

        def P(p):
            return (p[0] * S, p[1] * S)

        def limb(o, a_deg, l1, bend, l2, c1, c2, w1, w2):
            a = math.radians(a_deg)
            knee = (o[0] + f * math.sin(a) * l1, o[1] + math.cos(a) * l1)
            b = a - math.radians(bend)
            foot = (knee[0] + f * math.sin(b) * l2, knee[1] + math.cos(b) * l2)
            d.line([P(o), P(knee)], fill=c1, width=w1 * S, joint="curve")
            d.line([P(knee), P(foot)], fill=c2, width=w2 * S, joint="curve")
            for p, c, w in ((o, c1, w1), (knee, c2, w2), (foot, c2, w2)):
                d.ellipse([(p[0] - w / 2) * S, (p[1] - w / 2) * S, (p[0] + w / 2) * S, (p[1] + w / 2) * S], fill=c)
            return foot

        skin, sock = (225, 180, 145), (245, 245, 245)
        # arka bacak ve kol önce
        for i, (ang, bend) in enumerate(legs):
            foot = limb(hip, ang, 24, bend, 24, self.shorts if i == 0 else self.shorts, sock, 13, 10)
            d.ellipse([(foot[0] - 8) * S, (foot[1] - 5) * S, (foot[0] + 8) * S, (foot[1] + 4) * S], fill=(25, 25, 25))
        # gövde (forma)
        d.polygon([P((hip[0] - 15, hip[1] + 4)), P((hip[0] + 15, hip[1] + 4)),
                   P((sh[0] + 18, sh[1])), P((sh[0] - 18, sh[1]))], fill=self.shirt)
        d.line([P((sh[0] - 18, sh[1])), P((sh[0] + 18, sh[1]))], fill=self.shirt, width=8 * S)
        d.text(P((x + lean / 2, gy - 70 - lift)), "10" if self.side < 0 else "7",
               font=A.font(13), fill=(255, 255, 255), anchor="mm")
        def draw_arms():
            for ang, bend in arms:
                a = math.radians(ang)
                l1, l2 = (22, 21) if pose == "cheer" else (18, 16)
                el = (sh[0] + f * math.sin(a) * l1, sh[1] + math.cos(a) * l1)
                hd = (el[0] + f * math.sin(a - math.radians(bend * 0.5)) * l2,
                      el[1] + math.cos(a - math.radians(bend * 0.5)) * l2)
                d.line([P(sh), P(el)], fill=self.shirt, width=9 * S)
                d.line([P(el), P(hd)], fill=skin, width=7 * S)
                d.ellipse([(hd[0] - 5) * S, (hd[1] - 5) * S, (hd[0] + 5) * S, (hd[1] + 5) * S], fill=skin)
        draw_arms()
        # kafa (fotoğraf)
        hw, hh = self.head.size
        img.alpha_composite(self.head, (int(sh[0] * S - hw / 2), int((sh[1] - 4) * S - hh + 6 * S)))
        return hip, sh


def speed_lines(img: Image.Image, cx: float, cy: float, alpha: float, t: float) -> None:
    if alpha <= 0:
        return
    lay = Image.new("RGBA", img.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(lay)
    rnd = random.Random(int(t * 30))
    d.rectangle([0, 0, W * S, H * S], fill=(10, 20, 60, int(150 * alpha)))
    for _ in range(70):
        a = rnd.uniform(0, 2 * math.pi)
        r1 = rnd.uniform(90, 160)
        d.line([((cx + math.cos(a) * r1) * S, (cy + math.sin(a) * r1) * S),
                ((cx + math.cos(a) * 800) * S, (cy + math.sin(a) * 800) * S)],
               fill=(255, 255, 255, int(rnd.uniform(90, 200) * alpha)), width=rnd.choice([1, 2, 3]) * S)
    img.alpha_composite(lay)


def big_text(img: Image.Image, text: str, t: float, t0: float, t1: float) -> None:
    if not (t0 <= t <= t1):
        return
    k = (t - t0) / (t1 - t0)
    sc = 1.6 - 0.6 * min(1, k * 4)
    lay = Image.new("RGBA", img.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(lay)
    a = int(255 * min(1, (1 - k) * 4))
    d.text((W * S / 2, 72 * S), text, font=A.font(int(44 * sc)), fill=(255, 235, 60, a), anchor="mm",
           stroke_width=4 * S, stroke_fill=(180, 20, 20, a))
    lay = lay.transform(lay.size, Image.AFFINE, (1, 0.18, -0.18 * 72 * S, 0, 1, 0))  # italik eğim
    img.alpha_composite(lay)


def frame(i: int, bg: Image.Image, p1: Player, p2: Player) -> Image.Image:
    t = i / FPS
    img = bg.convert("RGBA")
    bx, by = BALL
    if t < T_RUN:  # koşu
        k = t / T_RUN
        x1, x2 = -40 + (bx - 62 + 40) * k, W + 40 - (W + 40 - bx - 62) * k
        p1.draw(img, x1, GROUND, "run", t * 15)
        p2.draw(img, x2, GROUND, "run", t * 15 + 1.3)
        A.draw_ball(img, bx, by - abs(math.sin(t * 4)) * 6, 20, t * 4)
    elif t < T_KICK:  # havalanma, anime hız çizgileri
        k = (t - T_RUN) / (T_KICK - T_RUN)
        speed_lines(img, bx, by - 40, min(1, k * 3), t)
        p1.draw(img, bx - 62 + 30 * k, GROUND, "kick", 0, k)
        p2.draw(img, bx + 62 - 30 * k, GROUND, "kick", 0, k)
        A.draw_ball(img, bx, by - 30 * k, 20 + 4 * k, 2 + t * 2)
        big_text(img, "İKİLİ ŞUT!", t, T_RUN + 0.05, T_KICK + 0.35)
    elif t < T_BOOM:  # vuruş: top ekrana doğru uçar
        k = A.ease_in((t - T_KICK) / (T_BOOM - T_KICK))
        speed_lines(img, bx, by - 40, max(0, 1 - (t - T_KICK) * 3), t)
        fall = min(1, (t - T_KICK) / 0.35)
        p1.draw(img, bx - 32 - 20 * fall, GROUND, "kick", 0, 1 - fall * 0.9)
        p2.draw(img, bx + 32 + 20 * fall, GROUND, "kick", 0, 1 - fall * 0.9)
        if t - T_KICK < 0.1:  # çarpışma anı parlaması
            fl = Image.new("RGBA", img.size, (0, 0, 0, 0))
            ImageDraw.Draw(fl).ellipse([(bx - 70) * S, (by - 110) * S, (bx + 70) * S, (by + 30) * S],
                                      fill=(255, 255, 220, 230))
            img.alpha_composite(fl.filter(ImageFilter.GaussianBlur(8 * S)))
        big_text(img, "İKİLİ ŞUT!", t, T_RUN + 0.05, T_KICK + 0.35)
        x = bx + (A.BOOM_X - bx) * k
        y = (by - 30) + (A.BOOM_Y - (by - 30)) * k
        A.draw_ball(img, x, y, 24 + 96 * k, t * 40)
    else:  # patlama, para, sevinç
        tb = t - T_BOOM
        p1.draw(img, bx - 140, GROUND + 20, "cheer", tb * 9)
        p2.draw(img, bx + 140, GROUND + 20, "cheer", tb * 9 + 1.5)
        if tb < 0.6:
            fl = Image.new("RGBA", img.size, (0, 0, 0, 0))
            fd = ImageDraw.Draw(fl)
            rr = 40 + 520 * tb
            cx, cy = A.BOOM_X, A.BOOM_Y
            fd.ellipse([(cx - rr) * S, (cy - rr) * S, (cx + rr) * S, (cy + rr) * S],
                       outline=(255, 230, 150, int(255 * (1 - tb / 0.6))), width=int(10 * S * (1 - tb / 0.6)) + 1)
            core = 140 * (1 - tb / 0.6) + 20
            fd.ellipse([(cx - core) * S, (cy - core) * S, (cx + core) * S, (cy + core) * S],
                       fill=(255, 245, 200, int(240 * max(0.0, 1 - tb / 0.3))))
            for kk in range(16):
                a = kk * 2 * math.pi / 16 + 0.2
                l1, l2 = 30 + 300 * tb, 90 + 600 * tb
                fd.line([((cx + math.cos(a) * l1) * S, (cy + math.sin(a) * l1) * S),
                         ((cx + math.cos(a) * l2) * S, (cy + math.sin(a) * l2) * S)],
                        fill=(255, 200, 60, int(220 * (1 - tb / 0.6))), width=4 * S)
            img.alpha_composite(fl.filter(ImageFilter.GaussianBlur(3 * S)))
            if tb < 0.08:
                img.alpha_composite(Image.new("RGBA", img.size, (255, 255, 255, int(200 * (1 - tb / 0.08)))))
        for p in A.PIECES:
            A.draw_piece(img, p, tb)
        for p in A.RAIN:
            if tb > p.t0:
                A.draw_rain(img, p, tb - p.t0)
        A.title(img, min(1.0, max(0.0, (tb - 0.35) / 0.4)), t)
    out = img.convert("RGB").resize((W, H), Image.LANCZOS)
    if T_BOOM <= t < T_BOOM + 0.25 or T_KICK <= t < T_KICK + 0.12:
        dx = int(6 * math.sin(t * 90))
        out = out.transform(out.size, Image.AFFINE, (1, 0, dx, 0, 1, 0))
    return out


def main() -> None:
    f1, b1, f2, b2, out = sys.argv[1:6]
    p1 = Player(face(f1, b1, 27), (200, 30, 40), (240, 240, 240), -1)
    p2 = Player(face(f2, b2, 27), (30, 70, 190), (240, 240, 240), +1)
    bg = A.pitch()
    tmp = Path(tempfile.mkdtemp())
    for i in range(N):
        frame(i, bg, p1, p2).save(tmp / f"f{i:04d}.png")
    out = Path(out)
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-framerate", str(FPS), "-i", str(tmp / "f%04d.png"),
                    "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "20", "-preset", "slow",
                    "-movflags", "+faststart", "-an", str(out)], check=True)
    gif = out.with_suffix(".gif")
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(out), "-vf",
                    "fps=20,split[a][b];[a]palettegen=max_colors=160:stats_mode=diff[p];"
                    "[b][p]paletteuse=dither=bayer:bayer_scale=4:diff_mode=rectangle", "-loop", "0", str(gif)],
                   check=True)
    prev = out.parent / "onizleme"
    prev.mkdir(exist_ok=True)
    for k in (20, 45, 58, 66, 72, 80, 95, 160):
        Image.open(tmp / f"f{k:04d}.png").save(prev / f"{k}.png")
    print(out, out.stat().st_size // 1024, "KB;", gif, gif.stat().st_size // 1024, "KB")


if __name__ == "__main__":
    main()
