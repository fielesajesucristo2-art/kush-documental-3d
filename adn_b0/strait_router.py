"""
strait_router.py
Reusable cartography, exact water-channel Dijkstra routing (land_hits=0),
strait medial-axis centerline solver, and segmented parallel 1080p Master
encoder for ADN Skill Nueva Mapas (both 16:9 and 9:16).
"""

import heapq
import json
import math
import os
import subprocess
import urllib.request
from multiprocessing import Pool
import numpy as np
import cv2

GOOGLE_AGENT_UA = (
    "Mozilla/5.0 (compatible; Google-Agent; "
    "+https://developers.google.com/crawling/docs/crawlers-fetchers/google-agent)"
)


def fetch_arcgis_mosaic(lat_min, lat_max, lon_min, lon_max, zoom, service="World_Imagery"):
    """
    Downloads and stitches ArcGIS REST tiles for a lat/lon bounding box.
    Use service='World_Imagery' for satellite maps and
    service='Canvas/World_Dark_Gray_Base' for exact coastline land/water masks.
    """
    def ll_to_tile(lat, lon, z):
        n = 2.0 ** z
        x = int((lon + 180.0) / 360.0 * n)
        y = int((1.0 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2.0 * n)
        return x, y

    x0, y0 = ll_to_tile(lat_max, lon_min, zoom)
    x1, y1 = ll_to_tile(lat_min, lon_max, zoom)
    w_tiles = x1 - x0 + 1
    h_tiles = y1 - y0 + 1
    canvas = np.zeros((h_tiles * 256, w_tiles * 256, 3), dtype=np.uint8)

    base_url = (
        f"https://services.arcgisonline.com/ArcGIS/rest/services/"
        f"{service}/MapServer/tile/{zoom}"
    )
    for ty in range(y0, y1 + 1):
        for tx in range(x0, x1 + 1):
            url = f"{base_url}/{ty}/{tx}"
            req = urllib.request.Request(url, headers={"User-Agent": GOOGLE_AGENT_UA})
            with urllib.request.urlopen(req, timeout=20) as resp:
                data = np.frombuffer(resp.read(), dtype=np.uint8)
            tile = cv2.imdecode(data, cv2.IMREAD_COLOR)
            if tile is not None:
                ry, rx = (ty - y0) * 256, (tx - x0) * 256
                canvas[ry:ry + 256, rx:rx + 256] = tile

    meta = {"zoom": zoom, "x0": x0, "y0": y0, "x1": x1, "y1": y1}
    return canvas, meta


def extract_exact_land_mask(dark_gray_bgr):
    """
    Extracts a clean binary land mask (255 = land, 0 = water) from ArcGIS
    Canvas/World_Dark_Gray_Base tiles where water is distinctly darker than land.
    """
    gray = cv2.cvtColor(dark_gray_bgr, cv2.COLOR_BGR2GRAY)
    # In World_Dark_Gray_Base, ocean is ~18-24 and land is ~35-55
    land = (gray > 28).astype(np.uint8) * 255
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3))
    land = cv2.morphologyEx(land, cv2.MORPH_CLOSE, kernel, iterations=1)
    return land


