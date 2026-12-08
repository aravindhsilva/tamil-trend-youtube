
import asyncio
import json
import math
import subprocess
from pathlib import Path

import edge_tts
from PIL import Image, ImageDraw


# --------------------------------------------------
# Configuration
# --------------------------------------------------

ROOT = Path(__file__).resolve().parents[1]

STORY_FILE = ROOT / "output" / "story" / "story.json"
OUTPUT_DIR = ROOT / "output" / "phase9"

IMAGE_DIR = OUTPUT_DIR / "images"
AUDIO_DIR = OUTPUT_DIR / "audio"
VIDEO_DIR = OUTPUT_DIR / "segments"

FINAL_VIDEO = OUTPUT_DIR / "tamil_fantasy_movie.mp4"
SUBTITLE_FILE = OUTPUT_DIR / "tamil_subtitles.srt"

WIDTH = 1280
HEIGHT = 720
FPS = 12

VOICE = "ta-IN-PallaviNeural"

for folder in [IMAGE_DIR, AUDIO_DIR, VIDEO_DIR]:
    folder.mkdir(parents=True, exist_ok=True)


# --------------------------------------------------
# Utility
# --------------------------------------------------

def run_command(command):
    subprocess.run(
        command,
        check=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True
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
        f"{hours:02}:{minutes:02}:"
        f"{secs:02},{milliseconds:03}"
    )


# --------------------------------------------------
# Original illustrated scene backgrounds
# --------------------------------------------------

def create_scene_image(scene, index):

    prompt = scene.get("visual_prompt_english", "").lower()

    image = Image.new(
        "RGB",
        (WIDTH, HEIGHT),
        (12, 17, 35)
    )

    pixels = image.load()

    # Atmospheric night-sky gradient.
    for y in range(HEIGHT):
        ratio = y / HEIGHT

        red = int(13 + ratio * 24)
        green = int(20 + ratio * 18)
        blue = int(48 + ratio * 12)

        for x in range(WIDTH):
            pixels[x, y] = (red, green, blue)

    draw = ImageDraw.Draw(image, "RGBA")

    # Stars.
    for i in range(90):
        x = (i * 137 + index * 53) % WIDTH
        y = (i * 71 + index * 29) % 390

        radius = 1 if i % 4 else 2

        draw.ellipse(
            (x, y, x + radius * 2, y + radius * 2),
            fill=(235, 232, 210, 180)
        )

    # Moon.
    draw.ellipse(
        (960, 70, 1080, 190),
        fill=(245, 226, 175, 220)
    )

    # Distant mountains.
    draw.polygon(
        [
            (0, 470),
            (220, 260),
            (420, 470),
            (650, 280),
            (900, 480),
            (1100, 300),
            (1280, 460),
            (1280, 720),
            (0, 720)
        ],
        fill=(35, 43, 66, 255)
    )

    # Ground.
    draw.rectangle(
        (0, 520, WIDTH, HEIGHT),
        fill=(18, 35, 32, 255)
    )

    # Scene-specific visual elements.
    if any(word in prompt for word in [
        "temple", "mandir", "shrine"
    ]):
        # Temple tower silhouette.
        draw.rectangle(
            (500, 410, 780, 620),
            fill=(23, 27, 35, 255)
        )

        draw.polygon(
            [
                (470, 410),
                (810, 410),
                (760, 350),
                (720, 300),
                (680, 220),
                (640, 300),
                (600, 350),
                (470, 410)
            ],
            fill=(23, 27, 35, 255)
        )

        for y in range(440, 590, 45):
            draw.rectangle(
                (590, y, 690, y + 8),
                fill=(220, 160, 70, 180)
            )

    elif any(word in prompt for word in [
        "forest", "tree", "jungle", "village"
    ]):
        for x in range(80, 1200, 170):
            draw.rectangle(
                (x + 35, 390, x + 55, 600),
                fill=(29, 28, 25, 255)
            )

            draw.ellipse(
                (x - 30, 300, x + 120, 470),
                fill=(16, 48, 39, 255)
            )

    elif any(word in prompt for word in [
        "cave", "door", "chamber", "palace", "castle"
    ]):
        # Mysterious stone doorway.
        draw.rectangle(
            (450, 340, 830, 650),
            fill=(25, 24, 34, 255)
        )

        draw.arc(
            (450, 250, 830, 480),
            180,
            360,
            fill=(130, 110, 85, 255),
            width=24
        )

        draw.rectangle(
            (500, 370, 780, 650),
            fill=(8, 12, 25, 255)
        )

        draw.ellipse(
            (600, 430, 680, 510),
            fill=(245, 160, 55, 100)
        )

    else:
        # Generic mysterious cinematic light.
        draw.ellipse(
            (520, 300, 760, 540),
            fill=(230, 155, 65, 45)
        )

    # Atmospheric foreground.
    draw.rectangle(
        (0, 650, WIDTH, HEIGHT),
        fill=(10, 20, 22, 180)
    )

    output = IMAGE_DIR / f"scene_{index:02}.jpg"

    image.save(
        output,
        quality=90,
        optimize=True
    )

    return output


