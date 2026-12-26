
import json
import os
import sys
import subprocess
from pathlib import Path

from PIL import Image, UnidentifiedImageError

import youtube_upload as uploader


# ============================================================
# CONFIGURATION
# ============================================================

EXPECTED_SCENES = 12

MIN_VIDEO_SECONDS = 120
MAX_VIDEO_SECONDS = 180

MIN_VIDEO_SIZE = 10000

DEFAULT_VIDEO_PATH = Path(
    "output/daily/maayathirai_daily.mp4"
)

DEFAULT_THUMBNAIL_PATH = Path(
    "output/daily/maayathirai_thumbnail.jpg"
)

THUMBNAIL_WIDTH = 1280
THUMBNAIL_HEIGHT = 720


# ============================================================
# STORY AND HISTORY
# ============================================================

def get_story_and_history():
    story = uploader.load_story()

    if len(story.get("scenes", [])) != EXPECTED_SCENES:
        raise RuntimeError(
            f"Expected exactly {EXPECTED_SCENES} scenes."
        )

    fingerprint = uploader.calculate_story_fingerprint(story)
    history = uploader.load_history()

    return story, fingerprint, history


def get_video_path():
    return Path(
        os.getenv(
            "YOUTUBE_VIDEO_PATH",
            str(DEFAULT_VIDEO_PATH),
        )
    )


def get_thumbnail_path():
    return Path(
        os.getenv(
            "YOUTUBE_THUMBNAIL_PATH",
            str(DEFAULT_THUMBNAIL_PATH),
        )
    )


# ============================================================
# PRODUCTION FILE VALIDATION
# ============================================================

def validate_video(video_path):
    if not video_path.is_file():
        raise FileNotFoundError(
            f"Video not found: {video_path}"
        )

    size = video_path.stat().st_size

    if size < MIN_VIDEO_SIZE:
        raise RuntimeError(
            f"Video is unexpectedly small: {size} bytes."
        )

    print("Checking MP4 with FFprobe...")

    command = [
        "ffprobe",
        "-v", "error",
        "-show_entries",
        "format=duration",
        "-show_entries",
        "stream=codec_type",
        "-of", "json",
        str(video_path),
    ]

    try:
        result = subprocess.run(
            command,
            capture_output=True,
            text=True,
            check=True,
            timeout=60,
        )

        metadata = json.loads(result.stdout)

    except (
        subprocess.SubprocessError,
        json.JSONDecodeError,
    ) as exc:
        raise RuntimeError(
            f"Unable to inspect MP4 with FFprobe: {exc}"
        ) from exc

    try:
        duration = float(
            metadata["format"]["duration"]
        )

    except (
        KeyError,
        TypeError,
        ValueError,
    ) as exc:
        raise RuntimeError(
            "Could not determine video duration."
        ) from exc

    streams = metadata.get("streams", [])

    stream_types = [
        stream.get("codec_type")
        for stream in streams
    ]

    # Require both video and audio streams.
    if "video" not in stream_types:
        raise RuntimeError(
            "Final MP4 has no video stream. Upload blocked."
        )

    if "audio" not in stream_types:
        raise RuntimeError(
            "Final MP4 has no audio stream. Upload blocked."
        )

    # Reject separate subtitle streams.
    if "subtitle" in stream_types:
        raise RuntimeError(
            "Subtitle streams detected in the MP4. "
            "Subtitle-free production is required."
        )

    # Enforce approved production duration.
    if not MIN_VIDEO_SECONDS <= duration <= MAX_VIDEO_SECONDS:
        raise RuntimeError(
            f"Video duration is {duration:.2f} seconds. "
            f"Expected {MIN_VIDEO_SECONDS}–"
            f"{MAX_VIDEO_SECONDS} seconds."
        )

    print("VIDEO VALIDATION SUCCESSFUL")
    print(f"Duration: {duration:.2f} seconds")
    print(f"Size: {size:,} bytes")
    print("Video stream: Verified")
    print("Audio stream: Verified")
    print("Subtitle streams: None")

    return duration


