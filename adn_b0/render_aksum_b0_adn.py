#!/usr/bin/env python3
"""
Bloque 0 de Aksum — Renderizado 1080p@24fps con ADN Historia Mapas Nuevos:
- Mosaico ArcGIS World_Imagery + mascara exacta de costa World_Dark_Gray_Base
- Ruta maritima por Dijkstra (land_hits == 0) dibujada con PyCairo 2x SSAA
- Cintillos y fechas editoriales sin caja (Cinzel Bold)
- Panel Urushi Kintsugi + medallones de Bronce Naval Forjado (36 muescas)
- Render paralelo en 4 segmentos + mux con audio real Orus (b0_mix.mp3)
"""
import math, os, subprocess, sys
from multiprocessing import Pool
import cairo
import cv2
import numpy as np
from PIL import Image, ImageDraw

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import adn_nueva_kit as kit
import strait_router as sr

W, H = 1920, 1080
FPS = 24
DUR = 85.5
N_FRAMES = int(round(DUR * FPS))

LAT_MIN, LAT_MAX = 8.0, 31.0
LON_MIN, LON_MAX = 29.0, 56.0
ZOOM = 6

WORK_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "out_b0")
os.makedirs(WORK_DIR, exist_ok=True)
SAT_PATH = os.path.join(WORK_DIR, "sat_base.jpg")
MASK_PATH = os.path.join(WORK_DIR, "land_mask.png")
ROUTE_PATH = os.path.join(WORK_DIR, "route_pts.npy")
AUDIO_MP3 = os.path.join(os.path.dirname(os.path.abspath(__file__)), "b0_mix.mp3")
AUDIO_WAV = os.path.join(WORK_DIR, "b0_mix.wav")

def lonlat_to_frac(lon, lat):
    # Web Mercator fractional coordinates inside [LON_MIN..LON_MAX, LAT_MIN..LAT_MAX]
    def merc_y(la):
        return math.log(math.tan(math.pi / 4.0 + math.radians(la) / 2.0))
    fx = (lon - LON_MIN) / (LON_MAX - LON_MIN)
    fy = (merc_y(LAT_MAX) - merc_y(lat)) / (merc_y(LAT_MAX) - merc_y(LAT_MIN))
    return kit.clamp(fx, 0.0, 1.0), kit.clamp(fy, 0.0, 1.0)

def prepare_maps_and_routes():
    if not os.path.exists(SAT_PATH) or not os.path.exists(MASK_PATH):
        print("Downloading ArcGIS World_Imagery + Dark Gray land mask...", flush=True)
        sat_bgr, _ = sr.fetch_arcgis_mosaic(LAT_MIN, LAT_MAX, LON_MIN, LON_MAX, ZOOM, service="World_Imagery")
        dg_bgr, _ = sr.fetch_arcgis_mosaic(LAT_MIN, LAT_MAX, LON_MIN, LON_MAX, ZOOM, service="Canvas/World_Dark_Gray_Base")
        # Resize to crisp 4K working canvas (3840x2160) for fast clamped sampling
        sat_bgr = cv2.resize(sat_bgr, (3840, 2160), interpolation=cv2.INTER_AREA)
        dg_bgr = cv2.resize(dg_bgr, (3840, 2160), interpolation=cv2.INTER_NEAREST)
        # Subtle warm cinematic documentary color grade on satellite
        sat_f = sat_bgr.astype(np.float32)
        sat_f[:, :, 2] *= 1.04  # warm gold highlights
        sat_f[:, :, 0] *= 0.94  # deeper sea tone
        sat_bgr = np.clip(sat_f * 0.90, 0, 255).astype(np.uint8)
        land_mask = sr.extract_exact_land_mask(dg_bgr)
        cv2.imwrite(SAT_PATH, sat_bgr, [cv2.IMWRITE_JPEG_QUALITY, 94])
        cv2.imwrite(MASK_PATH, land_mask)

    if not os.path.exists(ROUTE_PATH):
        land_mask = cv2.imread(MASK_PATH, cv2.IMREAD_GRAYSCALE)
        sea_bin = (land_mask < 128).astype(np.uint8)
        mh, mw = sea_bin.shape
        # Suez / Northern Red Sea -> Bab el-Mandeb -> Gulf of Aden (toward India)
        s_fx, s_fy = lonlat_to_frac(33.5, 27.6)
        e_fx, e_fy = lonlat_to_frac(51.5, 13.0)
        start_xy = (int(s_fx * mw), int(s_fy * mh))
        end_xy = (int(e_fx * mw), int(e_fy * mh))
        pts, land_hits = sr.dijkstra_water_path(sea_bin, start_xy, end_xy, step=4, coast_penalty=18.0)
        print(f"Dijkstra Red Sea route: {len(pts)} pts, land_hits={land_hits}", flush=True)
        # Store as fractional [0..1] map coordinates
        frac_pts = np.array([[p[0] / mw, p[1] / mh] for p in pts], dtype=np.float32)
        np.save(ROUTE_PATH, frac_pts)

    if not os.path.exists(AUDIO_WAV):
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", AUDIO_MP3, "-ar", "48000", "-ac", "2", AUDIO_WAV], check=True)

