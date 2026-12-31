"""
adn_nueva_kit.py
Reusable dual-format (16:9 horizontal & 9:16 vertical) visual engine for
ADN Skill Nueva Mapas: Forged Naval Bronze borders, Urushi Kintsugi balance
panels, Style 5 boxless editorial banners & dates, kinetic Inter Display Black
metallic-gold subtitles, 2x SSAA PyCairo tactical arrows, bounds-clamped map
sampling, and 18-frame QA contact sheet builder.
"""

import math
import subprocess
import numpy as np
import cv2
import cairo
from PIL import Image, ImageDraw, ImageFont, ImageFilter, ImageEnhance, ImageOps

# ---------------------------------------------------------------------------
# 1. Dual-Format Canvas Presets (Native 16:9 & Native 9:16)
# ---------------------------------------------------------------------------
CANVAS_PRESETS = {
    "16:9": {
        "width": 1920,
        "height": 1080,
        "safe_box": (80, 70, 1840, 1010),
        "visor_box": (70, 70, 520, 460),
        "sub_y_single": 955,
        "sub_y_double": 905,
        "sub_max_w": 1520,
        "sub_font_norm": 54,
        "sub_font_pop": 61,
        "date_pos": (960, 1025),
        "banner_y": 110,
        "panel_size": (1240, 780),
        "preview_size": (640, 360),
        "h264_level": "4.1",
    },
    "9:16": {
        "width": 1080,
        "height": 1920,
        "safe_box": (60, 220, 930, 1560),
        "visor_box": (68, 280, 488, 700),
        "sub_y_single": 1336,
        "sub_y_double": 1296,
        "sub_max_w": 910,
        "sub_font_norm": 58,
        "sub_font_pop": 65,
        "date_pos": (540, 1495),
        "banner_y": 240,
        "panel_size": (890, 900),
        "preview_size": (360, 640),
        "h264_level": "4.2",
    },
}


def get_preset(aspect="9:16"):
    if aspect not in CANVAS_PRESETS:
        raise ValueError(f"Unsupported aspect '{aspect}'. Use '16:9' or '9:16'.")
    return CANVAS_PRESETS[aspect]


# ---------------------------------------------------------------------------
# 2. Math, Easing & Spline Utilities
# ---------------------------------------------------------------------------
def clamp(x, a=0.0, b=1.0):
    return max(a, min(b, x))


def lerp(a, b, t):
    return a + (b - a) * t


def smoothstep(t):
    t = clamp(t)
    return t * t * (3.0 - 2.0 * t)


def ease_out_back(t, s=1.45):
    t = clamp(t)
    t1 = t - 1.0
    return 1.0 + (s + 1.0) * (t1 ** 3) + s * (t1 ** 2)


def ease_out_cubic(t):
    t = clamp(t)
    return 1.0 - (1.0 - t) ** 3


def ease_in_out_cubic(t):
    t = clamp(t)
    return 4 * t * t * t if t < 0.5 else 1 - ((-2 * t + 2) ** 3) / 2


def catmull_rom_spline(pts, samples_per_seg=8):
    if len(pts) < 3:
        return list(pts)
    ext = [pts[0]] + list(pts) + [pts[-1]]
    out = []
    for i in range(1, len(ext) - 2):
        p0, p1, p2, p3 = ext[i - 1], ext[i], ext[i + 1], ext[i + 2]
        for s in range(samples_per_seg):
            u = s / float(samples_per_seg)
            u2, u3 = u * u, u * u * u
            x = 0.5 * ((2 * p1[0]) + (-p0[0] + p2[0]) * u
                       + (2 * p0[0] - 5 * p1[0] + 4 * p2[0] - p3[0]) * u2
                       + (-p0[0] + 3 * p1[0] - 3 * p2[0] + p3[0]) * u3)
            y = 0.5 * ((2 * p1[1]) + (-p0[1] + p2[1]) * u
                       + (2 * p0[1] - 5 * p1[1] + 4 * p2[1] - p3[1]) * u2
                       + (-p0[1] + 3 * p1[1] - 3 * p2[1] + p3[1]) * u3)
            out.append((x, y))
    out.append(pts[-1])
    return out


def sample_curve_with_normal(pts, u, lateral_offset=0.0):
    u = clamp(u, 0.0, 1.0)
    idx_f = u * (len(pts) - 1)
    i0 = min(len(pts) - 2, int(idx_f))
    fr = idx_f - i0
    x = lerp(pts[i0][0], pts[i0 + 1][0], fr)
    y = lerp(pts[i0][1], pts[i0 + 1][1], fr)
    j0 = max(0, i0 - 1)
    j1 = min(len(pts) - 1, i0 + 2)
    dx, dy = pts[j1][0] - pts[j0][0], pts[j1][1] - pts[j0][1]
    L = max(1e-5, math.hypot(dx, dy))
    tx, ty = dx / L, dy / L
    nx, ny = -ty, tx
    return (x + nx * lateral_offset, y + ny * lateral_offset), (tx, ty)


# ---------------------------------------------------------------------------
# 3. Font Loader & Metallic Gradients
# ---------------------------------------------------------------------------
_FONT_PATHS = {}
_FONT_CACHE = {}
_GRAD_CACHE = {}


