"""İkili şut açılış animasyonu: bir Galatasaraylı (parçalı sarı-kırmızı forma, pala bıyık) ve bir
Beşiktaşlı (siyah-beyaz çubuklu forma, bere + sakal) çizgi film karakteri iki yandan topa koşar,
aynı anda havalanıp vurur; top ekrana uçar, patlar, dolarlar fışkırır, ikisi birlikte sevinir.

  python tools/acilis_ikili.py [CIKTI.mp4]     (varsayılan: assets/acilis_ikili.mp4; yanına .gif)
"""
from __future__ import annotations

import math
import random
import subprocess
import sys
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

sys.path.insert(0, str(Path(__file__).resolve().parent))
import acilis_animasyon as A  # noqa: E402

A_DIR = Path(__file__).resolve().parent.parent / "assets"

W, H, S = A.W, A.H, A.S
FPS, SEC = 30, 5.8
N = int(FPS * SEC)
T_RUN, T_KICK, T_BOOM = 1.7, 2.2, 2.75
BALL = (320, 292)
GROUND = 318
A.BOOM_X, A.BOOM_Y = 320, 150
random.seed(11)


YELLOW, RED = (253, 190, 20), (190, 20, 40)
BLACK, WHITE = (25, 25, 28), (245, 245, 245)
SKIN = (232, 186, 150)
INK = (30, 22, 18)
# Taraftar formaları: GS parçalı sarı-kırmızı, BJK siyah-beyaz çubuklu (sadece renkler, arma yok)
GS = dict(pattern="parcali", sleeves=(YELLOW, RED), shorts=RED, socks=YELLOW, num="10", head="gs")
BJK = dict(pattern="cubuklu", sleeves=(BLACK, BLACK), shorts=BLACK, socks=WHITE, num="7", head="bjk")


def cartoon_head(style: str, look: int, r: int = 25) -> Image.Image:
    """Çizgi film kafa: koca gözler, kocaman sırıtış. gs: kıvırcık saç + pala bıyık,
    bjk: siyah-beyaz bere + gür sakal. look: gözbebeklerinin baktığı yön (+1 sağ, -1 sol)."""
    w, h = int(2.6 * r * S), int(2.9 * r * S)
    im = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    cx, cy = w / 2, h * 0.56
    R = r * S
    ow = max(2, int(1.6 * S))

    def E(x, y, rx, ry, **kw):
        d.ellipse([cx + (x - rx) * R, cy + (y - ry) * R, cx + (x + rx) * R, cy + (y + ry) * R], **kw)

    E(-1.0, 0.1, 0.2, 0.26, fill=SKIN, outline=INK, width=ow)  # kulaklar
    E(1.0, 0.1, 0.2, 0.26, fill=SKIN, outline=INK, width=ow)
    if style == "gs":
        for k in range(9):  # kıvırcık saç (yüzün arkasında kabarık)
            a = math.pi * (1.05 + k * 0.9 / 8)
            E(math.cos(a) * 0.82, -0.12 + math.sin(a) * 0.9, 0.3, 0.3, fill=(30, 22, 18))
    E(0, 0, 1.0, 1.08, fill=SKIN, outline=INK, width=ow)  # yüz
    if style == "gs":
        d.chord([cx - 0.98 * R, cy - 1.1 * R, cx + 0.98 * R, cy + 0.2 * R], 190, 350, fill=(30, 22, 18))
        for k in range(6):
            E(-0.62 + k * 0.25, -0.72, 0.17, 0.15, fill=(30, 22, 18))
    else:
        # gür sakal: çeneyi saran koyu yarım ay
        d.chord([cx - 1.0 * R, cy - 0.35 * R, cx + 1.0 * R, cy + 1.12 * R], 0, 180, fill=(55, 40, 32))
        E(0, 0.62, 0.62, 0.44, fill=(55, 40, 32))
        # bere: siyah-beyaz bant + ponpon
        d.chord([cx - 1.05 * R, cy - 1.25 * R, cx + 1.05 * R, cy + 0.35 * R], 180, 360, fill=BLACK,
                outline=INK, width=ow)
        d.rectangle([cx - 1.07 * R, cy - 0.5 * R, cx + 1.07 * R, cy - 0.3 * R], fill=WHITE, outline=INK, width=ow)
        for k in range(-3, 4):
            d.rectangle([cx + (k * 0.3 - 0.07) * R, cy - 0.5 * R, cx + (k * 0.3 + 0.07) * R, cy - 0.3 * R],
                        fill=BLACK)
        E(0, -1.08, 0.2, 0.2, fill=WHITE, outline=INK, width=ow)
    # kaşlar (kalın, havaya kalkmış)
    for sx in (-1, 1):
        d.line([cx + sx * 0.66 * R, cy - 0.3 * R, cx + sx * 0.4 * R, cy - 0.38 * R, cx + sx * 0.16 * R, cy - 0.27 * R], fill=INK,
               width=int(0.13 * R))
    # koca gözler
    for sx in (-1, 1):
        E(sx * 0.38, 0.12, 0.27, 0.31, fill=WHITE, outline=INK, width=ow)
        E(sx * 0.38 + look * 0.1, 0.16, 0.13, 0.16, fill=INK)
        E(sx * 0.38 + look * 0.1 - 0.05, 0.1, 0.045, 0.045, fill=WHITE)
    E(look * 0.06, 0.48, 0.2, 0.15, fill=(210, 140, 115), outline=INK, width=ow)  # burun
    # kocaman açık sırıtış
    d.chord([cx - 0.55 * R, cy + 0.35 * R, cx + 0.55 * R, cy + 1.0 * R], 0, 180, fill=(120, 20, 30),
            outline=INK, width=ow)
    d.rectangle([cx - 0.42 * R, cy + 0.68 * R, cx + 0.42 * R, cy + 0.76 * R], fill=WHITE)
    E(0.05, 0.9, 0.2, 0.07, fill=(230, 90, 100))
    if style == "gs":  # pala bıyık
        for sx in (-1, 1):
            d.chord([cx + (sx * 0.5 - 0.42) * R, cy + 0.48 * R, cx + (sx * 0.5 + 0.42) * R, cy + 0.82 * R],
                    180, 360, fill=(30, 22, 18))
    return im