# Global worker cache
_SAT = None
_ROUTE = None
_PANEL = None
_MEDALLIONS = None

def _init_worker():
    global _SAT, _ROUTE, _PANEL, _MEDALLIONS
    _SAT = cv2.imread(SAT_PATH)
    _ROUTE = np.load(ROUTE_PATH)
    _PANEL = kit.build_kintsugi_urushi_panel(w=1260, h=520, seed=77)
    _MEDALLIONS = [
        kit.make_bronze_medallion(None, "I",   "ORO",    "MONEDA PROPIA",    (236, 194, 78), radius=105),
        kit.make_bronze_medallion(None, "II",  "+30m",   "ESTELAS GRANITO",  (224, 172, 72), radius=105),
        kit.make_bronze_medallion(None, "III", "GE'EZ",  "ESCRITURA VIVA",   (212, 160, 68), radius=105),
        kit.make_bronze_medallion(None, "IV",  "S. IV",  "ESTADO CRISTIANO", (236, 194, 78), radius=105),
    ]

def _map_to_screen(fx, fy, cx, cy, span, mh, mw):
    # Matches kit.sample_clamped_map crop math
    crop_w = int(round(mw * span))
    crop_h = int(round(crop_w * (H / W)))
    if crop_h > mh:
        crop_h = mh
        crop_w = int(round(crop_h * (W / H)))
    x0 = max(0, min(mw - crop_w, int(round(cx * mw - crop_w / 2.0))))
    y0 = max(0, min(mh - crop_h, int(round(cy * mh - crop_h / 2.0))))
    sx = (fx * mw - x0) * (W / crop_w)
    sy = (fy * mh - y0) * (H / crop_h)
    return sx, sy

