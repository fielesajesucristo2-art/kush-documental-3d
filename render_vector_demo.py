#!/usr/bin/env python3
import os, subprocess, time
from selenium import webdriver
from selenium.webdriver.chrome.options import Options

OUT_DIR = "vector_demo_out"
os.makedirs(OUT_DIR, exist_ok=True)
FRAMES_DIR = os.path.join(OUT_DIR, "frames")
os.makedirs(FRAMES_DIR, exist_ok=True)

opts = Options()
opts.add_argument("--headless=new")
opts.add_argument("--no-sandbox")
opts.add_argument("--disable-dev-shm-usage")
opts.add_argument("--window-size=1920,1080")
opts.add_argument("--force-device-scale-factor=1")

driver = webdriver.Chrome(options=opts)
html_url = "file://" + os.path.abspath("aksum_vector_demo.html")
driver.get(html_url)

# Wait until TopoJSON world-atlas is loaded
for _ in range(60):
    if driver.execute_script("return window.isVectorReady === true;"):
        break
    time.sleep(0.25)

fps = 30
dur = 10.0
n_frames = int(fps * dur)
print(f"Rendering {n_frames} frames @ 1920x1080 {fps}fps...", flush=True)

for f in range(n_frames):
    t = f / max(1, n_frames - 1)
    driver.execute_script("window.renderFrame(arguments[0]);", t)
    driver.save_screenshot(os.path.join(FRAMES_DIR, f"frame_{f:04d}.png"))

driver.quit()

out_mp4 = os.path.join(OUT_DIR, "aksum_vector_demo_1080p.mp4")
subprocess.run([
    "ffmpeg", "-y", "-v", "error",
    "-framerate", str(fps),
    "-i", os.path.join(FRAMES_DIR, "frame_%04d.png"),
    "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "18", "-preset", "fast",
    "-movflags", "+faststart",
    out_mp4
], check=True)
print("DONE:", out_mp4)