class Player:
    def __init__(self, kit: dict, side: int):
        self.kit, self.side = kit, side  # side: -1 sol, +1 sağ
        self.shorts = kit["shorts"]
        self.head = cartoon_head(kit["head"], -side)

    def torso(self, img: Image.Image, pts: list) -> None:
        """Forma gövdesi: parçalı (yarı sarı yarı kırmızı) ya da çubuklu (siyah-beyaz)."""
        m = Image.new("L", img.size, 0)
        ImageDraw.Draw(m).polygon(pts, fill=255)
        box = m.getbbox()
        if box is None:  # ekran dışında
            return
        x0, y0, x1, y1 = box
        pat = Image.new("RGB", (x1 - x0, y1 - y0), YELLOW)
        pd = ImageDraw.Draw(pat)
        mid = (x1 - x0) / 2
        if self.kit["pattern"] == "parcali":
            pd.rectangle([mid, 0, x1 - x0, y1 - y0], fill=RED)
        else:
            pat.paste(WHITE, (0, 0, pat.width, pat.height))
            sw = 5 * S
            k = -int(mid // sw) - 1
            while mid + k * sw < pat.width:
                if k % 2 == 0:
                    pd.rectangle([mid + k * sw, 0, mid + (k + 1) * sw, pat.height], fill=BLACK)
                k += 1
        img.paste(pat, (x0, y0), m.crop((x0, y0, x1, y1)))
        ImageDraw.Draw(img).line(pts + [pts[0]], fill=INK, width=int(1.5 * S), joint="curve")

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

        skin, sock = SKIN, self.kit["socks"]
        # arka bacak ve kol önce
        for i, (ang, bend) in enumerate(legs):
            foot = limb(hip, ang, 24, bend, 24, self.shorts if i == 0 else self.shorts, sock, 13, 10)
            d.ellipse([(foot[0] - 8) * S, (foot[1] - 5) * S, (foot[0] + 8) * S, (foot[1] + 4) * S], fill=(25, 25, 25))
        # gövde (forma)
        self.torso(img, [P((hip[0] - 15, hip[1] + 4)), P((hip[0] + 15, hip[1] + 4)),
                         P((sh[0] + 20, sh[1] + 2)), P((sh[0] + 14, sh[1] - 4)),
                         P((sh[0] - 14, sh[1] - 4)), P((sh[0] - 20, sh[1] + 2))])
        d.text(P((x + lean / 2, gy - 70 - lift)), self.kit["num"],
               font=A.font(13), fill=(255, 255, 255), anchor="mm", stroke_width=2 * S, stroke_fill=INK)
        def draw_arms():
            for (ang, bend), sleeve in zip(arms, self.kit["sleeves"]):
                a = math.radians(ang)
                l1, l2 = (22, 21) if pose == "cheer" else (18, 16)
                el = (sh[0] + f * math.sin(a) * l1, sh[1] + math.cos(a) * l1)
                hd = (el[0] + f * math.sin(a - math.radians(bend * 0.5)) * l2,
                      el[1] + math.cos(a - math.radians(bend * 0.5)) * l2)
                d.line([P(sh), P(el)], fill=sleeve, width=9 * S)
                d.line([P(el), P(hd)], fill=skin, width=7 * S)
                d.ellipse([(hd[0] - 5) * S, (hd[1] - 5) * S, (hd[0] + 5) * S, (hd[1] + 5) * S], fill=skin)
        draw_arms()
        # kafa (çizgi film)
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
    out = sys.argv[1] if len(sys.argv) > 1 else str(A_DIR / "acilis_ikili.mp4")
    p1 = Player(GS, -1)   # solda Galatasaraylı
    p2 = Player(BJK, +1)  # sağda Beşiktaşlı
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
