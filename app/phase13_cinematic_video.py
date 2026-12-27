
import asyncio
import os
import sys
import time
import json
import base64
import subprocess
import tempfile
import platform
from pathlib import Path

import requests

# Use Phase 9's proven story, narration and FFmpeg functions.
# Production subtitles are generated and burned into the final MP4.
os.environ.setdefault("SCENE_LIMIT", "2")

import phase9_video as p9
import cinematic_effects as ce

ROOT = Path(__file__).resolve().parents[1]

OUTPUT_DIR = ROOT / "output" / "phase13"
AUDIO_DIR = OUTPUT_DIR / "audio"
VIDEO_DIR = OUTPUT_DIR / "segments"
AI_DIR = OUTPUT_DIR / "ai_scenes"

FINAL_VIDEO = OUTPUT_DIR / "tamil_cinematic_test.mp4"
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
AGNES_REQUEST_TIMEOUT = 30

WIDTH = p9.WIDTH
HEIGHT = p9.HEIGHT
FPS = p9.FPS

EXPECTED_SCENES = 12
MIN_PRODUCTION_DURATION = 120
MAX_PRODUCTION_DURATION = 180

REQUIRED_SUBTITLE_FONT = "Noto Sans Tamil"


def log(message):
    print(message, flush=True)


def validate_final_video(video_path, scene_count):
    """Validate duration, video/audio streams and burned-in subtitles."""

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

    # Subtitles are burned into the video image, not stored as a stream.
    if "subtitle" in stream_types:
        raise RuntimeError(
            "Unexpected separate subtitle stream detected."
        )

    log(f"Final video duration: {duration:.2f} seconds")
    log("Video stream: verified")
    log("Audio stream: verified")
    log("Separate subtitle stream: none")
    log("Tamil subtitles: burned into video")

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
    log("PHASE 13 - HYBRID CINEMATIC VIDEO WITH TAMIL SUBTITLES")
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

    story_fingerprint = p9.calculate_story_fingerprint(story)

    image_lookup = p9.load_image_manifest(
        all_scenes,
        story_fingerprint,
    )

    characters = story.get("characters", [])

    log(f"Story: {story.get('title', 'Tamil Fantasy')}")
    log(f"Scenes selected: {len(scenes)}")
    log(f"AI service configured: {'Yes' if API_KEY else 'No'}")
    log("Agnes policy: One attempt, immediate FFmpeg fallback on failure")
    log("Subtitles: ENABLED - Noto Sans Tamil")
    log("Tamil narration: ENABLED")
    log("YouTube upload: DISABLED")
    log("")

    concat_paths = []
    subtitle_entries = []
    timeline = 0.0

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

        subtitle_entries.append((
            scene_number,
            timeline,
            timeline + audio_duration,
            narration,
        ))

        timeline += audio_duration + p9.SCENE_TAIL_SECONDS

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
    log("Generating Tamil subtitle SRT...")

    verify_tamil_font()
    p9.create_subtitles(subtitle_entries)
    repair_subtitle_text(SUBTITLE_FILE)

    if not SUBTITLE_FILE.is_file() or SUBTITLE_FILE.stat().st_size == 0:
        raise RuntimeError("Subtitle SRT was not generated correctly.")

    log(f"Subtitle SRT created: {SUBTITLE_FILE}")

    original_final_video = p9.FINAL_VIDEO

    try:
        with tempfile.TemporaryDirectory(
            prefix="maayathirai_production_source_",
            dir=OUTPUT_DIR,
        ) as temp_dir:

            source_video = Path(temp_dir) / "source.mp4"

            log("Combining scene videos into temporary source MP4...")

            p9.create_concat_file(concat_paths)
            p9.FINAL_VIDEO = source_video
            p9.combine_video()

            if not source_video.is_file() or source_video.stat().st_size < 10000:
                raise RuntimeError(
                    "Temporary source video was not created correctly."
                )

            log("Burning approved Tamil subtitles into final MP4...")

            burn_subtitles_into_video(
                input_video=source_video,
                subtitle_file=SUBTITLE_FILE,
                output_video=FINAL_VIDEO,
            )

    finally:
        p9.FINAL_VIDEO = original_final_video

    validate_final_video(FINAL_VIDEO, len(scenes))

    log("")
    log("=" * 65)
    log("PHASE 13 VIDEO COMPLETE")
    log("=" * 65)
    log(f"Story: {story.get('title', '')}")
    log(f"Scenes: {len(scenes)}")
    log(f"Video: {FINAL_VIDEO}")
    log(f"Subtitles: {SUBTITLE_FILE}")
    log("Tamil narration: ENABLED")
    log("YouTube upload: NOT PERFORMED")


