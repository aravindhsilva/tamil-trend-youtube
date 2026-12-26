
import asyncio
import os
import sys
import time
import json
import base64
import subprocess
from pathlib import Path

import requests

# Use Phase 9's proven story, narration and FFmpeg functions.
# Subtitle generation remains disabled in this production flow.
os.environ.setdefault("SCENE_LIMIT", "2")

import phase9_video as p9
import cinematic_effects as ce

ROOT = Path(__file__).resolve().parents[1]

OUTPUT_DIR = ROOT / "output" / "phase13"
AUDIO_DIR = OUTPUT_DIR / "audio"
VIDEO_DIR = OUTPUT_DIR / "segments"
AI_DIR = OUTPUT_DIR / "ai_scenes"

FINAL_VIDEO = OUTPUT_DIR / "tamil_cinematic_test.mp4"

# Retained for compatibility with the daily runner.
# No SRT file is generated or used by this script.
SUBTITLE_FILE = OUTPUT_DIR / "tamil_cinematic_test.srt"

CONCAT_FILE = OUTPUT_DIR / "segments.txt"

for folder in [OUTPUT_DIR, AUDIO_DIR, VIDEO_DIR, AI_DIR]:
    folder.mkdir(parents=True, exist_ok=True)

# Redirect Phase 9 reusable functions to Phase 13 output.
p9.OUTPUT_DIR = OUTPUT_DIR
p9.AUDIO_DIR = AUDIO_DIR
p9.VIDEO_DIR = VIDEO_DIR
p9.FINAL_VIDEO = FINAL_VIDEO
p9.SUBTITLE_FILE = SUBTITLE_FILE
p9.CONCAT_FILE = CONCAT_FILE

BASE_URL = "https://apihub.agnes-ai.com"
MODEL = "agnes-video-2.5-flash"
API_KEY = os.environ.get("AGNES_API_KEY", "").strip()

POLL_INTERVAL = 15
GENERATION_TIMEOUT = 600

# One Agnes request only. No retry.
AGNES_REQUEST_TIMEOUT = 30

WIDTH = p9.WIDTH
HEIGHT = p9.HEIGHT
FPS = p9.FPS

EXPECTED_SCENES = 12
MIN_PRODUCTION_DURATION = 120
MAX_PRODUCTION_DURATION = 180


def log(message):
    print(message, flush=True)


def validate_final_video(video_path, scene_count):
    """Validate duration, video/audio streams and absence of subtitles."""

    if not video_path.exists() or video_path.stat().st_size < 10000:
        raise RuntimeError("Final MP4 is missing or unexpectedly small.")

    command = [
        "ffprobe",
        "-v", "error",
        "-show_entries", "format=duration:stream=codec_type",
        "-of", "json",
        str(video_path),
    ]

    try:
        result = subprocess.run(
            command,
            check=True,
            capture_output=True,
            text=True,
        )
        metadata = json.loads(result.stdout)
    except (subprocess.SubprocessError, json.JSONDecodeError) as exc:
        raise RuntimeError(
            f"Unable to inspect final MP4 with ffprobe: {exc}"
        ) from exc

    try:
        duration = float(metadata["format"]["duration"])
    except (KeyError, TypeError, ValueError) as exc:
        raise RuntimeError(
            "Unable to determine final MP4 duration."
        ) from exc

    stream_types = [
        stream.get("codec_type")
        for stream in metadata.get("streams", [])
    ]

    if "video" not in stream_types:
        raise RuntimeError("Final MP4 has no video stream.")

    if "audio" not in stream_types:
        raise RuntimeError("Final MP4 has no audio stream.")

    if "subtitle" in stream_types:
        raise RuntimeError(
            "Subtitle stream detected in final MP4. "
            "Production video must be subtitle-free."
        )

    log(f"Final video duration: {duration:.2f} seconds")
    log("Video stream: verified")
    log("Audio stream: verified")
    log("Subtitle stream: none")

    # Apply the 2–3 minute rule to the complete 12-scene production.
    # Shorter local test runs are not subject to this duration check.
    if scene_count == EXPECTED_SCENES:
        if not (
            MIN_PRODUCTION_DURATION
            <= duration
            <= MAX_PRODUCTION_DURATION
        ):
            raise RuntimeError(
                "Production video duration is outside the approved "
                f"120–180 second range: {duration:.2f} seconds."
            )

    log("Final MP4 validation passed.")


