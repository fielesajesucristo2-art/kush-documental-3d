#!/usr/bin/env python3
"""
Renderizador 100% por código para la prueba de 10s Estilo Kingsmap en Mapa Antiguo
(Alejandro Magno cruzando el Helesponto, 334 a. C.) — listo para GitHub Actions.
"""
import argparse
import asyncio
import base64
import os
import subprocess
import time
from selenium import webdriver
from selenium.webdriver.chrome.options import Options

NARRATION_TEXT = (
    "En trescientos treinta y cuatro antes de Cristo, "
    "Alejandro Magno cruza el Helesponto con treinta y cinco mil soldados, "
    "atacando Troya y el Imperio Persa."
)


async def generate_tts(voice: str, out_mp3: str) -> bool:
    try:
        import edge_tts
        communicate = edge_tts.Communicate(NARRATION_TEXT, voice=voice, rate="-6%")
        await communicate.save(out_mp3)
        return os.path.exists(out_mp3) and os.path.getsize(out_mp3) > 1000
    except Exception as exc:
        print(f"TTS warning (continuing without audio): {exc}", flush=True)
        return False


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", choices=["preview", "master"], default="master")
    ap.add_argument("--voice", default="es-ES-AlvaroNeural")
    ap.add_argument("--html", default="kingsmap_antiguo_demo.html")
    ap.add_argument("--out", default="kingsmap_antiguo_out")
    args = ap.parse_args()

    os.makedirs(args.out, exist_ok=True)
    frames_dir = os.path.join(args.out, "frames")
    os.makedirs(frames_dir, exist_ok=True)

    fps = 24 if args.mode == "preview" else 30
    dur = 10.0
    n_frames = int(round(fps * dur))

    audio_mp3 = os.path.join(args.out, "narracion.mp3")
    has_audio = False
    if args.voice and args.voice.lower() != "none":
        has_audio = asyncio.run(generate_tts(args.voice, audio_mp3))
        print(f"Audio TTS ({args.voice}): {'OK' if has_audio else 'SKIPPED'}", flush=True)

    opts = Options()
    opts.add_argument("--headless=new")
    opts.add_argument("--no-sandbox")
    opts.add_argument("--disable-dev-shm-usage")
    opts.add_argument("--window-size=1920,1080")

    driver = webdriver.Chrome(options=opts)
    driver.get("file://" + os.path.abspath(args.html))

    # Wait for TopoJSON + Google Fonts to finish loading
    for _ in range(120):
        ready = driver.execute_script(
            "return window.isMapReady === true && document.fonts && document.fonts.status === 'loaded';"
        )
        if ready:
            break
        time.sleep(0.25)
    time.sleep(0.5)

    print(f"Rendering {n_frames} frames @ {fps}fps ({args.mode})...", flush=True)
    for f_idx in range(n_frames):
        t = f_idx / max(1, n_frames - 1)
        b64 = driver.execute_script(
            "window.renderFrame(arguments[0]); return document.getElementById('c').toDataURL('image/jpeg', 0.94).split(',')[1];",
            t,
        )
        frame_path = os.path.join(frames_dir, f"frame_{f_idx:04d}.jpg")
        with open(frame_path, "wb") as fp:
            fp.write(base64.b64decode(b64))
        if f_idx % 60 == 0 or f_idx == n_frames - 1:
            print(f"  frame {f_idx + 1}/{n_frames}", flush=True)

    # Save a crisp showcase keyframe at t = 0.86
    key_b64 = driver.execute_script(
        "window.renderFrame(0.86); return document.getElementById('c').toDataURL('image/jpeg', 0.95).split(',')[1];"
    )
    key_path = os.path.join(args.out, "preview_kingsmap_antiguo.jpg")
    with open(key_path, "wb") as fp:
        fp.write(base64.b64decode(key_b64))

    driver.quit()

    out_mp4 = os.path.join(args.out, f"kingsmap_antiguo_10s_{args.mode}.mp4")
    cmd = [
        "ffmpeg", "-y", "-v", "error",
        "-framerate", str(fps),
        "-i", os.path.join(frames_dir, "frame_%04d.jpg"),
    ]
    if has_audio:
        cmd += ["-i", audio_mp3]

    vf = "scale=854:480:flags=lanczos" if args.mode == "preview" else "null"
    cmd += [
        "-vf", vf,
        "-c:v", "libx264", "-pix_fmt", "yuv420p",
        "-crf", "22" if args.mode == "preview" else "18",
        "-preset", "fast",
    ]
    if has_audio:
        cmd += ["-c:a", "aac", "-b:a", "192k", "-af", "apad=whole_dur=10", "-t", str(dur)]
    cmd += ["-movflags", "+faststart", out_mp4]

    subprocess.run(cmd, check=True)
    size_mb = os.path.getsize(out_mp4) / (1024 * 1024)
    print(f"SUCCESS: {out_mp4} ({size_mb:.2f} MB)", flush=True)


if __name__ == "__main__":
    main()