# --------------------------------------------------
# Tamil narration generation
# --------------------------------------------------

async def generate_narration(text, output_path):

    communicate = edge_tts.Communicate(
        text=text,
        voice=VOICE,
        rate="+0%",
        pitch="+0Hz"
    )

    await communicate.save(str(output_path))


# --------------------------------------------------
# Create an individual moving scene video
# --------------------------------------------------

def create_video_segment(image_path, audio_path, output_path, duration):

    total_duration = duration + 0.5

    command = [
        "ffmpeg",
        "-y",
        "-loop", "1",
        "-framerate", str(FPS),
        "-i", str(image_path),
        "-i", str(audio_path),

        "-vf",
        (
            "scale=1280:720:force_original_aspect_ratio=increase,"
            "crop=1280:720,"
            "zoompan="
            "z='min(zoom+0.0005,1.08)':"
            "x='iw/2-(iw/zoom/2)':"
            "y='ih/2-(ih/zoom/2)':"
            "d=1:s=1280x720:fps=12,"
            "format=yuv420p"
        ),

        "-t", str(total_duration),
        "-r", str(FPS),
        "-c:v", "libx264",
        "-preset", "ultrafast",
        "-crf", "24",
        "-c:a", "aac",
        "-b:a", "128k",
        "-shortest",
        "-movflags", "+faststart",
        str(output_path)
    ]

    run_command(command)


# --------------------------------------------------
# Main production
# --------------------------------------------------

async def main():

    if not STORY_FILE.exists():
        raise FileNotFoundError(
            f"Phase 8 story file not found: {STORY_FILE}"
        )

    with open(STORY_FILE, "r", encoding="utf-8") as file:
        story = json.load(file)

    scenes = story.get("scenes", [])

    if len(scenes) != 20:
        raise RuntimeError(
            f"Expected 20 scenes, found {len(scenes)}"
        )

    print(f"Producing: {story.get('title', 'Tamil Story')}")
    print(f"Total scenes: {len(scenes)}")

    concat_file = OUTPUT_DIR / "segments.txt"

    subtitle_entries = []
    segment_paths = []

    timeline = 0.0

    for index, scene in enumerate(scenes, start=1):

        narration = scene.get("narration_tamil", "").strip()

        if not narration:
            raise RuntimeError(
                f"Scene {index} has no Tamil narration."
            )

        print(
            f"Processing scene {index}/{len(scenes)}: "
            f"{scene.get('scene_title', '')}"
        )

        image_path = create_scene_image(scene, index)

        audio_path = AUDIO_DIR / f"scene_{index:02}.mp3"

        video_path = VIDEO_DIR / f"scene_{index:02}.mp4"

        await generate_narration(
            narration,
            audio_path
        )

        audio_duration = get_audio_duration(audio_path)

        create_video_segment(
            image_path,
            audio_path,
            video_path,
            audio_duration
        )

        segment_paths.append(video_path)

        subtitle_start = timeline
        subtitle_end = timeline + audio_duration

        subtitle_entries.append(
            (
                index,
                subtitle_start,
                subtitle_end,
                narration
            )
        )

        timeline += audio_duration + 0.5

    # Create FFmpeg concat list.
    with open(concat_file, "w", encoding="utf-8") as file:
        for segment in segment_paths:
            escaped = str(segment).replace("'", "'\\''")

            file.write(
                f"file '{escaped}'\n"
            )

    print("Combining all 20 scenes...")

    run_command([
        "ffmpeg",
        "-y",
        "-f", "concat",
        "-safe", "0",
        "-i", str(concat_file),
        "-c", "copy",
        "-movflags", "+faststart",
        str(FINAL_VIDEO)
    ])

    # Create Tamil subtitle file.
    with open(SUBTITLE_FILE, "w", encoding="utf-8") as file:

        for number, start, end, narration in subtitle_entries:

            file.write(f"{number}\n")

            file.write(
                f"{srt_timestamp(start)} --> "
                f"{srt_timestamp(end)}\n"
            )

            file.write(narration + "\n\n")

    final_duration = get_audio_duration(FINAL_VIDEO)

    print("----------------------------------")
    print("PHASE 9 VIDEO PRODUCTION COMPLETE")
    print("----------------------------------")
    print(f"Title: {story.get('title', '')}")
    print(f"Scenes: {len(scenes)}")
    print(f"Duration: {final_duration / 60:.2f} minutes")
    print(f"Video: {FINAL_VIDEO}")
    print(f"Subtitles: {SUBTITLE_FILE}")

    if final_duration < 300:
        print(
            "WARNING: Video is shorter than 5 minutes. "
            "Review narration length before publishing."
        )

    if final_duration > 600:
        print(
            "WARNING: Video is longer than 10 minutes. "
            "Review narration length before publishing."
        )


if __name__ == "__main__":
    asyncio.run(main())
