#!/usr/bin/env python3
"""
Renderizador determinista frame-a-frame de cap1_kush.html usando Selenium + Chrome + FFmpeg.
Compatible con Python 3.11+, Selenium 4 y FFmpeg 5+.

Uso:
  # Prueba rápida (480p @ 24fps, 6s por escena):
  python3 render_selenium.py --mode preview

  # Render Master (1080p @ 30fps, 12s por escena):
  python3 render_selenium.py --mode master

  # Renderizar o parchear solo 1 escena (0=Prólogo, 1=Cataratas, 2=Kerma, 3=Jebel Barkal):
  python3 render_selenium.py --mode preview --scene 0
"""
import argparse, os, time, subprocess
from selenium import webdriver
from selenium.webdriver.chrome.options import Options

def render_scene(driver, scene_idx, fps, duration_s, out_dir):
    n_frames = int(fps * duration_s)
    frames_dir = os.path.join(out_dir, f"frames_s{scene_idx}")
    os.makedirs(frames_dir, exist_ok=True)

    for f in range(n_frames):
        t = f / max(1, n_frames - 1)
        driver.execute_script("window.setSceneProgress(arguments[0], arguments[1]);", scene_idx, t)
        # Espera breve para que WebGL pinte tiles nuevos en el primer frame
        time.sleep(0.35 if f == 0 else 0.06)
        driver.save_screenshot(os.path.join(frames_dir, f"frame_{f:04d}.png"))

    out_mp4 = os.path.join(out_dir, f"cap1_escena_{scene_idx}.mp4")
    subprocess.run([
        "ffmpeg", "-y", "-framerate", str(fps),
        "-i", os.path.join(frames_dir, "frame_%04d.png"),
        "-vf", "scale=trunc(iw/2)*2:trunc(ih/2)*2",
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "19",
        "-movflags", "+faststart", out_mp4
    ], check=True)
    print(f"[OK] Escena {scene_idx} -> {out_mp4}")
    return out_mp4

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", choices=["preview", "master"], default="preview")
    parser.add_argument("--scene", type=int, default=-1, help="0..3 o -1 para todas")
    parser.add_argument("--html", default="cap1_kush.html")
    parser.add_argument("--out", default="renders_cap1")
    args = parser.parse_args()

    width, height, fps, dur = (854, 480, 24, 6) if args.mode == "preview" else (1920, 1080, 30, 12)
    os.makedirs(args.out, exist_ok=True)

    opts = Options()
    opts.add_argument("--headless=new")
    opts.add_argument(f"--window-size={width},{height}")
    opts.add_argument("--use-gl=angle")
    opts.add_argument("--use-angle=swiftshader")
    opts.add_argument("--enable-webgl")
    opts.add_argument("--ignore-gpu-blocklist")
    opts.add_argument("--no-sandbox")
    opts.add_argument("--disable-dev-shm-usage")

    driver = webdriver.Chrome(options=opts)
    try:
        html_url = "file://" + os.path.abspath(args.html) + "?render=1"
        driver.get(html_url)
        # Esperar a que MapLibre cargue el terreno inicial
        for _ in range(40):
            if driver.execute_script("return window.__MAP_READY__ === true;"):
                break
            time.sleep(0.5)
        time.sleep(1.5)

        scenes = [args.scene] if args.scene >= 0 else [0, 1, 2, 3]
        outputs = [render_scene(driver, s, fps, dur, args.out) for s in scenes]

        if len(outputs) > 1:
            concat_txt = os.path.join(args.out, "concat.txt")
            with open(concat_txt, "w") as f:
                for p in outputs:
                    f.write(f"file '{os.path.abspath(p)}'\n")
            final_mp4 = os.path.join(args.out, f"cap1_kush_{args.mode}.mp4")
            subprocess.run([
                "ffmpeg", "-y", "-f", "concat", "-safe", "0",
                "-i", concat_txt, "-c", "copy", final_mp4
            ], check=True)
            print(f"[FINAL] {final_mp4}")
    finally:
        driver.quit()

if __name__ == "__main__":
    main()
