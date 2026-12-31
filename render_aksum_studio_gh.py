#!/usr/bin/env python3
"""
Renderizador 1080p@30fps directo desde Aksum Studio (HTML5 Canvas 2D) para GitHub Actions.
- Usa tus mapas de pergamino 2K, ilustraciones 16:9, stickers PNG y tu voz Orus real embebida.
- Extrae cada cuadro 1920x1080 exacto desde canvas#stage con drawFrame(t) -> CERO temblor.
"""
import argparse, base64, os, subprocess, time
from selenium import webdriver
from selenium.webdriver.chrome.options import Options

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--html", default="aksum_parte4_b5.html")
    ap.add_argument("--block", default="b5b")
    ap.add_argument("--fps", type=int, default=30)
    ap.add_argument("--out", default="studio_mp4_out")
    args = ap.parse_args()

    os.makedirs(args.out, exist_ok=True)
    frames_dir = os.path.join(args.out, f"frames_{args.block}")
    os.makedirs(frames_dir, exist_ok=True)

    opts = Options()
    opts.add_argument("--headless=new")
    opts.add_argument("--no-sandbox")
    opts.add_argument("--disable-dev-shm-usage")
    opts.add_argument("--window-size=1920,1080")

    driver = webdriver.Chrome(options=opts)
    driver.get("file://" + os.path.abspath(args.html))
    time.sleep(2.5)

    # Switch to requested block and clear any selection box
    dur = driver.execute_script("""
      const key = arguments[0];
      if (typeof switchBlock === 'function') switchBlock(key);
      if (typeof selectedId !== 'undefined') selectedId = null;
      return (typeof BLOCKS !== 'undefined' && BLOCKS[key]) ? BLOCKS[key].dur : 60;
    """, args.block)
    time.sleep(1.0)

    # Extract embedded real Orus audio MP3 from <audio id="audio_<block>">
    audio_b64 = driver.execute_script("""
      const el = document.getElementById('audio_' + arguments[0]);
      if (!el || !el.src || !el.src.includes(',')) return '';
      return el.src.split(',')[1];
    """, args.block)
    audio_mp3 = os.path.join(args.out, f"{args.block}_audio.mp3")
    has_audio = False
    if audio_b64:
        with open(audio_mp3, "wb") as f:
            f.write(base64.b64decode(audio_b64))
        has_audio = True

    n_frames = int(round(float(dur) * args.fps))
    print(f"Rendering {args.block}: {dur:.2f}s -> {n_frames} frames @ 1920x1080 {args.fps}fps (audio={has_audio})", flush=True)

    for f_idx in range(n_frames):
        t = f_idx / args.fps
        b64 = driver.execute_script("""
          if (typeof selectedId !== 'undefined') selectedId = null;
          drawFrame(arguments[0]);
          return document.getElementById('stage').toDataURL('image/jpeg', 0.93).split(',')[1];
        """, t)
        with open(os.path.join(frames_dir, f"frame_{f_idx:05d}.jpg"), "wb") as fp:
            fp.write(base64.b64decode(b64))
        if f_idx % 300 == 0:
            print(f"  progress: {f_idx}/{n_frames} ({100*f_idx/max(1,n_frames):.1f}%)", flush=True)

    driver.quit()

    out_mp4 = os.path.join(args.out, f"aksum_{args.block}_1080p.mp4")
    cmd = [
        "ffmpeg", "-y", "-v", "error",
        "-framerate", str(args.fps),
        "-i", os.path.join(frames_dir, "frame_%05d.jpg"),
    ]
    if has_audio:
        cmd += ["-i", audio_mp3, "-c:a", "aac", "-b:a", "192k", "-shortest"]
    cmd += [
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "18", "-preset", "fast",
        "-movflags", "+faststart",
        out_mp4
    ]
    subprocess.run(cmd, check=True)
    print(f"SUCCESS: {out_mp4} ({os.path.getsize(out_mp4)/(1024*1024):.2f} MB)", flush=True)

if __name__ == "__main__":
    main()