def dijkstra_water_path(sea_bin, start_xy, end_xy, step=2, coast_penalty=16.0,
                        smooth_iters=4, num_samples=28):
    """
    Finds a 100% water-constrained route between start_xy and end_xy on a binary
    sea mask (1 = water, 0 = land) while steering toward the center of channels
    and straits. Returns (list of (x, y) floats, land_hits).
    """
    H_M, W_M = sea_bin.shape
    dist_sea = cv2.distanceTransform(sea_bin.astype(np.uint8), cv2.DIST_L2, 5)
    s_grid = sea_bin[::step, ::step]
    d_grid = dist_sea[::step, ::step]
    gh, gw = s_grid.shape

    def snap_to_sea(x, y, max_r=35):
        x, y = int(round(x)), int(round(y))
        if 0 <= x < W_M and 0 <= y < H_M and sea_bin[y, x]:
            return x, y
        best, bd = (x, y), 1e12
        for r in range(1, max_r + 1):
            for dx in range(-r, r + 1):
                for dy in (-r, r):
                    nx, ny = x + dx, y + dy
                    if 0 <= nx < W_M and 0 <= ny < H_M and sea_bin[ny, nx]:
                        d = dx * dx + dy * dy
                        if d < bd:
                            bd, best = d, (nx, ny)
            if bd < 1e12:
                return best
        return best

    sx, sy = snap_to_sea(*start_xy)
    ex, ey = snap_to_sea(*end_xy)
    sx, sy, ex, ey = sx // step, sy // step, ex // step, ey // step

    pq = [(0.0, sx, sy)]
    dist = {(sx, sy): 0.0}
    prev = {}
    nbrs = [
        (-1, 0, 1.0), (1, 0, 1.0), (0, -1, 1.0), (0, 1, 1.0),
        (-1, -1, 1.414), (1, -1, 1.414), (-1, 1, 1.414), (1, 1, 1.414),
    ]

    while pq:
        c, x, y = heapq.heappop(pq)
        if (x, y) == (ex, ey):
            break
        if c > dist.get((x, y), 1e18):
            continue
        for dx, dy, w_step in nbrs:
            nx, ny = x + dx, y + dy
            if 0 <= nx < gw and 0 <= ny < gh and s_grid[ny, nx]:
                clearance = float(d_grid[ny, nx])
                nc = c + w_step * (1.0 + coast_penalty / (clearance + 1.5))
                if nc < dist.get((nx, ny), 1e18):
                    dist[(nx, ny)] = nc
                    prev[(nx, ny)] = (x, y)
                    heapq.heappush(pq, (nc, nx, ny))

    path = []
    cur = (ex, ey)
    while cur in prev:
        path.append((cur[0] * step, cur[1] * step))
        cur = prev[cur]
    path.append((sx * step, sy * step))
    path.reverse()

    pts = np.array(path, dtype=np.float32)
    if len(pts) > 10:
        for _ in range(smooth_iters):
            sm = pts.copy()
            sm[1:-1] = 0.25 * pts[:-2] + 0.50 * pts[1:-1] + 0.25 * pts[2:]
            for i in range(1, len(sm) - 1):
                ix, iy = int(round(sm[i, 0])), int(round(sm[i, 1]))
                if 0 <= ix < W_M and 0 <= iy < H_M and sea_bin[iy, ix]:
                    pts[i] = sm[i]

    idx = np.linspace(0, len(pts) - 1, min(num_samples, max(8, len(pts)))).astype(int)
    res_xy = [(round(float(pts[i, 0]), 1), round(float(pts[i, 1]), 1)) for i in idx]
    land_hits = sum(
        1 for px, py in res_xy
        if not sea_bin[min(H_M - 1, max(0, int(round(py)))), min(W_M - 1, max(0, int(round(px))))]
    )
    return res_xy, land_hits


def compute_strait_centerline(water_mask_gray, start_xy, end_xy, step=3, num_samples=32):
    """Computes the exact medial-axis centerline through a narrow strait or river."""
    sw_bin = cv2.dilate(
        (water_mask_gray > 127).astype(np.uint8),
        cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (7, 7)),
        iterations=1,
    )
    return dijkstra_water_path(
        sw_bin, start_xy, end_xy, step=step, coast_penalty=35.0,
        smooth_iters=8, num_samples=num_samples,
    )


# ---------------------------------------------------------------------------
# Segmented Parallel 1080p Master Encoder (Avoids 10-Min Shell Timeouts)
# ---------------------------------------------------------------------------
def encode_segment_from_frames(frame_gen, out_mp4, width, height, fps=24,
                               crf=22, maxrate="2500k", bufsize="5000k",
                               h264_level="4.2"):
    cmd = [
        "ffmpeg", "-y", "-f", "rawvideo", "-vcodec", "rawvideo",
        "-pix_fmt", "rgb24", "-s", f"{width}x{height}", "-r", str(fps),
        "-i", "-", "-c:v", "libx264", "-profile:v", "high", "-level", h264_level,
        "-pix_fmt", "yuv420p", "-colorspace", "bt709", "-color_primaries", "bt709",
        "-color_trc", "bt709", "-crf", str(crf), "-maxrate", maxrate,
        "-bufsize", bufsize, "-preset", "medium", "-g", str(fps * 2),
        "-movflags", "+faststart", out_mp4,
    ]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.DEVNULL)
    for rgb_frame in frame_gen:
        proc.stdin.write(rgb_frame.tobytes())
    proc.stdin.close()
    rc = proc.wait()
    if rc != 0:
        raise RuntimeError(f"FFmpeg segment encoding failed with code {rc}: {out_mp4}")
    return out_mp4


def concat_and_mux_master(segment_paths, audio_wav, out_master_mp4, work_dir):
    """
    Losslessly concatenates encoded video segments (-c:v copy), muxes 48 kHz
    stereo AAC 160 kbps audio with +faststart, and returns ffprobe metadata.
    """
    list_path = os.path.join(work_dir, "segments_concat.txt")
    with open(list_path, "w") as f:
        for p in segment_paths:
            f.write(f"file '{os.path.abspath(p)}'\n")

    cmd = [
        "ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", list_path,
        "-i", audio_wav, "-c:v", "copy", "-c:a", "aac", "-b:a", "160k",
        "-ar", "48000", "-ac", "2", "-shortest", "-movflags", "+faststart",
        out_master_mp4,
    ]
    subprocess.run(cmd, check=True, stderr=subprocess.DEVNULL)

    probe = subprocess.check_output([
        "ffprobe", "-v", "error", "-show_entries",
        "format=duration,size:stream=codec_name,width,height,r_frame_rate,sample_rate",
        "-of", "json", out_master_mp4,
    ], text=True)
    return json.loads(probe)