def render_single_frame(f_idx):
    t = f_idx / FPS
    mh, mw = _SAT.shape[:2]

    # Smooth camera choreography across the 85.5s
    if t < 34.0:
        u = kit.ease_in_out_cubic(t / 34.0)
        cx = kit.lerp(0.46, 0.44, u)
        cy = kit.lerp(0.56, 0.62, u)
        span = kit.lerp(0.86, 0.66, u)
    elif t < 54.0:
        u = kit.ease_in_out_cubic((t - 34.0) / 20.0)
        cx = kit.lerp(0.44, 0.50, u)
        cy = kit.lerp(0.62, 0.58, u)
        span = kit.lerp(0.66, 0.78, u)
    else:
        u = kit.ease_in_out_cubic(kit.clamp((t - 54.0) / 31.5))
        cx = kit.lerp(0.50, 0.44, u)
        cy = kit.lerp(0.58, 0.64, u)
        span = kit.lerp(0.78, 0.68, u)

    frame_bgr = kit.sample_clamped_map(_SAT, cx, cy, span, W, H)

    # Dark cinematic vignette
    ys, xs = np.ogrid[:H, :W]
    dist = np.sqrt(((xs - W * 0.5) / (W * 0.62)) ** 2 + ((ys - H * 0.5) / (H * 0.62)) ** 2)
    vig = np.clip(1.0 - 0.52 * (dist ** 2), 0.35, 1.0).astype(np.float32)
    frame_bgr = (frame_bgr.astype(np.float32) * vig[:, :, None]).astype(np.uint8)

    # PyCairo 2x SSAA layer for tactical Dijkstra maritime route (36s - 54s)
    if 36.0 <= t <= 55.0:
        prog = kit.clamp((t - 36.5) / 8.5, 0.0, 1.0)
        alpha_rt = kit.clamp((55.0 - t) / 1.0, 0.0, 1.0) if t > 54.0 else 1.0
        surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, W * 2, H * 2)
        cctx = cairo.Context(surf)
        cctx.scale(2.0, 2.0)
        raw_pts = [_map_to_screen(float(p[0]), float(p[1]), cx, cy, span, mh, mw) for p in _ROUTE[::4]]
        kit.draw_cairo_arrow_pro(cctx, raw_pts, prog, (0.95, 0.76, 0.25, 0.96 * alpha_rt), width=13.5, t=t, dashed=False, chevrons=True)
        buf = np.frombuffer(surf.get_data(), dtype=np.uint8).reshape(H * 2, W * 2, 4)
        arrow_rgba = cv2.resize(buf, (W, H), interpolation=cv2.INTER_AREA)
        a = (arrow_rgba[:, :, 3:4].astype(np.float32) / 255.0)
        frame_bgr = (frame_bgr.astype(np.float32) * (1.0 - a) + arrow_rgba[:, :, :3].astype(np.float32) * a).astype(np.uint8)

    # PIL RGBA overlay for editorial banners, dates, quotes, and Urushi Kintsugi panel
    ui = Image.fromarray(cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2RGBA))
    draw = ImageDraw.Draw(ui)

    # 1. Mani Quote (1.2s - 24.0s)
    if 1.0 <= t <= 24.5:
        fade_out = kit.clamp((24.5 - t) / 1.2, 0.0, 1.0)
        quotes = [
            (1.2,  "«Hay cuatro grandes reinos en la tierra.",         (248, 240, 222)),
            (5.1,  "El primero es el reino de Babilonia y de Persia.", (242, 232, 210)),
            (9.5,  "El segundo, el reino de Roma.",                    (242, 232, 210)),
            (12.2, "El tercero, el reino de los aksumitas.",           (246, 206, 98)),
            (16.1, "Y el cuarto, el reino de los chinos.»",            (242, 232, 210)),
            (18.5, "— Mani, Kephalaia (c. 270 d. C.)",                 (232, 198, 134)),
        ]
        f_q = kit.get_font("serif_bold", 34)
        f_s = kit.get_font("sans_bold", 24)
        for idx, (ts, txt, col) in enumerate(quotes):
            if t >= ts:
                al = kit.clamp((t - ts) / 0.7, 0.0, 1.0) * fade_out
                yy = 240 + idx * 78
                font = f_s if idx == 5 else f_q
                draw.text((132, yy + 3), txt, font=font, fill=(0, 0, 0, int(210 * al)))
                draw.text((130, yy), txt, font=font, fill=(col[0], col[1], col[2], int(255 * al)))

    # 2. Editorial Date & Banner (25.0s - 54.0s)
    if 25.0 <= t <= 54.0:
        al = kit.clamp((t - 25.0) / 0.8, 0.0, 1.0) * kit.clamp((54.0 - t) / 0.8, 0.0, 1.0)
        kit.draw_editorial_banner(ui, W // 2, 92, "EL REINO DE AKSUM · MAR ROJO", font_size=34, alpha=al)
        kit.draw_editorial_date(ui, W // 2, 1018, "350 d. C.", font_size=26, alpha=al)
        # Clean map city markers
        cities = [
            (26.0, "AKSUM",   38.72, 14.13, (246, 206, 98)),
            (32.0, "ADULIS",  39.66, 15.26, (246, 206, 98)),
            (39.0, "YEMEN",   44.20, 15.35, (240, 232, 214)),
            (43.0, "EGIPTO · ROMA", 31.23, 29.8, (240, 232, 214)),
        ]
        f_city = kit.get_font("sans_bold", 22)
        for ts, nm, lo, la, col in cities:
            if t >= ts:
                ca = kit.clamp((t - ts) / 0.6, 0.0, 1.0) * al
                fx, fy = lonlat_to_frac(lo, la)
                sx, sy = _map_to_screen(fx, fy, cx, cy, span, mh, mw)
                draw.ellipse((sx - 7, sy - 7, sx + 7, sy + 7), fill=(col[0], col[1], col[2], int(255 * ca)), outline=(10, 10, 10, int(255 * ca)), width=2)
                draw.text((sx + 14, sy - 12 + 2), nm, font=f_city, fill=(0, 0, 0, int(220 * ca)))
                draw.text((sx + 12, sy - 12), nm, font=f_city, fill=(col[0], col[1], col[2], int(255 * ca)))

    # 3. Urushi Kintsugi Panel + 4 Forged Bronze Medallions (54.0s - 74.5s)
    if 54.0 <= t <= 74.5:
        al = kit.clamp((t - 54.0) / 0.9, 0.0, 1.0) * kit.clamp((74.5 - t) / 0.9, 0.0, 1.0)
        kit.draw_editorial_banner(ui, W // 2, 105, "LOS CUATRO PILARES DE AKSUM", font_size=36, alpha=al)
        px0, py0 = (W - _PANEL.width) // 2, 260
        pan = _PANEL.copy()
        if al < 1.0:
            a_ch = pan.getchannel("A").point(lambda v: int(v * al))
            pan.putalpha(a_ch)
        ui.alpha_composite(pan, (px0, py0))
        for i, med in enumerate(_MEDALLIONS):
            mt = 55.2 + i * 4.2
            if t >= mt:
                ma = kit.clamp((t - mt) / 0.7, 0.0, 1.0) * al
                m_img = med.copy()
                if ma < 1.0:
                    m_img.putalpha(m_img.getchannel("A").point(lambda v: int(v * ma)))
                mx = px0 + 115 + i * 285
                my = py0 + 155
                ui.alpha_composite(m_img, (mx, my))

    # 4. Closing Epic Title (74.5s - 85.5s)
    if t >= 74.5:
        al = kit.clamp((t - 74.5) / 1.0, 0.0, 1.0)
        kit.draw_gradient_number(ui, W // 2, 410, "AKSUM", kit.get_font("serif_bold", 124), palette="gold", alpha=al)
        kit.draw_editorial_banner(ui, W // 2, 590, "LA CUARTA SUPERPOTENCIA DEL MUNDO ANTIGUO", font_size=30, alpha=kit.clamp((t - 76.0) / 1.0, 0.0, 1.0))

    return cv2.cvtColor(np.array(ui), cv2.COLOR_RGBA2BGR)

def _render_segment(args):
    seg_idx, f0, f1 = args
    _init_worker()
    out_seg = os.path.join(WORK_DIR, f"seg_{seg_idx:02d}.mp4")
    def _gen():
        for f in range(f0, f1):
            yield render_single_frame(f)
    sr.encode_segment_from_frames(_gen(), out_seg, W, H, fps=FPS)
    return out_seg

def main():
    prepare_maps_and_routes()
    n_segs = 4
    chunk = (N_FRAMES + n_segs - 1) // n_segs
    tasks = [(i, i * chunk, min(N_FRAMES, (i + 1) * chunk)) for i in range(n_segs)]
    print(f"Rendering {N_FRAMES} frames ({DUR}s @ {FPS}fps) across {n_segs} parallel workers...", flush=True)
    with Pool(processes=n_segs) as pool:
        seg_paths = pool.map(_render_segment, tasks)
    out_mp4 = os.path.join(WORK_DIR, "aksum_b0_adn_1080p.mp4")
    sr.concat_and_mux_master(seg_paths, AUDIO_WAV, out_mp4, WORK_DIR)
    print(f"DONE MASTER 1080p: {out_mp4} ({os.path.getsize(out_mp4)/(1024*1024):.2f} MB)", flush=True)

if __name__ == "__main__":
    main()
