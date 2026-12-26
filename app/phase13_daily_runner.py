
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
APP_DIR = ROOT / "app"

sys.path.insert(0, str(APP_DIR))

# Use all 12 scenes in the daily workflow.
os.environ["SCENE_LIMIT"] = "12"

import phase13_cinematic_video as phase13

# Keep the approved Phase 13 rendering logic unchanged.
DAILY_DIR = ROOT / "output" / "daily"

phase13.OUTPUT_DIR = DAILY_DIR
phase13.AUDIO_DIR = DAILY_DIR / "audio"
phase13.VIDEO_DIR = DAILY_DIR / "segments"
phase13.AI_DIR = DAILY_DIR / "ai_scenes"

phase13.FINAL_VIDEO = DAILY_DIR / "maayathirai_daily.mp4"
phase13.SUBTITLE_FILE = DAILY_DIR / "maayathirai_daily.srt"
phase13.CONCAT_FILE = DAILY_DIR / "segments.txt"

# Redirect the imported Phase 9 helper paths too.
phase13.p9.OUTPUT_DIR = DAILY_DIR
phase13.p9.AUDIO_DIR = phase13.AUDIO_DIR
phase13.p9.VIDEO_DIR = phase13.VIDEO_DIR
phase13.p9.FINAL_VIDEO = phase13.FINAL_VIDEO
phase13.p9.SUBTITLE_FILE = phase13.SUBTITLE_FILE
phase13.p9.CONCAT_FILE = phase13.CONCAT_FILE

for folder in (
    DAILY_DIR,
    phase13.AUDIO_DIR,
    phase13.VIDEO_DIR,
    phase13.AI_DIR,
):
    folder.mkdir(parents=True, exist_ok=True)

print("MAAYATHIRAI DAILY VIDEO RUNNER")
print("Scene limit: 12")
print("Output:", phase13.FINAL_VIDEO)
print("The original Phase 13 test output remains separate.")

phase13.main()