def create_ai_clip(scene, scene_number, image_path, characters):
    """Try Agnes once. Return MP4 path or None for FFmpeg fallback."""

    if not API_KEY:
        log("Agnes API key unavailable. Using FFmpeg fallback.")
        return None

    visual_prompt = scene.get("visual_prompt_english", "").strip()

    if not visual_prompt:
        log("No English visual prompt. Using FFmpeg fallback.")
        return None

    character_details = "\n".join(
        f"{c.get('name', 'Character')}: {c.get('appearance', '')}"
        for c in characters
    )

    prompt = (
        f"{visual_prompt}\n\n"
        f"Character continuity:\n{character_details}\n\n"
        "Animate this exact starting image naturally. Preserve the "
        "characters, faces, clothing, architecture and composition. "
        "Add realistic environmental movement, subtle character movement "
        "and gentle cinematic camera motion. Photorealistic live-action "
        "fantasy film. No cartoon style, no captions, no text, no logos, "
        "no scene cuts."
    )

    payload = {
        "model": MODEL,
        "prompt": prompt,
        "mode": "keyframe",
        "first_frame": base64.b64encode(
            image_path.read_bytes()
        ).decode("ascii"),
        "seconds": "5",
        "size": "720P",
        "n": 1,
    }

    headers = {
        "Authorization": f"Bearer {API_KEY}",
        "Content-Type": "application/json",
    }

    log(f"Attempting Agnes AI motion for scene {scene_number}...")

    try:
        # One request only. No retry or waiting period.
        try:
            response = requests.post(
                f"{BASE_URL}/v1/videos",
                headers=headers,
                json=payload,
                timeout=AGNES_REQUEST_TIMEOUT,
            )

            if response.status_code in (429, 503):
                log(
                    f"Agnes HTTP {response.status_code}. "
                    "Switching immediately to FFmpeg."
                )
                return None

            response.raise_for_status()

        except requests.RequestException as exc:
            log(f"Agnes request failed: {exc}")
            log("Switching immediately to FFmpeg.")
            return None

        job = response.json()

        video_id = (
            job.get("video_id")
            or job.get("id")
            or job.get("task_id")
        )

        if not video_id:
            log("Agnes returned no job ID. Using FFmpeg.")
            return None

        log(f"Agnes accepted scene {scene_number}: {video_id}")

        deadline = time.monotonic() + GENERATION_TIMEOUT

        while time.monotonic() < deadline:
            time.sleep(POLL_INTERVAL)

            poll = requests.get(
                f"{BASE_URL}/agnesapi",
                headers=headers,
                params={
                    "video_id": video_id,
                    "model_name": MODEL,
                },
                timeout=45,
            )
            poll.raise_for_status()

            status_data = poll.json()
            status = str(status_data.get("status", "")).lower()

            log(f"Agnes scene {scene_number}: {status}")

            if status == "failed":
                log("Agnes generation failed. Using FFmpeg.")
                return None

            if status == "completed":
                video_url = (
                    status_data.get("video_url")
                    or status_data.get("url")
                )

                if not video_url:
                    log("No video URL returned. Using FFmpeg.")
                    return None

                output_file = AI_DIR / f"scene_{scene_number:02d}.mp4"

                download = requests.get(
                    video_url,
                    timeout=120,
                    stream=True,
                )
                download.raise_for_status()

                with output_file.open("wb") as f:
                    for chunk in download.iter_content(
                        chunk_size=1024 * 1024
                    ):
                        if chunk:
                            f.write(chunk)

                if output_file.stat().st_size < 10000:
                    log("AI video file is too small. Using FFmpeg.")
                    output_file.unlink(missing_ok=True)
                    return None

                log(f"AI video downloaded: {output_file}")
                return output_file

        log("Agnes timed out. Using FFmpeg.")
        return None

    except Exception as exc:
        log(f"Agnes error: {exc}")
        log("Using FFmpeg fallback.")
        return None


def create_ai_segment(ai_video, audio_path, output_path, audio_duration):
    """Add the original Tamil narration to an AI clip."""

    total_duration = audio_duration + p9.SCENE_TAIL_SECONDS

    video_filter = (
        f"scale={WIDTH}:{HEIGHT}:force_original_aspect_ratio=increase,"
        f"crop={WIDTH}:{HEIGHT},"
        f"fps={FPS},"
        "tpad=stop_mode=clone:stop_duration=120,"
        f"trim=duration={total_duration},"
        "setpts=PTS-STARTPTS,"
        "format=yuv420p"
    )

    audio_filter = (
        f"apad=pad_dur={p9.SCENE_TAIL_SECONDS},"
        f"atrim=duration={total_duration}"
    )

    command = [
        "ffmpeg", "-y",
        "-i", str(ai_video),
        "-i", str(audio_path),
        "-map", "0:v:0",
        "-map", "1:a:0",
        "-vf", video_filter,
        "-af", audio_filter,
        "-t", str(total_duration),
        "-c:v", "libx264",
        "-preset", p9.VIDEO_PRESET,
        "-crf", p9.VIDEO_CRF,
        "-c:a", "aac",
        "-b:a", p9.AUDIO_BITRATE,
        "-pix_fmt", "yuv420p",
        "-shortest",
        "-movflags", "+faststart",
        str(output_path),
    ]

    p9.run_command(command)


