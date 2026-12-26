
import asyncio
import hashlib
import json
import math
import os
import subprocess
from pathlib import Path

import edge_tts
from PIL import Image


# ============================================================
# CONFIGURATION
# ============================================================

ROOT = Path(__file__).resolve().parents[1]

STORY_FILE = ROOT / "output" / "story" / "story.json"

SCENE_IMAGE_DIR = ROOT / "output" / "scene_images"
IMAGE_MANIFEST = SCENE_IMAGE_DIR / "manifest.json"

OUTPUT_DIR = ROOT / "output" / "phase9"

AUDIO_DIR = OUTPUT_DIR / "audio"
VIDEO_DIR = OUTPUT_DIR / "segments"

CONCAT_FILE = OUTPUT_DIR / "segments.txt"

WIDTH = 1280
HEIGHT = 720
FPS = 12

VOICE = "ta-IN-PallaviNeural"

VIDEO_PRESET = "ultrafast"
VIDEO_CRF = "23"
AUDIO_BITRATE = "128k"

SCENE_FADE_SECONDS = 0.35
SCENE_TAIL_SECONDS = 0.35

# New episode format: exactly 12 scenes.
EXPECTED_SCENES = 12

# Default: process all 12 scenes.
# Test workflow: set SCENE_LIMIT=2.
# Set SCENE_LIMIT=0 to process all scenes.
SCENE_LIMIT = int(os.getenv("SCENE_LIMIT", "12"))

if SCENE_LIMIT < 0 or SCENE_LIMIT > EXPECTED_SCENES:
    raise ValueError(
        f"SCENE_LIMIT must be between 0 and {EXPECTED_SCENES}."
    )

IS_SAMPLE = 0 < SCENE_LIMIT < EXPECTED_SCENES

# Full episode duration target.
MIN_VIDEO_DURATION = 120
MAX_VIDEO_DURATION = 180

if IS_SAMPLE:
    FINAL_VIDEO = OUTPUT_DIR / "tamil_fantasy_sample.mp4"
    SUBTITLE_FILE = OUTPUT_DIR / "tamil_sample_subtitles.srt"
else:
    FINAL_VIDEO = OUTPUT_DIR / "tamil_fantasy_movie.mp4"
    SUBTITLE_FILE = OUTPUT_DIR / "tamil_subtitles.srt"

for folder in [AUDIO_DIR, VIDEO_DIR]:
    folder.mkdir(parents=True, exist_ok=True)

OUTPUT_DIR.mkdir(parents=True, exist_ok=True)


# ============================================================
# COMMAND EXECUTION
# ============================================================

def run_command(command):
    print(
        "Running:",
        " ".join(map(str, command[:5])),
        "...",
        flush=True
    )

    result = subprocess.run(
        [str(x) for x in command],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True
    )

    if result.returncode != 0:
        print("COMMAND FAILED:")
        print(result.stderr[-10000:])
        raise RuntimeError(
            f"Command failed with exit code {result.returncode}"
        )


def get_audio_duration(audio_path):
    result = subprocess.run(
        [
            "ffprobe",
            "-v", "error",
            "-show_entries", "format=duration",
            "-of", "default=noprint_wrappers=1:nokey=1",
            str(audio_path)
        ],
        check=True,
        capture_output=True,
        text=True
    )

    return float(result.stdout.strip())


def srt_timestamp(seconds):
    milliseconds = int(round(seconds * 1000))

    hours = milliseconds // 3600000
    milliseconds %= 3600000

    minutes = milliseconds // 60000
    milliseconds %= 60000

    secs = milliseconds // 1000
    milliseconds %= 1000

    return (
        f"{hours:02}:"
        f"{minutes:02}:"
        f"{secs:02},"
        f"{milliseconds:03}"
    )


# ============================================================
# LOAD STORY
# ============================================================