def validate_thumbnail(thumbnail_path):
    if not thumbnail_path.is_file():
        raise FileNotFoundError(
            f"Thumbnail not found: {thumbnail_path}"
        )

    try:
        with Image.open(thumbnail_path) as image:
            if image.format != "JPEG":
                raise RuntimeError(
                    "Thumbnail must be a JPEG image."
                )

            image.verify()

        with Image.open(thumbnail_path) as image:
            if image.size != (
                THUMBNAIL_WIDTH,
                THUMBNAIL_HEIGHT,
            ):
                raise RuntimeError(
                    "Thumbnail must be exactly "
                    f"{THUMBNAIL_WIDTH}x{THUMBNAIL_HEIGHT}. "
                    f"Found: {image.size}"
                )

    except (
        UnidentifiedImageError,
        OSError,
    ) as exc:
        raise RuntimeError(
            "Thumbnail is invalid or corrupted."
        ) from exc

    print("THUMBNAIL VALIDATION SUCCESSFUL")
    print("Dimensions: 1280x720")
    print("Format: JPEG")


def validate_production_files():
    video_path = get_video_path()
    thumbnail_path = get_thumbnail_path()

    print("=" * 64)
    print("MAAYATHIRAI PRODUCTION FILE VALIDATION")
    print("=" * 64)

    validate_video(video_path)
    validate_thumbnail(thumbnail_path)

    print("=" * 64)
    print("ALL PRODUCTION FILES VALIDATED")
    print("=" * 64)

    return video_path, thumbnail_path


# ============================================================
# RESERVATION
# ============================================================

def reserve():
    story, fingerprint, history = get_story_and_history()

    pending = [
        entry for entry in history
        if entry.get("status") == "pending"
    ]

    if pending:
        raise RuntimeError(
            "An earlier upload is pending. "
            "Manual reconciliation is required before continuing."
        )

    uploader.check_duplicate(fingerprint, history)

    privacy = os.getenv(
        "YOUTUBE_PRIVACY",
        "public",
    ).lower()

    if privacy not in {
        "private",
        "unlisted",
        "public",
    }:
        raise ValueError(
            "Invalid YouTube privacy setting."
        )

    entry = {
        "story_fingerprint": fingerprint,
        "story_title": story["title"],
        "video_id": None,
        "status": "pending",
        "privacy": privacy,
    }

    history.append(entry)
    uploader.save_history(history)

    print("=" * 64)
    print("RESERVATION SAVED")
    print("=" * 64)
    print("Story:", story["title"])
    print("Scenes:", len(story["scenes"]))
    print("Fingerprint:", fingerprint)
    print("Privacy:", privacy.upper())
    print("No YouTube upload was performed.")


# ============================================================
# PUBLISH RESERVED STORY
# ============================================================

