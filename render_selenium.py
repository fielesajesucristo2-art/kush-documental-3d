#!/usr/bin/env python3
"""
Renderizador profesional para Bloque 1 de El Reino de Kush:
- Genera narración con Microsoft Neural TTS (edge-tts, 100% gratis)
- Mide la duración exacta de cada escena con ffprobe
- Renderiza MapLibre 3D frame a frame con Chrome + Selenium
- Normaliza audio (pico <= -2.0 dB) y ensambla el MP4 final con FFmpeg
"""
import argparse, asyncio, json, os, subprocess, time
import edge_tts
from selenium import webdriver
from selenium.webdriver.chrome.options import Options

async def generate_tts(text, out_mp3, voice="es-MX-JorgeNeural", rate="-4%"):
    comm = edge_tts.Communicate(text, voice=voice, rate=rate)
    await comm.save(out_mp3)

def get_audio_duration(mp3_path):
    res = subprocess.run([
        "ffprobe", "-v", "error", "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1", mp3_path
    ], capture_output=True, text=True, check=True)
    return float(res.stdout.strip())

def render_scene(driver, scene_obj, fps, out_dir, voice):
    s_idx = scene_obj["scene"]
    frames_dir = os.path.join(out_dir, f"frames_s{s_idx}")
    os.makedirs(frames_dir, exist_ok=True)

    # 1. Generate voiceover MP3
    raw_mp3 = os.path.join(out_dir, f"audio_s{s_idx}_raw.mp3")
    asyncio.run(generate_tts(scene_obj["text"], raw_mp3, voice=voice))
    audio_dur = get_audio_duration(raw_mp3)
    total_dur = audio_dur + 1.0  # 1s breathing room at end of scene
    n_frames = max(24, int(round(fps * total_dur)))
    print(f"[AUDIO] Escena {s_idx} ({scene_obj['id']}): {audio_dur:.2f}s -> {n_frames} frames @ {fps}fps")

    # 2. Capture deterministic WebGL frames
    for f in range(n_frames):
        t = f / max(1, n_frames - 1)
        driver.execute_script("window.setSceneProgress(arguments[0], arguments[1]);", s_idx, t)
        time.sleep(0.45 if f == 0 else 0.04)
        driver.save_screenshot(os.path.join(frames_dir, f"frame_{f:04d}.png"))

    # 3. Mux video + normalized voiceover (peak <= -2.0 dB) with smooth fade in/out
    fade_out_st = max(0.1, total_dur - 0.5)
    out_mp4 = os.path.join(out_dir, f"bloque1_escena_{s_idx}.mp4")
    subprocess.run([
        "ffmpeg", "-y",
        "-framerate", str(fps), "-i", os.path.join(frames_dir, "frame_%04d.png"),
        "-i", raw_mp3,
        "-vf", f"scale=trunc(iw/2)*2:trunc(ih/2)*2,fade=t=in:st=0:d=0.4,fade=t=out:st={fade_out_st:.2f}:d=0.45",
        "-af", "loudnorm=I=-16:TP=-2.0:LRA=11,apad=pad_dur=1.0",
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "19",
        "-c:a", "aac", "-b:a", "192k", "-ar", "48000",
        "-shortest", "-movflags", "+faststart", out_mp4
    ], check=True)
    print(f"[OK] Escena {s_idx} -> {out_mp4}")
    return out_mp4

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", choices=["preview", "master"], default="preview")
    parser.add_argument("--scene", type=int, default=-1, help="0..3 o -1 para todas las escenas")
    parser.add_argument("--voice", default="es-MX-JorgeNeural")
    parser.add_argument("--html", default="cap1_kush.html")
    parser.add_argument("--script", default="guion_bloque1.json")
    parser.add_argument("--out", default="renders_out")
    args = parser.parse_args()

    width, height, fps = (854, 480, 24) if args.mode == "preview" else (1920, 1080, 30)
    os.makedirs(args.out, exist_ok=True)

    with open(args.script, "r", encoding="utf-8") as f:
        scenes_data = json.load(f)

    target_scenes = [s for s in scenes_data if args.scene < 0 or s["scene"] == args.scene]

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
        for _ in range(40):
            if driver.execute_script("return window.__MAP_READY__ === true;"):
                break
            time.sleep(0.5)
        time.sleep(1.5)

        outputs = [render_scene(driver, s, fps, args.out, args.voice) for s in target_scenes]

        if len(outputs) > 1:
            concat_txt = os.path.join(args.out, "concat.txt")
            with open(concat_txt, "w", encoding="utf-8") as f:
                for p in outputs:
                    f.write(f"file '{os.path.abspath(p)}'\n")
            final_mp4 = os.path.join(args.out, f"bloque1_kush_{args.mode}.mp4")
            subprocess.run([
                "ffmpeg", "-y", "-f", "concat", "-safe", "0",
                "-i", concat_txt, "-c", "copy", "-movflags", "+faststart", final_mp4
            ], check=True)
            print(f"[FINAL] {final_mp4}")
    finally:
        driver.quit()

if __name__ == "__main__":
    main()
