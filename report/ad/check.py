"""Checks a video for smoothness: frame rate and frame count (ffprobe), and how many frames
inside moving sections are exact repeats of the frame before (a stutter). Decodes a few
windows to small grey frames with ffmpeg and compares neighbours."""

import json
import subprocess
import sys
from pathlib import Path

video = sys.argv[1]
ffmpeg = sys.argv[2]
ffprobe = str(Path(ffmpeg).with_name("ffprobe.exe"))
info = json.loads(
    subprocess.run(
        [ffprobe, "-v", "error", "-select_streams", "v:0", "-count_frames", "-show_entries",
         "stream=r_frame_rate,avg_frame_rate,nb_read_frames,width,height,codec_name:format=duration",
         "-of", "json", video],
        capture_output=True, text=True, check=True,
    ).stdout
)
st = info["streams"][0]
print("video:", st["codec_name"], f"{st['width']}x{st['height']}", "rate", st["r_frame_rate"], "avg", st["avg_frame_rate"],
      "frames", st["nb_read_frames"], "duration", info["format"]["duration"])
audio = subprocess.run([ffprobe, "-v", "error", "-select_streams", "a:0", "-show_entries", "stream=codec_name,sample_rate,channels", "-of", "csv=p=0", video], capture_output=True, text=True).stdout.strip()
print("audio:", audio)

W, H = 160, 90
for start, length, label in [(1.0, 1.5, "logo"), (6.0, 2.0, "counter"), (29.0, 3.0, "live room"), (40.0, 3.0, "case scroll"), (51.0, 3.0, "run scroll")]:
    raw = subprocess.run(
        [ffmpeg, "-v", "error", "-ss", str(start), "-t", str(length), "-i", video, "-vf", f"scale={W}:{H},format=gray", "-f", "rawvideo", "-"],
        capture_output=True, check=True,
    ).stdout
    n = len(raw) // (W * H)
    frames = [raw[i * W * H:(i + 1) * W * H] for i in range(n)]
    same = sum(1 for a, b in zip(frames, frames[1:], strict=False) if a == b)
    print(f"{label:12s} {n} frames decoded, {same} exact repeats of the previous frame")