def publish_reserved():
    # Validate all files before authentication or upload.
    video_path, thumbnail_path = validate_production_files()

    story, fingerprint, history = get_story_and_history()

    matches = [
        entry for entry in history
        if entry.get("story_fingerprint") == fingerprint
    ]

    if len(matches) != 1:
        raise RuntimeError(
            "Expected exactly one reservation for this story. "
            "Upload blocked."
        )

    entry = matches[0]

    if entry.get("status") != "pending":
        raise RuntimeError(
            "Reservation is not pending. Upload blocked."
        )

    if entry.get("video_id"):
        raise RuntimeError(
            "Reservation already contains a video ID. "
            "Upload blocked."
        )

    other_pending = [
        item for item in history
        if item.get("status") == "pending"
        and item is not entry
    ]

    if other_pending:
        raise RuntimeError(
            "Another pending reservation exists. "
            "Upload blocked."
        )

    privacy = entry.get("privacy")

    if privacy != "public":
        raise RuntimeError(
            "Daily publishing requires an explicitly "
            "public reservation."
        )

    configured_privacy = os.getenv(
        "YOUTUBE_PRIVACY",
        "public",
    ).lower()

    if configured_privacy != privacy:
        raise RuntimeError(
            "Privacy setting does not match reservation."
        )

    print("=" * 64)
    print("MAAYATHIRAI PUBLICATION")
    print("=" * 64)
    print("Story:", story["title"])
    print("Scenes:", len(story["scenes"]))
    print("Privacy:", privacy.upper())
    print("Video:", video_path)
    print("Thumbnail:", thumbnail_path)

    # Authenticate and verify the expected YouTube channel.
    print("Authenticating and verifying channel...")

    youtube = uploader.authenticate()

    title, description, tags = (
        uploader.build_video_metadata(story)
    )

    from googleapiclient.http import MediaFileUpload

    request_body = {
        "snippet": {
            "title": title,
            "description": description,
            "tags": tags,
            "categoryId": "24",
            "defaultLanguage": "ta",
            "defaultAudioLanguage": "ta",
        },
        "status": {
            "privacyStatus": privacy,
            "selfDeclaredMadeForKids": False,
            "containsSyntheticMedia": True,
        },
    }

    media = MediaFileUpload(
        str(video_path),
        mimetype="video/mp4",
        chunksize=8 * 1024 * 1024,
        resumable=True,
    )

    request = youtube.videos().insert(
        part="snippet,status",
        body=request_body,
        media_body=media,
        notifySubscribers=False,
    )

    # Upload video.
    print("Starting YouTube video upload...")

    response = None

    while response is None:
        status, response = request.next_chunk()

        if status:
            print(
                f"Upload progress: "
                f"{int(status.progress() * 100)}%"
            )

    video_id = response.get("id")

    if not video_id:
        raise RuntimeError(
            "YouTube returned no video ID. "
            "Reservation remains pending for manual reconciliation."
        )

    # Immediately save video ID.
    entry["video_id"] = video_id
    entry["status"] = "uploaded"

    uploader.save_history(history)

    video_url = (
        f"https://www.youtube.com/watch?v={video_id}"
    )

    print("=" * 64)
    print("YOUTUBE VIDEO UPLOAD SUCCESSFUL")
    print("=" * 64)
    print("Video ID:", video_id)
    print("Video URL:", video_url)
    print("Privacy:", privacy.upper())
    print("Publishing history updated.")

    # Upload thumbnail to the existing video.
    print("Uploading custom thumbnail...")

    uploader.THUMBNAIL_PATH = thumbnail_path

    thumbnail_uploaded = uploader.upload_thumbnail(
        youtube,
        video_id,
    )

    if thumbnail_uploaded:
        print("CUSTOM THUMBNAIL UPLOAD SUCCESSFUL")
    else:
        print(
            "WARNING: Video uploaded successfully, "
            "but thumbnail upload needs manual attention."
        )
        print(
            "Do not rerun the video upload. "
            "The video ID is already saved in publishing history."
        )

    print("=" * 64)

    if thumbnail_uploaded:
        print("PUBLISHING COMPLETED SUCCESSFULLY")
    else:
        print("VIDEO PUBLISHED; THUMBNAIL NEEDS ATTENTION")

    print("Video URL:", video_url)


# ============================================================
# MAIN
# ============================================================

if __name__ == "__main__":
    try:
        if len(sys.argv) != 2:
            raise ValueError(
                "Usage: python app/youtube_daily_publish.py "
                "reserve|publish-reserved"
            )

        mode = sys.argv[1].strip().lower()

        if mode == "reserve":
            reserve()

        elif mode == "publish-reserved":
            publish_reserved()

        else:
            raise ValueError(
                "Unknown publishing mode."
            )

    except Exception as error:
        print(
            "DAILY PUBLISHING FAILED:",
            str(error),
        )
        sys.exit(1)