def load_story():
    if not STORY_FILE.exists():
        raise FileNotFoundError(
            f"Story file not found: {STORY_FILE}"
        )

    with open(STORY_FILE, "r", encoding="utf-8") as file:
        story = json.load(file)

    scenes = story.get("scenes", [])

    if len(scenes) != EXPECTED_SCENES:
        raise RuntimeError(
            f"Expected {EXPECTED_SCENES} scenes, "
            f"found {len(scenes)}."
        )

    return story, scenes


def calculate_story_fingerprint(story):
    story_content = json.dumps(
        story,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )

    return hashlib.sha256(
        story_content.encode("utf-8")
    ).hexdigest()


# ============================================================
# LOAD PHASE 11 IMAGE MANIFEST
# ============================================================

def load_image_manifest(scenes, story_fingerprint):
    if not IMAGE_MANIFEST.exists():
        raise FileNotFoundError(
            f"Phase 11 manifest not found: {IMAGE_MANIFEST}"
        )

    with open(IMAGE_MANIFEST, "r", encoding="utf-8") as file:
        manifest = json.load(file)

    if not isinstance(manifest, list):
        raise RuntimeError("Image manifest must be a JSON list.")

    image_lookup = {}

    for item in manifest:
        if not isinstance(item, dict):
            continue

        # Only use images belonging to the current story.
        if item.get("story_fingerprint") != story_fingerprint:
            continue

        scene_number = int(item.get("scene_number", 0))
        image_file = item.get("image_file")

        if not scene_number or not image_file:
            continue

        if scene_number in image_lookup:
            raise RuntimeError(
                f"Duplicate image manifest entry for scene "
                f"{scene_number}."
            )

        image_path = SCENE_IMAGE_DIR / image_file

        if not image_path.exists():
            raise FileNotFoundError(
                f"Image missing for scene {scene_number}: "
                f"{image_path}"
            )

        try:
            with Image.open(image_path) as image:
                image.verify()

        except Exception as exc:
            raise RuntimeError(
                f"Invalid image for scene {scene_number}: {exc}"
            ) from exc

        image_lookup[scene_number] = {
            "path": image_path,
            "source": item.get("image_source", "unknown"),
            "license": item.get("license", "")
        }

    if len(image_lookup) != EXPECTED_SCENES:
        raise RuntimeError(
            f"Expected {EXPECTED_SCENES} images for the current "
            f"story, found {len(image_lookup)}."
        )

    for index, scene in enumerate(scenes, start=1):
        scene_number = int(scene.get("scene_number", index))

        if scene_number not in image_lookup:
            raise RuntimeError(
                f"No image found for story scene {scene_number}."
            )

    return image_lookup


# ============================================================
# TAMIL NARRATION
# ============================================================

async def generate_narration(text, output_path):
    communicate = edge_tts.Communicate(
        text=text,
        voice=VOICE,
        rate="+0%",
        pitch="+0Hz"
    )

    await communicate.save(str(output_path))

    if not output_path.exists():
        raise RuntimeError(
            f"Narration file was not created: {output_path}"
        )

    if output_path.stat().st_size == 0:
        raise RuntimeError(
            f"Narration file is empty: {output_path}"
        )


# ============================================================
# CINEMATIC VIDEO SEGMENT
# ============================================================