def verify_tamil_font():
    """Require the exact Noto Sans Tamil font."""

    if platform.system() == "Windows":
        import winreg

        font_key_paths = [
            (
                winreg.HKEY_LOCAL_MACHINE,
                r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\Fonts",
            ),
            (
                winreg.HKEY_CURRENT_USER,
                r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\Fonts",
            ),
        ]

        found = False

        for hive, key_path in font_key_paths:
            try:
                with winreg.OpenKey(hive, key_path) as key:
                    index = 0

                    while True:
                        try:
                            name, value, _ = winreg.EnumValue(key, index)
                            index += 1

                            if REQUIRED_SUBTITLE_FONT.lower() in name.lower():
                                found = True
                                break

                        except OSError:
                            break

            except FileNotFoundError:
                continue

            if found:
                break

        if not found:
            raise RuntimeError(
                f"Required font not installed: {REQUIRED_SUBTITLE_FONT}"
            )

    else:
        try:
            listed = subprocess.run(
                ["fc-list", ":", "family"],
                check=True,
                capture_output=True,
                text=True,
            ).stdout

            matched = subprocess.run(
                [
                    "fc-match",
                    "--format=%{family}",
                    REQUIRED_SUBTITLE_FONT,
                ],
                check=True,
                capture_output=True,
                text=True,
            ).stdout.strip()

        except (OSError, subprocess.SubprocessError) as exc:
            raise RuntimeError(
                f"Tamil font verification failed: {exc}"
            ) from exc

        families = {
            name.strip()
            for line in listed.splitlines()
            for name in line.split(",")
        }

        matched_families = {
            name.strip() for name in matched.split(",")
        }

        if (
            REQUIRED_SUBTITLE_FONT not in families
            or REQUIRED_SUBTITLE_FONT not in matched_families
        ):
            raise RuntimeError(
                f"Required font unavailable: {REQUIRED_SUBTITLE_FONT}. "
                f"fc-match returned: {matched}"
            )

    log(f"Tamil font verified: {REQUIRED_SUBTITLE_FONT}")


def repair_subtitle_text(subtitle_file):
    """Repair the previously identified corrupted Tamil word."""

    target = Path(subtitle_file)

    if not target.is_file():
        raise RuntimeError("Subtitle SRT file is missing.")

    content = target.read_text(encoding="utf-8-sig")

    content = content.replace(
        "விசி\ufffd\ufffd்திரமான",
        "விசித்திரமான",
    )

    if "\ufffd" in content:
        log("WARNING: Replacement characters remain in the SRT.")

    target.write_text(
        content,
        encoding="utf-8",
        newline="\n",
    )


def burn_subtitles_into_video(input_video, subtitle_file, output_video):
    """Burn subtitles into a separate output without overwriting existing files."""

    source = Path(input_video)
    srt = Path(subtitle_file)
    destination = Path(output_video)

    if not source.is_file() or source.stat().st_size < 10000:
        raise RuntimeError("Source video is missing or invalid.")

    if not srt.is_file():
        raise RuntimeError("Subtitle SRT is missing.")

    if source.resolve() == destination.resolve():
        raise RuntimeError("Refusing to overwrite the source video.")

    if destination.exists():
        raise RuntimeError(
            f"Refusing to overwrite existing video: {destination}"
        )

    verify_tamil_font()

    fd, temp_video_name = tempfile.mkstemp(
        suffix=".mp4",
        prefix="maayathirai_subtitle_",
        dir=destination.parent,
    )
    os.close(fd)

    temp_video = Path(temp_video_name)

    try:
        with tempfile.TemporaryDirectory(
            prefix="maayathirai_ass_",
            dir=destination.parent,
        ) as temp_dir:

            temp_ass = Path(temp_dir) / "subtitles.ass"

            p9.run_command([
                "ffmpeg", "-y",
                "-i", str(srt),
                str(temp_ass),
            ])

            if not temp_ass.is_file():
                raise RuntimeError("FFmpeg did not create the ASS file.")

            lines = temp_ass.read_text(
                encoding="utf-8"
            ).splitlines()

            updated_lines = []
            style_updated = False

            for line in lines:
                if line.startswith("Style: Default,"):
                    parts = line.split(",")

                    if len(parts) < 23:
                        raise RuntimeError(
                            "Unexpected ASS subtitle style format."
                        )

                    parts[1] = REQUIRED_SUBTITLE_FONT
                    parts[16] = "1"
                    parts[17] = "0"
                    parts[18] = "2"

                    line = ",".join(parts)
                    style_updated = True

                updated_lines.append(line)

            if not style_updated:
                raise RuntimeError(
                    "Could not apply the Tamil subtitle style."
                )

            temp_ass.write_text(
                "\n".join(updated_lines) + "\n",
                encoding="utf-8",
                newline="\n",
            )

            ass_path = temp_ass.resolve().as_posix().replace(
                ":", r"\:"
            )

            # Windows: use the per-user Fonts directory.
            # Ubuntu: locate the actual installed font with Fontconfig.
            if os.name == "nt":
                fonts_dir = (
                    Path.home()
                    / "AppData"
                    / "Local"
                    / "Microsoft"
                    / "Windows"
                    / "Fonts"
                )
            else:
                font_file = subprocess.run(
                    [
                        "fc-match",
                        "--format=%{file}",
                        REQUIRED_SUBTITLE_FONT,
                    ],
                    check=True,
                    capture_output=True,
                    text=True,
                ).stdout.strip()

                if not font_file or not Path(font_file).is_file():
                    raise RuntimeError(
                        "Noto Sans Tamil font file not found."
                    )

                fonts_dir = Path(font_file).parent

            fonts_dir = (
                fonts_dir.resolve()
                .as_posix()
                .replace(":", r"\:")
            )

            subtitle_filter = (
                f"ass=filename='{ass_path}':"
                f"fontsdir='{fonts_dir}':"
                "shaping=complex"
            )

            p9.run_command([
                "ffmpeg", "-y",
                "-i", str(source),
                "-vf", subtitle_filter,
                "-c:v", "libx264",
                "-preset", p9.VIDEO_PRESET,
                "-crf", str(p9.VIDEO_CRF),
                "-pix_fmt", "yuv420p",
                "-c:a", "copy",
                "-movflags", "+faststart",
                str(temp_video),
            ])

        if not temp_video.is_file() or temp_video.stat().st_size < 10000:
            raise RuntimeError("Subtitle-rendered MP4 is invalid.")

        if destination.exists():
            raise RuntimeError(
                f"Destination appeared during rendering: {destination}"
            )

        # Atomic no-overwrite creation on the same filesystem.
        os.link(temp_video, destination)
        temp_video.unlink()

        log(f"Subtitle video created: {destination}")

    finally:
        temp_video.unlink(missing_ok=True)


