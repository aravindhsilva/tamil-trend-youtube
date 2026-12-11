
import os
import sys
import json
import time
import base64
from pathlib import Path

import requests

BASE_URL = "https://apihub.agnes-ai.com"
MODEL = "agnes-video-2.5-flash"
OUTPUT_DIR = Path("output/phase12/scenes")
POLL_INTERVAL = 20
GENERATION_TIMEOUT = 900

API_KEY = os.environ.get("AGNES_API_KEY", "").strip()

if not API_KEY:
    raise SystemExit("ERROR: AGNES_API_KEY is missing.")

HEADERS = {
    "Authorization": f"Bearer {API_KEY}",
    "Content-Type": "application/json",
}

STORY_FILE = Path("output/story/story.json")
IMAGE_DIR = Path("output/scene_images")

if not STORY_FILE.exists():
    raise SystemExit(f"Missing story file: {STORY_FILE}")

with STORY_FILE.open("r", encoding="utf-8") as f:
    story = json.load(f)

scenes = story.get("scenes", [])
characters = story.get("characters", [])

if len(scenes) < 2:
    raise SystemExit("Story must contain at least two scenes.")

character_details = "\n".join(
    f"{c.get('name', 'Character')}: {c.get('appearance', '')}"
    for c in characters
)

OUTPUT_DIR.mkdir(parents=True, exist_ok=True)


def create_video(scene, scene_number):
    image_path = IMAGE_DIR / f"scene_{scene_number:02d}_scene.jpg"

    if not image_path.exists():
        raise RuntimeError(f"Missing reference image: {image_path}")

    image_b64 = base64.b64encode(image_path.read_bytes()).decode("ascii")

    visual_prompt = scene.get("visual_prompt_english", "").strip()
    title = scene.get("scene_title", f"Scene {scene_number}")

    if not visual_prompt:
        raise RuntimeError(f"Scene {scene_number} has no visual prompt.")

    if scene_number == 1:
        motion = (
            "Animate the existing composition naturally. Kavin slowly walks "
            "forward along the ancient cobblestone path while dense mountain "
            "fog flows around the stone cottages and trees. His jacket moves "
            "slightly in the breeze. Use a slow cinematic camera push-in. "
            "Keep Kavin's face, clothing, body proportions and the village "
            "architecture consistent with the starting image."
        )
    else:
        motion = (
            "Animate the existing composition naturally. Meera carefully "
            "moves her hand closer to the glowing blue moss as tiny cyan "
            "spores drift through the air. Kavin approaches slowly in the "
            "background. Use a gentle cinematic camera movement. Preserve "
            "both characters' faces, clothing, body proportions and the "
            "original pavilion composition."
        )

    prompt = (
        f"{visual_prompt}\n\n"
        f"Character continuity:\n{character_details}\n\n"
        f"Motion direction:\n{motion}\n\n"
        "Photorealistic cinematic live-action fantasy film, realistic human "
        "movement, natural physics, detailed environmental motion, "
        "professional film lighting, stable camera, no cartoon style, "
        "no illustration, no captions, no text, no logos, no scene cuts."
    )

    payload = {
        "model": MODEL,
        "prompt": prompt,
        "mode": "img2video",
        "first_frame": image_b64,
        "seconds": "5",
        "size": "720P",
        "aspect_ratio": "16:9",
        "n": 1,
    }

    print(f"\nSubmitting scene {scene_number}: {title}")

    response = None

    for attempt in range(1, 6):
        try:
            response = requests.post(
                f"{BASE_URL}/v1/videos",
                headers=HEADERS,
                json=payload,
                timeout=120,
            )
        except requests.RequestException as exc:
            if attempt == 5:
                raise RuntimeError(f"Submission failed: {exc}") from exc
            print(f"Connection error; retry {attempt}/5 in 30 seconds.")
            time.sleep(30)
            continue

        if response.status_code in (429, 503):
            if attempt == 5:
                raise RuntimeError(
                    f"Agnes queue unavailable: HTTP {response.status_code}"
                )
            print(
                f"Agnes queue busy (HTTP {response.status_code}); "
                f"retry {attempt}/5 in 45 seconds."
            )
            time.sleep(45)
            continue

        if response.status_code not in (200, 201, 202):
            raise RuntimeError(
                f"Agnes submission failed: HTTP {response.status_code}: "
                f"{response.text[:1000]}"
            )
        break

    try:
        job = response.json()
    except ValueError as exc:
        raise RuntimeError("Agnes returned an invalid JSON response.") from exc

    video_id = job.get("video_id")

    if not video_id:
        video_id = job.get("id") or job.get("task_id")

    if not video_id:
        raise RuntimeError(
            f"No video ID in Agnes response: {json.dumps(job)[:1000]}"
        )

    print(f"Job accepted. Video ID: {video_id}")

    poll_url = f"{BASE_URL}/agnesapi"

    deadline = time.monotonic() + GENERATION_TIMEOUT

    while time.monotonic() < deadline:
        time.sleep(POLL_INTERVAL)

        try:
            poll = requests.get(
                poll_url,
                headers=HEADERS,
                params={
                    "video_id": video_id,
                    "model_name": MODEL,
                },
                timeout=60,
            )
            poll.raise_for_status()
            status_data = poll.json()
        except (requests.RequestException, ValueError) as exc:
            print(f"Temporary polling error: {exc}")
            continue

        status = str(status_data.get("status", "")).lower()
        progress = status_data.get("progress", "?")

        print(f"Scene {scene_number}: status={status}, progress={progress}")

        if status == "failed":
            raise RuntimeError(
                f"Agnes generation failed: {status_data.get('error')}"
            )

        if status == "completed":
            video_url = status_data.get("video_url") or status_data.get("url")
            if not video_url:
                raise RuntimeError("Completed job did not include a video URL.")

            print("Downloading generated clip...")

            download = requests.get(video_url, timeout=180, stream=True)
            download.raise_for_status()

            output_file = OUTPUT_DIR / f"scene_{scene_number:02d}.mp4"

            with output_file.open("wb") as f:
                for chunk in download.iter_content(chunk_size=1024 * 1024):
                    if chunk:
                        f.write(chunk)

            if not output_file.exists() or output_file.stat().st_size < 10000:
                raise RuntimeError("Downloaded video is missing or too small.")

            print(
                f"SUCCESS: {output_file} "
                f"({output_file.stat().st_size:,} bytes)"
            )
            return

    raise TimeoutError(
        f"Scene {scene_number} did not finish within "
        f"{GENERATION_TIMEOUT // 60} minutes. Video ID: {video_id}"
    )


print("=" * 60)
print("PHASE 12 - AGNES CINEMATIC VIDEO TEST")
print("=" * 60)
print("Story:", story.get("title", "Untitled"))
print("Scenes to generate: 2")
print("Model:", MODEL)
print("Resolution: 720P")
print("Duration: 5 seconds per scene")
print("YouTube upload: DISABLED")

for number, scene in enumerate(scenes[:2], start=1):
    create_video(scene, number)

print("\nBoth scene clips generated successfully.")
print("Output folder:", OUTPUT_DIR)