def create_video_segment(
    image_path,
    audio_path,
    output_path,
    audio_duration,
    scene_index
):
    total_duration = audio_duration + SCENE_TAIL_SECONDS

    total_frames = max(
        1,
        math.ceil(total_duration * FPS)
    )

    fade_duration = min(
        SCENE_FADE_SECONDS,
        total_duration / 4
    )

    fade_out_start = max(
        0,
        total_duration - fade_duration
    )

    # Alternate horizontal pan direction.
    if scene_index % 2 == 0:
        x_expression = (
            f"(iw-iw/zoom)*(1-on/{total_frames})"
        )
    else:
        x_expression = (
            f"(iw-iw/zoom)*(on/{total_frames})"
        )

    # Slight vertical movement for selected scenes.
    if scene_index % 3 == 0:
        y_expression = "(ih-ih/zoom)*(on/1000)"
    else:
        y_expression = "ih/2-(ih/zoom/2)"

    video_filter = (
        "scale=1440:810:force_original_aspect_ratio=increase,"
        "crop=1440:810,"
        "zoompan="
        "z='min(zoom+0.00035,1.10)':"
        f"x='{x_expression}':"
        f"y='{y_expression}':"
        f"d={total_frames}:"
        f"s={WIDTH}x{HEIGHT}:"
        f"fps={FPS},"
        f"fade=t=in:st=0:d={fade_duration},"
        f"fade=t=out:st={fade_out_start}:d={fade_duration},"
        "format=yuv420p"
    )

    audio_filter = (
        f"apad=pad_dur={SCENE_TAIL_SECONDS},"
        f"atrim=duration={total_duration}"
    )

    command = [
        "ffmpeg",
        "-y",

        "-loop", "1",
        "-framerate", str(FPS),
        "-i", str(image_path),

        "-i", str(audio_path),

        "-vf", video_filter,
        "-af", audio_filter,

        "-t", str(total_duration),

        "-r", str(FPS),

        "-c:v", "libx264",
        "-preset", VIDEO_PRESET,
        "-crf", VIDEO_CRF,

        "-c:a", "aac",
        "-b:a", AUDIO_BITRATE,

        "-pix_fmt", "yuv420p",

        "-shortest",
        "-movflags", "+faststart",

        str(output_path)
    ]

    run_command(command)


# ============================================================
# CONCATENATE SCENES
# ============================================================

def create_concat_file(segment_paths):
    with open(CONCAT_FILE, "w", encoding="utf-8") as file:
        for segment in segment_paths:
            escaped = str(segment.resolve()).replace(
                "'",
                "'\\''"
            )

            file.write(f"file '{escaped}'\n")


def combine_video():
    print("Combining all scene segments...", flush=True)

    run_command([
        "ffmpeg",
        "-y",

        "-f", "concat",
        "-safe", "0",
        "-i", str(CONCAT_FILE),

        "-c", "copy",
        "-movflags", "+faststart",

        str(FINAL_VIDEO)
    ])

    if not FINAL_VIDEO.exists():
        raise RuntimeError("Final video was not created.")

    if FINAL_VIDEO.stat().st_size == 0:
        raise RuntimeError("Final video is empty.")


# ============================================================
# CREATE TAMIL SUBTITLES
# PHASE 9 BACKUP FUNCTION - RETAINED
# ============================================================

def create_subtitles(subtitle_entries):
    with open(
        SUBTITLE_FILE,
        "w",
        encoding="utf-8"
    ) as file:

        for number, start, end, narration in subtitle_entries:
            file.write(f"{number}\n")

            file.write(
                f"{srt_timestamp(start)} --> "
                f"{srt_timestamp(end)}\n"
            )

            file.write(narration + "\n\n")


# ============================================================
# MAIN PRODUCTION
# ============================================================