def main():
    log("=" * 65)
    log("PHASE 13 - HYBRID CINEMATIC VIDEO")
    log("=" * 65)

    story, all_scenes = p9.load_story()

    scene_limit = int(os.environ.get("SCENE_LIMIT", "2"))

    if scene_limit < 1 or scene_limit > len(all_scenes):
        raise RuntimeError("Invalid SCENE_LIMIT.")

    scenes = all_scenes[:scene_limit]

    if scene_limit == EXPECTED_SCENES and len(scenes) != EXPECTED_SCENES:
        raise RuntimeError(
            f"Production requires exactly {EXPECTED_SCENES} scenes."
        )

    # Validate all source images against the current story.
    story_fingerprint = p9.calculate_story_fingerprint(story)

    image_lookup = p9.load_image_manifest(
        all_scenes,
        story_fingerprint,
    )

    characters = story.get("characters", [])

    log(f"Story: {story.get('title', 'Tamil Fantasy')}")
    log(f"Scenes selected: {len(scenes)}")
    log(f"AI service configured: {'Yes' if API_KEY else 'No'}")
    log(
        "Agnes policy: One attempt, immediate FFmpeg fallback on failure"
    )
    log("Subtitles: DISABLED")
    log("Tamil narration: ENABLED")
    log("YouTube upload: DISABLED")
    log("")

    concat_paths = []

    for index, scene in enumerate(scenes, start=1):
        scene_number = int(scene.get("scene_number", index))

        narration = scene.get("narration_tamil", "").strip()

        if not narration:
            raise RuntimeError(
                f"Missing Tamil narration for scene {scene_number}"
            )

        image_path = image_lookup[scene_number]["path"]

        audio_path = AUDIO_DIR / f"scene_{scene_number:02d}.mp3"
        video_path = VIDEO_DIR / f"scene_{scene_number:02d}.mp4"

        log("-" * 65)
        log(f"Processing scene {index}/{len(scenes)}")
        log(f"Image: {image_path.name}")

        # Generate narration once. Both video methods use this audio.
        log("Generating Tamil narration...")

        asyncio.run(
            p9.generate_narration(
                narration,
                audio_path,
            )
        )

        audio_duration = p9.get_audio_duration(audio_path)

        if audio_duration <= 0:
            raise RuntimeError("Invalid narration audio duration.")

        log(f"Narration duration: {audio_duration:.2f} seconds")

        # Attempt AI motion once, then use FFmpeg if unavailable.
        ai_video = create_ai_clip(
            scene,
            scene_number,
            image_path,
            characters,
        )

        if ai_video:
            log("Creating AI-motion video segment...")

            create_ai_segment(
                ai_video,
                audio_path,
                video_path,
                audio_duration,
            )
        else:
            log("Creating FFmpeg cinematic fallback...")

            p9.create_video_segment(
                image_path=image_path,
                audio_path=audio_path,
                output_path=video_path,
                audio_duration=audio_duration,
                scene_index=index,
            )

        if not video_path.exists() or video_path.stat().st_size < 10000:
            raise RuntimeError(
                f"Scene video was not created correctly: {video_path}"
            )

        concat_paths.append(video_path)

    log("")
    log("Combining scene videos...")

    p9.create_concat_file(concat_paths)
    p9.combine_video()

    # No SRT generation, subtitle repair or subtitle burn-in.
    # Validate the actual final MP4 before it can be used downstream.
    validate_final_video(FINAL_VIDEO, len(scenes))

    log("")
    log("=" * 65)
    log("PHASE 13 VIDEO COMPLETE")
    log("=" * 65)
    log(f"Story: {story.get('title', '')}")
    log(f"Scenes: {len(scenes)}")
    log(f"Video: {FINAL_VIDEO}")
    log("Subtitles: DISABLED")
    log("Tamil narration: ENABLED")
    log("YouTube upload: NOT PERFORMED")


if __name__ == "__main__":
    main()