def run_subtitle_only_test():
    """Create a separate subtitle test using existing scene media only."""

    log("=" * 65)
    log("PHASE 13 - SUBTITLE-ONLY TEST")
    log("=" * 65)

    test_video = OUTPUT_DIR / "maayathirai_subtitle_test.mp4"
    test_srt = OUTPUT_DIR / "maayathirai_subtitle_test.srt"

    if test_video.exists():
        raise RuntimeError(f"Test video already exists: {test_video}")

    if test_srt.exists():
        raise RuntimeError(f"Test SRT already exists: {test_srt}")

    story, all_scenes = p9.load_story()

    scene_limit = int(os.environ.get("SCENE_LIMIT", "2"))

    if scene_limit < 1 or scene_limit > len(all_scenes):
        raise RuntimeError("Invalid SCENE_LIMIT.")

    scenes = all_scenes[:scene_limit]

    scene_assets = []
    missing_files = []

    for index, scene in enumerate(scenes, start=1):
        number = int(scene.get("scene_number", index))
        narration = scene.get("narration_tamil", "").strip()

        if not narration:
            raise RuntimeError(
                f"Missing narration for scene {number}."
            )

        audio = AUDIO_DIR / f"scene_{number:02d}.mp3"
        video = VIDEO_DIR / f"scene_{number:02d}.mp4"

        if not audio.is_file() or audio.stat().st_size == 0:
            missing_files.append(str(audio))

        if not video.is_file() or video.stat().st_size < 10000:
            missing_files.append(str(video))

        scene_assets.append((number, narration, audio, video))

    if missing_files:
        raise FileNotFoundError(
            "Existing scene assets are missing:\n"
            + "\n".join(missing_files)
        )

    verify_tamil_font()

    concat_paths = []
    subtitle_entries = []
    timeline = 0.0

    for number, narration, audio, video in scene_assets:
        duration = p9.get_audio_duration(audio)

        if duration <= 0:
            raise RuntimeError(
                f"Invalid existing audio duration: {audio}"
            )

        concat_paths.append(video)

        subtitle_entries.append((
            number,
            timeline,
            timeline + duration,
            narration,
        ))

        timeline += duration + p9.SCENE_TAIL_SECONDS

    original_concat = p9.CONCAT_FILE
    original_final = p9.FINAL_VIDEO
    original_subtitle = p9.SUBTITLE_FILE

    try:
        with tempfile.TemporaryDirectory(
            prefix="maayathirai_subtitle_test_",
            dir=OUTPUT_DIR,
        ) as temp_dir:

            temp_dir = Path(temp_dir)

            p9.CONCAT_FILE = temp_dir / "segments.txt"
            p9.FINAL_VIDEO = temp_dir / "source.mp4"
            p9.SUBTITLE_FILE = test_srt

            log("Generating SRT from existing narration timings...")
            p9.create_subtitles(subtitle_entries)
            repair_subtitle_text(test_srt)

            log("Combining existing scene videos...")
            p9.create_concat_file(concat_paths)
            p9.combine_video()

            log("Burning Tamil subtitles into separate test MP4...")

            burn_subtitles_into_video(
                input_video=p9.FINAL_VIDEO,
                subtitle_file=test_srt,
                output_video=test_video,
            )

    finally:
        p9.CONCAT_FILE = original_concat
        p9.FINAL_VIDEO = original_final
        p9.SUBTITLE_FILE = original_subtitle

    validate_final_video(test_video, len(scenes))

    log("=" * 65)
    log("SUBTITLE-ONLY TEST COMPLETE")
    log(f"Test video: {test_video}")
    log(f"Test SRT: {test_srt}")
    log("Existing production files: UNTOUCHED")
    log("YouTube upload: NOT PERFORMED")


if __name__ == "__main__":
    run_subtitle_only_test()