async def main():

    print("=" * 65)
    print("TAMIL CINEMATIC VIDEO PRODUCTION")
    print("=" * 65)

    story, all_scenes = load_story()

    story_fingerprint = calculate_story_fingerprint(story)

    # Select scenes only after validating the complete story.
    if SCENE_LIMIT > 0:
        scenes = all_scenes[:SCENE_LIMIT]
    else:
        scenes = all_scenes

    print(f"Story: {story.get('title', 'Tamil Story')}")
    print(f"Total story scenes: {len(all_scenes)}")
    print(f"Scenes selected for this run: {len(scenes)}")
    print(f"Story fingerprint: {story_fingerprint[:16]}")

    if IS_SAMPLE:
        print("MODE: SAMPLE TEST")
    else:
        print("MODE: FULL PRODUCTION")

    # Validate images belonging only to the current story.
    image_lookup = load_image_manifest(
        all_scenes,
        story_fingerprint,
    )

    print(f"Verified scene images: {len(image_lookup)}")
    print(f"Voice: {VOICE}")
    print(f"Output video: {FINAL_VIDEO}")
    print("")

    concat_paths = []
    subtitle_entries = []

    timeline = 0.0

    for index, scene in enumerate(scenes, start=1):

        scene_number = int(
            scene.get("scene_number", index)
        )

        scene_title = scene.get(
            "scene_title",
            f"Scene {scene_number}"
        )

        narration = scene.get(
            "narration_tamil",
            ""
        ).strip()

        if not narration:
            raise RuntimeError(
                f"Scene {scene_number} has no Tamil narration."
            )

        image_info = image_lookup[scene_number]
        image_path = image_info["path"]

        audio_path = (
            AUDIO_DIR / f"scene_{scene_number:02}.mp3"
        )

        video_path = (
            VIDEO_DIR / f"scene_{scene_number:02}.mp4"
        )

        print("-" * 65)

        print(
            f"Processing scene {index}/{len(scenes)}: "
            f"{scene_title}"
        )

        print(f"Image: {image_path.name}")
        print(f"Image source: {image_info['source']}")

        # Generate Tamil narration.
        print("Generating Tamil narration...")

        await generate_narration(
            narration,
            audio_path
        )

        audio_duration = get_audio_duration(audio_path)

        if audio_duration <= 0:
            raise RuntimeError(
                f"Invalid narration duration in scene {scene_number}."
            )

        print(
            f"Narration duration: {audio_duration:.2f} seconds"
        )

        # Create cinematic moving image segment.
        print("Creating cinematic moving scene...")

        create_video_segment(
            image_path=image_path,
            audio_path=audio_path,
            output_path=video_path,
            audio_duration=audio_duration,
            scene_index=index
        )

        concat_paths.append(video_path)

        subtitle_entries.append(
            (
                scene_number,
                timeline,
                timeline + audio_duration,
                narration
            )
        )

        timeline += audio_duration + SCENE_TAIL_SECONDS

    # --------------------------------------------------------
    # Combine selected scenes
    # --------------------------------------------------------

    create_concat_file(concat_paths)
    combine_video()

    # --------------------------------------------------------
    # Generate Phase 9 subtitle backup
    # --------------------------------------------------------

    create_subtitles(subtitle_entries)

    # --------------------------------------------------------
    # Final report and duration validation
    # --------------------------------------------------------

    final_duration = get_audio_duration(FINAL_VIDEO)

    print("")
    print("=" * 65)
    print("CINEMATIC VIDEO PRODUCTION COMPLETE")
    print("=" * 65)

    print(f"Title: {story.get('title', '')}")
    print(f"Scenes processed: {len(scenes)}")
    print(f"Final duration: {final_duration / 60:.2f} minutes")

    print(
        f"Video size: "
        f"{FINAL_VIDEO.stat().st_size / (1024 * 1024):.2f} MB"
    )

    print(f"Video: {FINAL_VIDEO}")
    print(f"Subtitles: {SUBTITLE_FILE}")

    print("")
    print("Visual treatment:")
    print("- AI-generated scene images")
    print("- Slow cinematic zoom")
    print("- Alternating horizontal camera movement")
    print("- Scene fade-in and fade-out")
    print("- Tamil narration")
    print("- Phase 9 subtitle backup retained")

    if IS_SAMPLE:
        print(
            "Duration check: SAMPLE RUN - "
            "full episode duration validation skipped."
        )

    elif MIN_VIDEO_DURATION <= final_duration <= MAX_VIDEO_DURATION:
        print(
            "Duration check: PASSED "
            "(2-3 minutes)."
        )

    else:
        raise RuntimeError(
            f"Full episode duration is {final_duration:.1f} seconds. "
            f"Expected {MIN_VIDEO_DURATION}-{MAX_VIDEO_DURATION} "
            "seconds (2-3 minutes). Review narration length."
        )

    print("=" * 65)


if __name__ == "__main__":
    asyncio.run(main())