def _resolve_fonts():
    if _FONT_PATHS:
        return _FONT_PATHS
    queries = {
        "black": ["Inter Display:style=Black", "Inter:style=Black", "DejaVu Sans:style=Bold"],
        "bold": ["Inter Display:style=ExtraBold", "Inter Display:style=Bold", "Montserrat:style=Bold", "DejaVu Sans:style=Bold"],
        "semi": ["Inter Display:style=SemiBold", "Montserrat:style=SemiBold", "DejaVu Sans:style=Bold"],
        "cinzel": ["Cinzel:style=Bold", "DejaVu Serif:style=Bold"],
    }
    for key, cands in queries.items():
        path = None
        for q in cands:
            try:
                res = subprocess.check_output(["fc-match", "-f", "%{file}", q], text=True).strip()
                if res:
                    path = res
                    break
            except Exception:
                pass
        _FONT_PATHS[key] = path or "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
    return _FONT_PATHS


def get_font(style, size):
    size = max(8, int(round(size)))
    key = (style, size)
    if key not in _FONT_CACHE:
        paths = _resolve_fonts()
        _FONT_CACHE[key] = ImageFont.truetype(paths.get(style, paths["bold"]), size)
    return _FONT_CACHE[key]


def get_metallic_gradient(w, h, palette="gold"):
    key = (palette, w, h)
    if key in _GRAD_CACHE:
        return _GRAD_CACHE[key]
    yy = np.linspace(0.0, 1.0, max(2, h), dtype=np.float32)[:, None]
    if palette == "crimson":
        c_top = np.array([255, 198, 178], dtype=np.float32)
        c_mid = np.array([232, 72, 58], dtype=np.float32)
        c_bot = np.array([154, 24, 22], dtype=np.float32)
    else:
        c_top = np.array([255, 244, 186], dtype=np.float32)
        c_mid = np.array([250, 198, 56], dtype=np.float32)
        c_bot = np.array([214, 138, 22], dtype=np.float32)
    arr = np.where(
        yy < 0.45,
        c_top + (c_mid - c_top) * (yy / 0.45),
        c_mid + (c_bot - c_mid) * ((yy - 0.45) / 0.55),
    )
    arr = np.repeat(arr[:, None, :], max(2, w), axis=1)
    img = Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8), "RGB")
    _GRAD_CACHE[key] = img
    return img


# ---------------------------------------------------------------------------
# 4. Strict Bounds-Clamped Map & Submap Sampler (Zero BORDER_REPLICATE Smears)
# ---------------------------------------------------------------------------
def sample_clamped_map(src_bgr, cx_frac, cy_frac, span_frac, out_w, out_h,
                       mask_gray=None, darken=1.0, canvas_w=None, canvas_h=None):
    """
    Samples a camera viewport from a large map/submap image while strictly
    clamping span and (x0, y0) inside the source image bounds so edge streaks
    can never appear in either 16:9 or 9:16.
    """
    sh, sw = src_bgr.shape[:2]
    max_span = (sh - 4.0) / (sw * (out_h / out_w))
    span_clamped = min(span_frac, max_span, 0.995)
    crop_w = sw * span_clamped
    crop_h = crop_w * (out_h / out_w)
    x0 = clamp(sw * cx_frac - crop_w * 0.5, 0.0, max(0.0, sw - crop_w))
    y0 = clamp(sh * cy_frac - crop_h * 0.5, 0.0, max(0.0, sh - crop_h))

    sx, sy = out_w / crop_w, out_h / crop_h
    M = np.array([[sx, 0.0, -x0 * sx], [0.0, sy, -y0 * sy]], dtype=np.float32)
    out = cv2.warpAffine(
        src_bgr, M, (out_w, out_h),
        flags=cv2.INTER_AREA if sx < 1.0 else cv2.INTER_LINEAR,
        borderMode=cv2.BORDER_REPLICATE,
    )
    if darken < 0.999:
        out = np.clip(out.astype(np.float32) * darken, 0, 255).astype(np.uint8)

    wmask_f = None
    if mask_gray is not None:
        wm = cv2.warpAffine(
            mask_gray, M, (out_w, out_h),
            flags=cv2.INTER_LINEAR,
            borderMode=cv2.BORDER_CONSTANT, borderValue=0,
        )
        wmask_f = cv2.GaussianBlur(wm.astype(np.float32) / 255.0, (5, 5), 1.2)

    cw = canvas_w or out_w
    ch = canvas_h or out_h

    def proj(px, py):
        return ((px - x0) / crop_w * cw, (py - y0) / crop_h * ch)

    return out, wmask_f, proj


