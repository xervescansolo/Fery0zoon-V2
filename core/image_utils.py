"""Original Pillow image generation + filters. No scraped templates."""
from __future__ import annotations

import io
import math
import random
import re
import textwrap

from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps

WATERMARK = "Fery0zoon"


def font(size: int):
    for path in ("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
                 "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"):
        try:
            return ImageFont.truetype(path, size)
        except Exception:
            continue
    return ImageFont.load_default()


def load_image(raw: bytes, max_side: int = 1024) -> Image.Image:
    img = Image.open(io.BytesIO(raw)).convert("RGBA")
    img.thumbnail((max_side, max_side))
    return img


def clean_text(text: str) -> str:
    keep = [ch for ch in str(text)
            if ord(ch) in (10, 9) or 32 <= ord(ch) <= 0x24F or ch in "“”‘’–—•"]
    return re.sub(r" {2,}", " ", "".join(keep)).strip()


def card(title: str, lines: list[str], width: int = 900, height: int = 520,
         bg=(24, 25, 34), accent=(88, 101, 242), watermark: bool = True) -> Image.Image:
    # diagonal gradient + soft accent glow, rounded inner panel
    small = Image.new("RGB", (48, 28)); px = small.load()
    for yy in range(28):
        for xx in range(48):
            k = (xx / 48 + yy / 28) / 2
            px[xx, yy] = tuple(int(bg[i] + (accent[i] * 0.35 - bg[i]) * k) for i in range(3))
    img = small.resize((width, height), Image.BILINEAR).convert("RGBA")
    glow = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    ImageDraw.Draw(glow).ellipse([width - 420, -260, width + 160, 320], fill=accent + (90,))
    img.alpha_composite(glow.filter(ImageFilter.GaussianBlur(90)))
    d = ImageDraw.Draw(img, "RGBA")
    d.rounded_rectangle([26, 26, width - 26, height - 26], radius=26,
                        fill=(18, 19, 28, 205), outline=accent + (160,), width=3)
    d.rounded_rectangle([26, 26, 40, height - 26], radius=7, fill=accent)
    d.text((64, 52), clean_text(title)[:56], font=font(46), fill=(255, 255, 255))
    y = 140
    for line in lines:
        for part in textwrap.wrap(clean_text(line), width=50) or [""]:
            d.text((64, y), part, font=font(34), fill=(226, 228, 240))
            y += 50
            if y > height - 100:
                break
    if watermark:
        d.text((width - 48, height - 44), WATERMARK, font=font(24),
               fill=(155, 160, 178), anchor="rb")
    return img.convert("RGB")