# ---------------------------------------------------------------------------
# 5. Forged Naval Bronze Identity (Style 2)
# ---------------------------------------------------------------------------
def make_forged_bronze_tex(w, h, seed=19):
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    t = np.clip(xx / max(1, w) * 0.45 + yy / max(1, h) * 0.55, 0.0, 1.0)
    c1 = np.array([228, 186, 110], dtype=np.float32)
    c2 = np.array([156, 108, 52], dtype=np.float32)
    c3 = np.array([76, 48, 24], dtype=np.float32)
    arr = np.where(
        t[:, :, None] < 0.5,
        c1 + (c2 - c1) * (t[:, :, None] * 2.0),
        c2 + (c3 - c2) * ((t[:, :, None] - 0.5) * 2.0),
    )
    rng = np.random.default_rng(seed)
    grain = cv2.GaussianBlur(rng.normal(0, 7.5, (h, w)).astype(np.float32), (11, 1), 0)
    dimp = cv2.resize(
        rng.normal(0, 5.5, (max(4, h // 14), max(4, w // 14))).astype(np.float32),
        (w, h), interpolation=cv2.INTER_CUBIC,
    )
    arr = np.clip(arr + grain[:, :, None] + dimp[:, :, None], 0, 255).astype(np.uint8)
    return Image.fromarray(arr, "RGB")


def draw_bronze_rivet(d, x, y, r=7, col=(226, 184, 96)):
    d.ellipse([x - r - 2, y - r - 2, x + r + 2, y + r + 2], fill=(8, 10, 14, 232))
    d.ellipse([x - r, y - r, x + r, y + r], fill=(*col, 255))
    d.ellipse([x - r + 2, y - r + 2, x - 1, y - 1], fill=(255, 248, 215, 235))


def apply_masked_tex(base, mask_l, tex_rgb, pos=(0, 0)):
    rgba = tex_rgb.resize(mask_l.size, Image.Resampling.LANCZOS).convert("RGBA")
    rgba.putalpha(mask_l)
    base.alpha_composite(rgba, pos)


def _oct_pts(x0, y0, sz, frac=0.25):
    c = int(sz * frac)
    return [
        (x0 + c, y0), (x0 + sz - c, y0), (x0 + sz, y0 + c), (x0 + sz, y0 + sz - c),
        (x0 + sz - c, y0 + sz), (x0 + c, y0 + sz), (x0, y0 + sz - c), (x0, y0 + c),
    ]


def make_bronze_oct_portrait(rgb_img, size=310):
    pad = 22
    out = Image.new("RGBA", (size + pad * 2, size + pad * 2), (0, 0, 0, 0))
    sh = Image.new("RGBA", out.size, (0, 0, 0, 0))
    ImageDraw.Draw(sh).polygon(_oct_pts(pad + 6, pad + 10, size), fill=(0, 0, 0, 205))
    out.alpha_composite(sh.filter(ImageFilter.GaussianBlur(9)))

    m_o = Image.new("L", (size, size), 0)
    ImageDraw.Draw(m_o).polygon(_oct_pts(0, 0, size), fill=255)
    apply_masked_tex(out, m_o, make_forged_bronze_tex(size, size), (pad, pad))

    sz2 = size - 26
    s = min(rgb_img.size)
    im = rgb_img.crop(((rgb_img.width - s) // 2, 0, (rgb_img.width + s) // 2, s)).resize(
        (sz2, sz2), Image.Resampling.LANCZOS
    ).convert("RGBA")
    m_i = Image.new("L", (sz2, sz2), 0)
    ImageDraw.Draw(m_i).polygon(_oct_pts(0, 0, sz2), fill=255)
    im.putalpha(m_i)
    out.alpha_composite(im, (pad + 13, pad + 13))

    d = ImageDraw.Draw(out)
    d.polygon(_oct_pts(pad, pad, size), outline=(36, 24, 12, 245), width=3)
    d.polygon(_oct_pts(pad + 13, pad + 13, sz2), outline=(238, 198, 106, 220), width=2)
    for px, py in _oct_pts(pad + 6, pad + 6, size - 12)[::2]:
        draw_bronze_rivet(d, px, py, r=5)
    return out


def make_bronze_emblem(fill_rgb, size=104):
    pad = 12
    out = Image.new("RGBA", (size + pad * 2, size + pad * 2), (0, 0, 0, 0))
    sh = Image.new("RGBA", out.size, (0, 0, 0, 0))
    ImageDraw.Draw(sh).polygon(_oct_pts(pad + 3, pad + 6, size), fill=(0, 0, 0, 190))
    out.alpha_composite(sh.filter(ImageFilter.GaussianBlur(5)))

    m_o = Image.new("L", (size, size), 0)
    ImageDraw.Draw(m_o).polygon(_oct_pts(0, 0, size), fill=255)
    apply_masked_tex(out, m_o, make_forged_bronze_tex(size, size), (pad, pad))

    d = ImageDraw.Draw(out)
    sz2 = size - 16
    d.polygon(_oct_pts(pad + 8, pad + 8, sz2), fill=(*fill_rgb, 248), outline=(236, 194, 98, 230), width=2)
    cx, cy = pad + size * 0.5, pad + size * 0.5
    r_out, r_in = sz2 * 0.30, sz2 * 0.11
    star = []
    for i in range(8):
        ang = i * math.pi / 4.0 - math.pi / 2.0
        rr = r_out if i % 2 == 0 else r_in
        star.append((cx + rr * math.cos(ang), cy + rr * math.sin(ang)))
    d.polygon(star, fill=(246, 212, 114, 245))
    for px, py in _oct_pts(pad + 4, pad + 4, size - 8)[::2]:
        draw_bronze_rivet(d, px, py, r=3)
    return out


def make_bronze_medallion(icon_img, num_str, big_val, sub_lbl, accent_rgb,
                          val_rgb=(248, 214, 96), is_photo=False, radius=128):
    R = radius
    pad = 18
    W_m = (R + pad) * 2
    cx, cy = R + pad, R + pad
    out = Image.new("RGBA", (W_m, W_m), (0, 0, 0, 0))
    sh = Image.new("RGBA", (W_m, W_m), (0, 0, 0, 0))
    ImageDraw.Draw(sh).ellipse([cx - R + 5, cy - R + 10, cx + R + 5, cy + R + 10], fill=(0, 0, 0, 205))
    out.alpha_composite(sh.filter(ImageFilter.GaussianBlur(10)))

    m_c = Image.new("L", (R * 2, R * 2), 0)
    ImageDraw.Draw(m_c).ellipse([0, 0, R * 2 - 1, R * 2 - 1], fill=255)
    apply_masked_tex(out, m_c, make_forged_bronze_tex(R * 2, R * 2), (cx - R, cy - R))

    d = ImageDraw.Draw(out)
    for a_i in range(36):
        ang = a_i * math.pi / 18.0
        d.line(
            [(cx + (R - 11) * math.cos(ang), cy + (R - 11) * math.sin(ang)),
             (cx + (R - 2) * math.cos(ang), cy + (R - 2) * math.sin(ang))],
            fill=(58, 36, 14, 225), width=3,
        )
    d.ellipse([cx - R + 13, cy - R + 13, cx + R - 13, cy + R - 13],
              fill=(18, 16, 15, 252), outline=(232, 188, 96, 255), width=3)
    d.ellipse([cx - R + 18, cy - R + 18, cx + R - 18, cy + R - 18], outline=(*accent_rgb, 140), width=2)

    if icon_img is not None:
        if is_photo:
            s = min(icon_img.size)
            ic_sz = int(R * 0.72)
            ic = icon_img.crop(((icon_img.width - s) // 2, 0, (icon_img.width + s) // 2, s)).resize(
                (ic_sz, ic_sz), Image.Resampling.LANCZOS
            ).convert("RGBA")
            mc = Image.new("L", (ic_sz, ic_sz), 0)
            ImageDraw.Draw(mc).ellipse([0, 0, ic_sz - 1, ic_sz - 1], fill=255)
            ic.putalpha(mc)
            out.alpha_composite(ic, (cx - ic_sz // 2, cy - int(R * 0.69)))
            d = ImageDraw.Draw(out)
            d.ellipse([cx - ic_sz // 2, cy - int(R * 0.69), cx + ic_sz // 2, cy - int(R * 0.69) + ic_sz],
                      outline=(232, 188, 96, 240), width=3)
        else:
            ic_w = int(R * 1.03)
            ic_h = max(12, int(icon_img.height * ic_w / max(1, icon_img.width)))
            ic = icon_img.resize((ic_w, ic_h), Image.Resampling.LANCZOS).convert("RGBA")
            out.alpha_composite(ic, (cx - ic_w // 2, cy - ic_h // 2 - int(R * 0.31)))

    d = ImageDraw.Draw(out)
    f_val = get_font("black", 42 if len(big_val) > 3 else 50)
    f_sub = get_font("bold", 19)
    d.text((cx - d.textlength(big_val, font=f_val) * 0.5, cy + 12), big_val, font=f_val,
           fill=(*val_rgb, 255), stroke_width=3, stroke_fill=(6, 8, 12, 255))
    d.text((cx - d.textlength(sub_lbl, font=f_sub) * 0.5, cy + 68), sub_lbl, font=f_sub,
           fill=(242, 234, 216, 245))

    bx, by, br = cx - R + 28, cy - R + 28, 24
    d.ellipse([bx - br - 2, by - br - 2, bx + br + 2, by + br + 2], fill=(10, 10, 12, 245))
    d.ellipse([bx - br, by - br, bx + br, by + br], fill=(224, 178, 72, 255), outline=(66, 42, 16, 255), width=3)
    f_n = get_font("black", 26)
    d.text((bx - d.textlength(num_str, font=f_n) * 0.5, by - 16), num_str, font=f_n, fill=(18, 14, 10, 255))
    return out


# ---------------------------------------------------------------------------
# 6. Urushi Black Lacquer + Organic Fractal Kintsugi Balance Panel
# ---------------------------------------------------------------------------
def _organic_crack(p0, p1, depth=5, roughness=0.22, rng=None):
    if rng is None:
        rng = np.random.default_rng(101)
    pts = [p0, p1]
    for _ in range(depth):
        nxt = [pts[0]]
        for i in range(len(pts) - 1):
            ax, ay = pts[i]
            bx, by = pts[i + 1]
            mx, my = (ax + bx) * 0.5, (ay + by) * 0.5
            dx, dy = bx - ax, by - ay
            L = math.hypot(dx, dy)
            if L > 2.0:
                nx, ny = -dy / L, dx / L
                off = rng.normal(0.0, L * roughness)
                mx += nx * off
                my += ny * off
            nxt.append((mx, my))
            nxt.append((bx, by))
        pts = nxt
    return pts


def build_kintsugi_urushi_panel(w=890, h=900, seed=77):
    rng = np.random.default_rng(seed)

    def noise_f(sc, sd):
        r = np.random.default_rng(sd)
        n = r.normal(0.5, 0.18, (max(4, h // sc), max(4, w // sc))).astype(np.float32)
        return np.clip(cv2.resize(n, (w, h), interpolation=cv2.INTER_CUBIC), 0.0, 1.0)

    fbm = noise_f(32, 71) * 0.45 + noise_f(10, 72) * 0.30 + noise_f(3, 73) * 0.17 + noise_f(1, 74) * 0.08
    fbm = (fbm - fbm.min()) / max(1e-5, fbm.max() - fbm.min())

    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    silk = np.sin(xx * 0.72) * np.sin(yy * 0.72) * 2.2
    sheen = np.exp(-(((xx / w - 0.25) ** 2) / 0.35 + ((yy / h - 0.18) ** 2) / 0.35)) * 18.0
    r = 13 + fbm * 15 + silk + sheen * 0.85
    g = 12 + fbm * 14 + silk + sheen * 0.80
    b = 16 + fbm * 18 + silk + sheen * 0.72
    base = Image.fromarray(np.clip(np.stack([r, g, b], axis=-1), 0, 255).astype(np.uint8), "RGB").convert("RGBA")

    glow_ov = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    vein_ov = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow_ov)
    vd = ImageDraw.Draw(vein_ov)

    primary = [
        _organic_crack((0, h * 0.22), (w * 0.48, h * 0.46), depth=5, roughness=0.16, rng=rng),
        _organic_crack((w * 0.48, h * 0.46), (w, h * 0.34), depth=5, roughness=0.15, rng=rng),
        _organic_crack((w * 0.48, h * 0.46), (w * 0.34, h), depth=5, roughness=0.16, rng=rng),
        _organic_crack((w * 0.62, 0), (w * 0.48, h * 0.46), depth=5, roughness=0.14, rng=rng),
    ]
    branches = [
        _organic_crack((w * 0.24, h * 0.34), (w * 0.12, 0), depth=4, roughness=0.18, rng=rng),
        _organic_crack((w * 0.76, h * 0.39), (w * 0.92, h * 0.78), depth=4, roughness=0.18, rng=rng),
        _organic_crack((w * 0.41, h * 0.73), (w * 0.14, h * 0.86), depth=4, roughness=0.18, rng=rng),
        _organic_crack((w * 0.76, h * 0.39), (w * 0.86, h * 0.12), depth=4, roughness=0.17, rng=rng),
    ]

    for pts in primary:
        gd.line(pts, fill=(218, 162, 38, 115), width=13, joint="curve")
        vd.line([(x + 1.5, y + 2.0) for x, y in pts], fill=(4, 4, 6, 220), width=6, joint="curve")
        vd.line(pts, fill=(226, 178, 54, 240), width=4, joint="curve")
        vd.line([(x - 0.6, y - 0.6) for x, y in pts], fill=(255, 246, 198, 245), width=2, joint="curve")
    for pts in branches:
        gd.line(pts, fill=(212, 158, 38, 72), width=8, joint="curve")
        vd.line([(x + 1.0, y + 1.5) for x, y in pts], fill=(4, 4, 6, 185), width=4, joint="curve")
        vd.line(pts, fill=(218, 174, 58, 205), width=2, joint="curve")
        vd.line([(x - 0.4, y - 0.4) for x, y in pts], fill=(255, 242, 188, 210), width=1, joint="curve")

    for _ in range(260):
        gx = int(rng.uniform(18, w - 18))
        gy = int(rng.uniform(18, h - 18))
        gr = int(rng.choice([1, 1, 1, 2]))
        ga = int(rng.uniform(45, 145))
        vd.ellipse([gx - gr, gy - gr, gx + gr, gy + gr], fill=(248, 214, 108, ga))

    base.alpha_composite(glow_ov.filter(ImageFilter.GaussianBlur(3.2)))
    base.alpha_composite(vein_ov.filter(ImageFilter.GaussianBlur(0.45)))

    framed = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    m_out = Image.new("L", (w, h), 0)
    ImageDraw.Draw(m_out).rounded_rectangle([0, 0, w - 1, h - 1], radius=16, fill=255)
    apply_masked_tex(framed, m_out, make_forged_bronze_tex(w, h), (0, 0))

    inset = 16
    inner = base.crop((inset, inset, w - inset, h - inset))
    m_in = Image.new("L", inner.size, 0)
    ImageDraw.Draw(m_in).rounded_rectangle([0, 0, inner.width - 1, inner.height - 1], radius=8, fill=255)
    inner.putalpha(m_in)
    framed.alpha_composite(inner, (inset, inset))

    d = ImageDraw.Draw(framed)
    d.rounded_rectangle([1, 1, w - 2, h - 2], radius=15, outline=(42, 26, 14, 245), width=3)
    d.rounded_rectangle([inset, inset, w - inset, h - inset], radius=8, outline=(232, 192, 102, 220), width=2)
    d.rounded_rectangle([inset + 3, inset + 3, w - inset - 3, h - inset - 3], radius=6, outline=(104, 152, 142, 155), width=2)
    for rx, ry in [(22, 22), (w - 22, 22), (22, h - 22), (w - 22, h - 22), (w // 2, 14), (w // 2, h - 14)]:
        draw_bronze_rivet(d, rx, ry, r=7)
    return framed


def build_banner_portrait(rgb_img, cw, ch, name, role, accent_rgb, defeated=False):
    pim = rgb_img.copy()
    if defeated:
        pim = ImageOps.grayscale(pim).convert("RGB")
        pim = ImageEnhance.Brightness(ImageEnhance.Contrast(pim).enhance(1.24)).enhance(0.82)
    else:
        pim = ImageEnhance.Contrast(ImageEnhance.Color(pim).enhance(1.08)).enhance(1.06)
    tw_r = cw / ch
    iw, ih = pim.size
    if iw / ih > tw_r:
        nw = int(ih * tw_r)
        pim = pim.crop(((iw - nw) // 2, 0, (iw + nw) // 2, ih))
    else:
        nh = int(iw / tw_r)
        pim = pim.crop((0, 0, iw, nh))
    pim = pim.resize((cw, ch), Image.Resampling.LANCZOS).convert("RGBA")

    grad = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
    gd = ImageDraw.Draw(grad)
    for gy in range(int(ch * 0.52), ch):
        fr = max(0.0, (gy - ch * 0.52) / (ch * 0.48))
        gd.line([(0, gy), (cw, gy)], fill=(7, 9, 13, int(242 * (fr ** 1.35))))
    pim.alpha_composite(grad)

    mask = Image.new("L", (cw, ch), 0)
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, cw, ch], radius=14, fill=255)
    pim.putalpha(mask)

    d = ImageDraw.Draw(pim)
    d.rounded_rectangle([1, 1, cw - 2, ch - 2], radius=14, outline=(*accent_rgb, 245), width=4)
    d.rounded_rectangle([6, 6, cw - 7, ch - 7], radius=10, outline=(248, 218, 122, 165), width=2)

    f_nm = get_font("cinzel", 28)
    f_rl = get_font("bold", 19)
    nw_t = d.textlength(name, font=f_nm)
    rw_t = d.textlength(role, font=f_rl)
    d.text((cw * 0.5 - nw_t * 0.5, ch - 68), name, font=f_nm, fill=(254, 246, 226, 255),
           stroke_width=2, stroke_fill=(6, 8, 12, 240))
    d.text((cw * 0.5 - rw_t * 0.5, ch - 34), role, font=f_rl,
           fill=(238, 206, 114, 235) if not defeated else (238, 122, 108, 235))
    return pim


def draw_gradient_number(ui_rgba, cx, y, text, font, palette="gold", alpha=1.0):
    W, H = ui_rgba.size
    d = ImageDraw.Draw(ui_rgba)
    tw = d.textlength(text, font=font)
    x = cx - tw * 0.5
    a_int = int(255 * alpha)
    d.text((x + 5, y + 8), text, font=font, fill=(4, 6, 10, int(225 * alpha)))
    d.text((x, y), text, font=font, fill=(10, 12, 16, a_int), stroke_width=6, stroke_fill=(6, 8, 12, a_int))
    bbox = d.textbbox((x, y), text, font=font)
    bx0, by0 = max(0, int(bbox[0]) - 2), max(0, int(bbox[1]) - 2)
    bx1, by1 = min(W, int(bbox[2]) + 2), min(H, int(bbox[3]) + 2)
    bw, bh = max(2, bx1 - bx0), max(2, by1 - by0)
    mask_l = Image.new("L", (bw, bh), 0)
    ImageDraw.Draw(mask_l).text((x - bx0, y - by0), text, font=font, fill=a_int)
    grad_rgba = get_metallic_gradient(bw, bh, palette=palette).convert("RGBA")
    grad_rgba.putalpha(mask_l)
    ui_rgba.alpha_composite(grad_rgba, (bx0, by0))


# ---------------------------------------------------------------------------
# 7. Style 5 Boxless Editorial Banners, Dates & Kinetic Metallic Subtitles
# ---------------------------------------------------------------------------
def draw_editorial_banner(ui_rgba, cx, cy, text, font_size=28, accent_rgb=(236, 194, 78), alpha=1.0):
    if alpha <= 0.01:
        return
    f = get_font("cinzel", font_size)
    d_tmp = ImageDraw.Draw(ui_rgba)
    tw = d_tmp.textlength(text, font=f)
    pad_x = max(56, int(tw * 0.14))
    gw, gh = int(tw + pad_x * 2), int(font_size * 2.6)
    gx0, gy0 = max(0, int(cx - gw * 0.5)), max(0, int(cy - gh * 0.5))
    glow = Image.new("RGBA", (gw, gh), (0, 0, 0, 0))
    ImageDraw.Draw(glow).ellipse([8, 8, gw - 8, gh - 8], fill=(6, 9, 14, int(190 * alpha)))
    glow = glow.filter(ImageFilter.GaussianBlur(14))
    ui_rgba.alpha_composite(glow, (gx0, gy0))

    d = ImageDraw.Draw(ui_rgba)
    a_int = int(255 * alpha)
    ty = cy - font_size * 0.62
    d.text((cx - tw * 0.5 + 2, ty + 4), text, font=f, fill=(4, 6, 10, int(225 * alpha)))
    d.text((cx - tw * 0.5, ty), text, font=f, fill=(252, 232, 162, a_int),
           stroke_width=4, stroke_fill=(6, 8, 12, int(245 * alpha)))

    ly = cy + font_size * 0.72
    half_w = tw * 0.52
    r, g, b = accent_rgb
    d.line([(cx - half_w, ly), (cx - 12, ly)], fill=(r, g, b, int(225 * alpha)), width=2)
    d.line([(cx + 12, ly), (cx + half_w, ly)], fill=(r, g, b, int(225 * alpha)), width=2)
    d.polygon([(cx, ly - 5), (cx + 6, ly), (cx, ly + 5), (cx - 6, ly)], fill=(254, 230, 134, int(245 * alpha)))


def draw_editorial_date(ui_rgba, cx, cy, text, font_size=24, alpha=0.95):
    if alpha <= 0.01:
        return
    f = get_font("cinzel", font_size)
    d_tmp = ImageDraw.Draw(ui_rgba)
    tw = d_tmp.textlength(text, font=f)
    gw, gh = int(tw + 140), 64
    glow = Image.new("RGBA", (gw, gh), (0, 0, 0, 0))
    ImageDraw.Draw(glow).ellipse([10, 10, gw - 10, gh - 10], fill=(6, 9, 14, int(175 * alpha)))
    glow = glow.filter(ImageFilter.GaussianBlur(12))
    ui_rgba.alpha_composite(glow, (int(cx - gw * 0.5), int(cy - gh * 0.5)))

    d = ImageDraw.Draw(ui_rgba)
    ty = cy - font_size * 0.54
    d.text((cx - tw * 0.5, ty), text, font=f, fill=(248, 222, 132, int(252 * alpha)),
           stroke_width=3, stroke_fill=(6, 8, 12, int(245 * alpha)))
    d.line([(cx - tw * 0.5 - 38, cy + 1), (cx - tw * 0.5 - 12, cy + 1)], fill=(232, 188, 76, int(215 * alpha)), width=2)
    d.line([(cx + tw * 0.5 + 12, cy + 1), (cx + tw * 0.5 + 38, cy + 1)], fill=(232, 188, 76, int(215 * alpha)), width=2)


def draw_subtitles_pro(ui_rgba, subs_dict, t, aspect="9:16"):
    preset = get_preset(aspect)
    W, H = ui_rgba.size
    for line in subs_dict.get("lines", []):
        if line["start"] - 0.06 <= t <= line["end"] + 0.14:
            words = line["words"]
            line_a = smoothstep(clamp((t - (line["start"] - 0.06)) / 0.08))
            rise_y = (1.0 - line_a) * 10.0

            f_norm = get_font("black", preset["sub_font_norm"])
            f_pop = get_font("black", preset["sub_font_pop"])
            tmp_d = ImageDraw.Draw(ui_rgba)
            space_w = tmp_d.textlength(" ", font=f_norm)

            def measure_row(r_words):
                ws = []
                for w in r_words:
                    act = (w["start"] - 0.04 <= t <= w["end"] + 0.08)
                    f = f_pop if act else f_norm
                    ws.append((w, act, f, tmp_d.textlength(w["word"], font=f)))
                tw = sum(x[3] for x in ws) + space_w * max(0, len(ws) - 1)
                return ws, tw

            _, tot_w = measure_row(words)
            rows = [words] if (tot_w <= preset["sub_max_w"] or len(words) <= 2) else [words[:len(words) // 2], words[len(words) // 2:]]
            y_base = (preset["sub_y_single"] if len(rows) == 1 else preset["sub_y_double"]) + rise_y

            glow_ov = Image.new("RGBA", ui_rgba.size, (0, 0, 0, 0))
            gd = ImageDraw.Draw(glow_ov)
            for ri, r_words in enumerate(rows):
                ws, tw = measure_row(r_words)
                x = (W - tw) * 0.5
                y = y_base + ri * 70
                for w, act, f, ww in ws:
                    if act:
                        pop_u = ease_out_back(clamp((t - (w["start"] - 0.04)) / 0.14))
                        wy = y - 5.0 * pop_u
                        gd.text((x, wy), w["word"], font=f, fill=(252, 198, 48, int(165 * line_a)),
                                stroke_width=11, stroke_fill=(235, 158, 22, int(125 * line_a)))
                    x += ww + space_w
            glow_ov = glow_ov.filter(ImageFilter.GaussianBlur(radius=6.5))
            ui_rgba.alpha_composite(glow_ov)

            d = ImageDraw.Draw(ui_rgba)
            a_int = int(255 * line_a)
            for ri, r_words in enumerate(rows):
                ws, tw = measure_row(r_words)
                x = (W - tw) * 0.5
                y = y_base + ri * 70
                for w, act, f, ww in ws:
                    if act:
                        pop_u = ease_out_back(clamp((t - (w["start"] - 0.04)) / 0.14))
                        wy = y - 5.0 * pop_u
                        d.text((x + 4, wy + 8), w["word"], font=f, fill=(5, 7, 11, int(230 * line_a)))
                        d.text((x, wy), w["word"], font=f, fill=(10, 12, 16, a_int),
                               stroke_width=8, stroke_fill=(8, 10, 14, a_int))
                        bbox = d.textbbox((x, wy), w["word"], font=f)
                        bx0, by0 = max(0, int(bbox[0]) - 2), max(0, int(bbox[1]) - 2)
                        bx1, by1 = min(W, int(bbox[2]) + 2), min(H, int(bbox[3]) + 2)
                        bw, bh = max(2, bx1 - bx0), max(2, by1 - by0)
                        mask_l = Image.new("L", (bw, bh), 0)
                        ImageDraw.Draw(mask_l).text((x - bx0, wy - by0), w["word"], font=f, fill=a_int)
                        grad_rgba = get_metallic_gradient(bw, bh, palette="gold").convert("RGBA")
                        grad_rgba.putalpha(mask_l)
                        ui_rgba.alpha_composite(grad_rgba, (bx0, by0))
                        d = ImageDraw.Draw(ui_rgba)
                    else:
                        d.text((x + 4, y + 8), w["word"], font=f, fill=(5, 7, 11, int(220 * line_a)))
                        d.text((x, y), w["word"], font=f, fill=(252, 250, 246, a_int),
                               stroke_width=7, stroke_fill=(8, 10, 14, a_int))
                    x += ww + space_w
            break


# ---------------------------------------------------------------------------
# 8. 2x SSAA PyCairo Tactical Arrows & QA Contact Sheet
# ---------------------------------------------------------------------------
def draw_cairo_arrow_pro(ctx, raw_pts, progress, color_rgba, width=14.5, t=0.0, dashed=False, chevrons=True):
    if progress <= 0.01 or len(raw_pts) < 2:
        return
    dense = catmull_rom_spline(raw_pts, samples_per_seg=6)
    dists = [0.0]
    for i in range(1, len(dense)):
        dists.append(dists[-1] + math.hypot(dense[i][0] - dense[i - 1][0], dense[i][1] - dense[i - 1][1]))
    total_len = dists[-1]
    if total_len < 2.0:
        return
    target_len = total_len * clamp(progress, 0.0, 1.0)

    pts = [dense[0]]
    for i in range(1, len(dense)):
        if dists[i] <= target_len:
            pts.append(dense[i])
        else:
            seg = dists[i] - dists[i - 1]
            fr = (target_len - dists[i - 1]) / max(1e-5, seg)
            pts.append((lerp(dense[i - 1][0], dense[i][0], fr), lerp(dense[i - 1][1], dense[i][1], fr)))
            break
    if len(pts) < 2:
        return

    r, g, b, a = color_rgba
    ctx.save()
    ctx.set_line_cap(cairo.LINE_CAP_ROUND)
    ctx.set_line_join(cairo.LINE_JOIN_ROUND)
    if dashed:
        ctx.set_dash([18.0, 13.0], -(t * 42.0))

    if not dashed:
        ctx.set_source_rgba(min(1.0, r + 0.15), min(1.0, g + 0.12), min(1.0, b + 0.12), 0.20 * a)
        ctx.set_line_width(width + 13.5)
        ctx.move_to(*pts[0])
        for p in pts[1:]:
            ctx.line_to(*p)
        ctx.stroke()

    ctx.save()
    ctx.translate(3.5, 6.5)
    ctx.set_source_rgba(0.02, 0.04, 0.08, 0.56 * a)
    ctx.set_line_width(width + 7.0)
    ctx.move_to(*pts[0])
    for p in pts[1:]:
        ctx.line_to(*p)
    ctx.stroke()
    ctx.restore()

    ctx.set_source_rgba(0.05, 0.06, 0.09, 0.95 * a)
    ctx.set_line_width(width + 5.2)
    ctx.move_to(*pts[0])
    for p in pts[1:]:
        ctx.line_to(*p)
    ctx.stroke()

    ctx.set_source_rgba(r, g, b, a)
    ctx.set_line_width(width)
    ctx.move_to(*pts[0])
    for p in pts[1:]:
        ctx.line_to(*p)
    ctx.stroke()

    ctx.set_source_rgba(min(1.0, r + 0.36), min(1.0, g + 0.36), min(1.0, b + 0.32), 0.58 * a)
    ctx.set_line_width(max(2.4, width * 0.25))
    ctx.move_to(*pts[0])
    for p in pts[1:]:
        ctx.line_to(*p)
    ctx.stroke()

    if chevrons and not dashed and len(pts) >= 6:
        ctx.set_dash([])
        step_d = 48.0
        offset = (t * 72.0) % step_d
        acc = 0.0
        next_d = offset + 24.0
        for i in range(1, len(pts) - 2):
            seg = math.hypot(pts[i][0] - pts[i - 1][0], pts[i][1] - pts[i - 1][1])
            acc += seg
            if acc >= next_d and acc < target_len - 30.0:
                ang = math.atan2(pts[i][1] - pts[i - 1][1], pts[i][0] - pts[i - 1][0])
                cx, cy = pts[i]
                ch = width * 0.44
                ctx.set_source_rgba(1.0, 0.97, 0.86, 0.72 * a)
                ctx.set_line_width(2.6)
                ctx.move_to(cx - ch * math.cos(ang - 0.68), cy - ch * math.sin(ang - 0.68))
                ctx.line_to(cx + ch * 0.36 * math.cos(ang), cy + ch * 0.36 * math.sin(ang))
                ctx.line_to(cx - ch * math.cos(ang + 0.68), cy - ch * math.sin(ang + 0.68))
                ctx.stroke()
                next_d += step_d

    ctx.set_dash([])
    tx, ty = pts[-1]
    bx, by = pts[max(0, len(pts) - 4)]
    ang = math.atan2(ty - by, tx - bx)
    hl, hw = width * 2.25, width * 1.22
    tip = (tx + hl * 0.38 * math.cos(ang), ty + hl * 0.38 * math.sin(ang))
    left = (tx - hl * 0.70 * math.cos(ang) - hw * math.sin(ang), ty - hl * 0.70 * math.sin(ang) + hw * math.cos(ang))
    right = (tx - hl * 0.70 * math.cos(ang) + hw * math.sin(ang), ty - hl * 0.70 * math.sin(ang) - hw * math.cos(ang))
    notch = (tx - hl * 0.40 * math.cos(ang), ty - hl * 0.40 * math.sin(ang))

    ctx.save()
    ctx.translate(3.5, 5.5)
    ctx.set_source_rgba(0.02, 0.04, 0.08, 0.56 * a)
    ctx.move_to(*tip)
    ctx.line_to(*left)
    ctx.line_to(*notch)
    ctx.line_to(*right)
    ctx.close_path()
    ctx.fill()
    ctx.restore()

    ctx.move_to(*tip)
    ctx.line_to(*left)
    ctx.line_to(*notch)
    ctx.line_to(*right)
    ctx.close_path()
    ctx.set_source_rgba(r, g, b, a)
    ctx.fill_preserve()
    ctx.set_source_rgba(0.05, 0.06, 0.09, 0.95 * a)
    ctx.set_line_width(3.0)
    ctx.stroke()

    ctx.set_source_rgba(1.0, 0.96, 0.85, 0.74 * a)
    ctx.set_line_width(2.2)
    ctx.move_to(*left)
    ctx.line_to(*tip)
    ctx.line_to(*right)
    ctx.stroke()
    ctx.restore()


def build_contact_sheet(render_frame_fn, timestamps, out_path, cols=6, thumb_w=360):
    """Renders an N-frame contact sheet grid (default 6x3 = 18 frames) for visual QA."""
    rows = math.ceil(len(timestamps) / cols)
    frames = []
    for t in timestamps:
        rgb = render_frame_fn(t)
        im = Image.fromarray(rgb) if isinstance(rgb, np.ndarray) else rgb
        th = int(im.height * thumb_w / im.width)
        im = im.resize((thumb_w, th), Image.Resampling.LANCZOS)
        d = ImageDraw.Draw(im)
        d.rectangle([6, 6, 98, 34], fill=(0, 0, 0, 210))
        d.text((12, 9), f"t={t:.1f}s", font=get_font("bold", 18), fill=(255, 224, 110))
        frames.append(im)
    tw, th = frames[0].size
    sheet = Image.new("RGB", (tw * cols, th * rows), (10, 12, 16))
    for i, im in enumerate(frames):
        sheet.paste(im, ((i % cols) * tw, (i // cols) * th))
    sheet.save(out_path, quality=92)
    return out_path