def caption_image(img: Image.Image, top: str = "", bottom: str = "") -> Image.Image:
    img = img.convert("RGB")
    d = ImageDraw.Draw(img)
    size = max(24, img.width // 12)
    for text, y in ((top, 16), (bottom, img.height - size - 24)):
        if not text:
            continue
        for part in textwrap.wrap(text.upper(), width=24):
            w = d.textlength(part, font=font(size))
            x = max(8, (img.width - w) / 2)
            for dx, dy in ((-2, 0), (2, 0), (0, -2), (0, 2)):
                d.text((x + dx, y + dy), part, font=font(size), fill=(0, 0, 0))
            d.text((x, y), part, font=font(size), fill=(255, 255, 255))
            y += size + 6
    return img


def apply_filter(img: Image.Image, name: str, text: str = "") -> Image.Image:
    img = img.convert("RGBA")
    if name == "grayscale":
        return ImageOps.grayscale(img).convert("RGBA")
    if name == "invert":
        return ImageOps.invert(img.convert("RGB")).convert("RGBA")
    if name == "blur":
        return img.filter(ImageFilter.GaussianBlur(6))
    if name == "pixelate":
        small = img.resize((max(8, img.width // 24), max(8, img.height // 24)), Image.NEAREST)
        return small.resize(img.size, Image.NEAREST)
    if name == "flip":
        return ImageOps.mirror(img)
    if name == "rotate":
        return img.rotate(90, expand=True)
    if name == "deepfry":
        out = ImageOps.autocontrast(img.convert("RGB"))
        out = ImageOps.posterize(out, 3).filter(ImageFilter.SHARPEN)
        return out.convert("RGBA")
    if name == "paint":
        return img.filter(ImageFilter.SMOOTH_MORE).filter(ImageFilter.EDGE_ENHANCE)
    if name == "swirl":
        return _swirl(img)
    if name == "fisheye":
        return _fisheye(img)
    if name == "ghost":
        ghost = img.copy()
        ghost.putalpha(90)
        out = Image.new("RGBA", img.size, (0, 0, 0, 255))
        out.alpha_composite(ghost, (18, 0))
        out.alpha_composite(img, (0, 0))
        return out
    if name == "zoomblur":
        out = img.copy()
        for scale in (1.04, 1.08, 1.12):
            layer = img.resize((int(img.width * scale), int(img.height * scale)))
            x = (img.width - layer.width) // 2
            y = (img.height - layer.height) // 2
            layer.putalpha(70)
            out.alpha_composite(layer, (x, y))
        return out
    if name == "caption":
        return caption_image(img, bottom=text).convert("RGBA")
    if name == "meme":
        parts = text.split("|", 1)
        return caption_image(img, top=parts[0], bottom=parts[1] if len(parts) > 1 else "").convert("RGBA")
    if name == "motivate":
        canvas = Image.new("RGB", (img.width + 120, img.height + 220), (0, 0, 0))
        canvas.paste(img.convert("RGB"), (60, 40))
        d = ImageDraw.Draw(canvas)
        d.rectangle([55, 35, img.width + 65, img.height + 45], outline=(255, 255, 255), width=3)
        d.text((70, img.height + 70), (text or "MOTIVATION")[:48].upper(), font=font(40), fill=(255, 255, 255))
        return canvas.convert("RGBA")
    if name == "ahshit":
        return caption_image(img, bottom="ah shit, here we go again").convert("RGBA")
    return img


def _swirl(img: Image.Image) -> Image.Image:
    w, h = img.size
    out = Image.new("RGBA", (w, h))
    src = img.load()
    dst = out.load()
    cx, cy, radius = w / 2, h / 2, min(w, h) / 2
    for y in range(h):
        for x in range(w):
            dx, dy = x - cx, y - cy
            dist = math.hypot(dx, dy)
            angle = math.atan2(dy, dx) + (1 - min(dist / radius, 1)) * 2.2
            sx = int(cx + dist * math.cos(angle))
            sy = int(cy + dist * math.sin(angle))
            dst[x, y] = src[min(max(sx, 0), w - 1), min(max(sy, 0), h - 1)]
    return out


def _fisheye(img: Image.Image) -> Image.Image:
    w, h = img.size
    out = Image.new("RGBA", (w, h))
    src, dst = img.load(), out.load()
    cx, cy = w / 2, h / 2
    max_r = math.hypot(cx, cy)
    for y in range(h):
        for x in range(w):
            dx, dy = (x - cx) / max_r, (y - cy) / max_r
            r = math.hypot(dx, dy)
            factor = 0.55 + 0.45 * r
            sx = int(cx + dx * factor * max_r)
            sy = int(cy + dy * factor * max_r)
            dst[x, y] = src[min(max(sx, 0), w - 1), min(max(sy, 0), h - 1)]
    return out


def animated_frames(img: Image.Image, kind: str, frames: int = 16) -> list[Image.Image]:
    base = img.convert("RGBA")
    base.thumbnail((420, 420))
    out = []
    for i in range(frames):
        t = i / frames
        if kind == "spin":
            frame = base.rotate(t * 360, expand=False, resample=Image.BICUBIC)
        elif kind == "rainbow":
            hue = ImageOps.colorize(ImageOps.grayscale(base), black="black",
                                    white=tuple(int(127 + 127 * math.sin(6.28 * (t + off))) for off in (0, 0.33, 0.66)))
            frame = Image.blend(base.convert("RGB"), hue, 0.55).convert("RGBA")
        elif kind == "globe":
            scale_x = abs(math.cos(t * 6.28)) * 0.85 + 0.15
            squeezed = base.resize((max(8, int(base.width * scale_x)), base.height))
            frame = Image.new("RGBA", base.size, (10, 12, 30, 255))
            frame.alpha_composite(squeezed, ((base.width - squeezed.width) // 2, 0))
        else:  # pulse / generic
            scale = 1 + 0.08 * math.sin(t * 6.28)
            resized = base.resize((int(base.width * scale), int(base.height * scale)))
            frame = Image.new("RGBA", base.size, (0, 0, 0, 0))
            frame.alpha_composite(resized, ((base.width - resized.width) // 2,
                                            (base.height - resized.height) // 2))
        out.append(frame.convert("RGB"))
    return out


def scene_image(img: Image.Image, kind: str, label: str) -> Image.Image:
    """Original drawn scenes for makesweet-style commands."""
    canvas = Image.new("RGB", (1000, 700), (28, 32, 54))
    d = ImageDraw.Draw(canvas)
    thumb = img.convert("RGB")
    thumb.thumbnail((520, 420))
    scenes = {
        "billboard": ((240, 90), (18, 20, 30)), "flag": ((180, 120), (40, 90, 200)),
        "flag2": ((180, 120), (200, 60, 90)), "book": ((260, 110), (245, 238, 220)),
        "circuitboard": ((220, 130), (10, 90, 50)), "heartlocket": ((300, 130), (180, 30, 70)),
        "rubiks": ((280, 120), (30, 30, 30)), "toaster": ((280, 60), (150, 155, 170)),
        "valentine": ((220, 110), (255, 210, 225)), "fortunecookie": ((260, 180), (235, 190, 120)),
        "backtattoo": ((300, 110), (222, 184, 150)),
    }
    (x, y), bg = scenes.get(kind, ((240, 120), (40, 44, 70)))
    d.rounded_rectangle([x - 30, y - 30, x + thumb.width + 30, y + thumb.height + 30],
                        radius=28, fill=bg, outline=(255, 255, 255), width=4)
    canvas.paste(thumb, (x, y))
    d.text((50, 620), label[:64], font=font(36), fill=(255, 255, 255))
    d.text((760, 650), WATERMARK, font=font(24), fill=(255, 120, 120))
    return canvas


def random_gradient(width: int = 900, height: int = 520) -> Image.Image:
    a = tuple(random.randint(20, 160) for _ in range(3))
    b = tuple(random.randint(120, 255) for _ in range(3))
    img = Image.new("RGB", (width, height))
    px = img.load()
    for y in range(height):
        t = y / height
        row = tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))
        for x in range(width):
            px[x, y] = row
    return img


def welcome_card(avatar_raw: bytes | None, username: str, server: str,
                 member_count: int) -> Image.Image:
    """Boarding-pass welcome card: sunset city, avatar, passenger stub."""
    W, H = 1600, 900
    # sunset gradient sky
    small = Image.new("RGB", (1, 256)); px = small.load()
    stops = [(45, 8, 28), (140, 20, 35), (220, 60, 35), (255, 140, 60)]
    for y in range(256):
        k = y / 255 * (len(stops) - 1); i = min(int(k), len(stops) - 2); f = k - i
        px[0, y] = tuple(int(stops[i][c] + (stops[i + 1][c] - stops[i][c]) * f)
                         for c in range(3))
    img = small.resize((W, H)).convert("RGBA")
    d = ImageDraw.Draw(img, "RGBA")
    # sun + sea
    d.ellipse([300, 430, 470, 600], fill=(255, 205, 110, 255))
    d.rectangle([0, 620, W, H], fill=(70, 12, 30, 235))
    for i in range(46):
        y = 640 + i * 6; x = (i * 173) % 900
        d.line([x, y, x + 90 + (i % 5) * 28, y], fill=(255, 150, 80, 120), width=3)
    # skyline silhouette
    rng = random.Random(42); x = 520
    while x < 1080:
        bw = rng.randint(36, 78); bh = rng.randint(120, 360)
        d.rectangle([x, 620 - bh, x + bw, 620], fill=(28, 6, 22, 255))
        for wy in range(620 - bh + 16, 600, 26):
            for wx in range(x + 8, x + bw - 8, 18):
                if rng.random() < 0.4:
                    d.rectangle([wx, wy, wx + 7, wy + 10], fill=(255, 190, 90, 230))
        x += bw + rng.randint(4, 18)
    # palms
    for px0, s in ((210, 1.0), (1010, 0.8)):
        d.line([px0, 640, px0 + 26 * s, 470], fill=(20, 4, 16, 255), width=int(13 * s))
        for ang in range(-160, -10, 24):
            ex = px0 + 26 * s + math.cos(math.radians(ang)) * 120 * s
            ey = 470 + math.sin(math.radians(ang)) * 74 * s + 34 * s
            d.line([px0 + 26 * s, 470, ex, ey], fill=(20, 4, 16, 255), width=int(8 * s))
    # left barcode strip
    d.rounded_rectangle([0, 0, 120, H], radius=0, fill=(255, 170, 150, 255))
    bx = 26
    while bx < 96:
        bw = rng.choice([3, 5, 8, 12])
        d.rectangle([bx, 90, bx + bw, 470], fill=(25, 8, 14, 255)); bx += bw + 6
    strip = Image.new("RGBA", (300, 60), (0, 0, 0, 0))
    ImageDraw.Draw(strip).text((150, 30), "DISCORD", font=font(36),
                               fill=(25, 8, 14, 255), anchor="mm")
    img.alpha_composite(strip.rotate(90, expand=True), (28, 560))
    d = ImageDraw.Draw(img, "RGBA")
    # headings
    d.text((170, 74), "WELCOME TO", font=font(46), fill=(255, 240, 230))
    name = clean_text(server)[:22] or "Our Server"
    size = 104
    while size > 44 and d.textlength(name, font=font(size)) > 820:
        size -= 6
    d.text((166, 132), name, font=font(size), fill=(255, 255, 255),
           stroke_width=3, stroke_fill=(90, 10, 25))
    d.text((170, 800), "YOUR JOURNEY STARTS HERE.", font=font(32),
           fill=(255, 205, 180))
    # avatar circle
    cx, cy, r = 880, 470, 150
    d.ellipse([cx - r - 10, cy - r - 10, cx + r + 10, cy + r + 10],
              fill=(255, 255, 255, 255))
    avatar = None
    if avatar_raw:
        try:
            avatar = load_image(avatar_raw, 512)
        except Exception:
            avatar = None
    if avatar is None:
        avatar = Image.new("RGBA", (512, 512), (88, 101, 242, 255))
        ImageDraw.Draw(avatar).text((256, 256), (clean_text(username)[:1] or "?").upper(),
                                    font=font(240), fill=(255, 255, 255), anchor="mm")
    avatar = ImageOps.fit(avatar.convert("RGBA"), (2 * r, 2 * r))
    mask = Image.new("L", (2 * r, 2 * r), 0)
    ImageDraw.Draw(mask).ellipse([0, 0, 2 * r, 2 * r], fill=255)
    img.paste(avatar, (cx - r, cy - r), mask)
    d = ImageDraw.Draw(img, "RGBA")
    # ticket stub
    d.rounded_rectangle([1100, 0, W, H], radius=0, fill=(255, 176, 158, 255))
    for yy in range(20, H, 44):
        d.ellipse([1088, yy, 1112, yy + 24], fill=(255, 255, 255, 255))
    d.rounded_rectangle([1150, 56, 1546, 126], radius=12, fill=(150, 16, 32, 255))
    d.text((1348, 91), "BOARDING PASS", font=font(38), fill=(255, 255, 255), anchor="mm")
    rows = [("PASSENGER", clean_text(username)[:24] or "New Member"),
            ("FROM", "Anywhere"), ("TO", name),
            ("MEMBER", f"#{member_count}"), ("SEAT", "VIP")]
    y = 176
    for label, value in rows:
        d.text((1156, y), label, font=font(27), fill=(165, 35, 45))
        vsize = 44
        while vsize > 26 and d.textlength(value, font=font(vsize)) > 390:
            vsize -= 3
        d.text((1156, y + 36), value, font=font(vsize), fill=(30, 10, 18))
        y += 128
    bx = 1156
    while bx < 1530:
        bw = rng.choice([3, 5, 8, 12])
        d.rectangle([bx, 828, bx + bw, 878], fill=(25, 8, 14, 255)); bx += bw + 6
    return img.convert("RGB")
