
import hashlib
import json
import os
import sys
from pathlib import Path

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload


# ============================================================
# CONFIGURATION
# ============================================================

EXPECTED_CHANNEL_ID = "UCB2NefdLfgoOWmjB96P2U3A"

EXPECTED_SCENES = 12

VIDEO_PATH = Path("output/phase13/tamil_cinematic_test.mp4")
STORY_PATH = Path("output/story/story.json")
TOKEN_PATH = Path("output/phase13/youtube_oauth_token.json")
THUMBNAIL_PATH = Path("output/phase13/maayathirai_thumbnail.jpg")

HISTORY_PATH = Path("data/published_videos.json")

SCOPES = [
    "https://www.googleapis.com/auth/youtube.upload",
    "https://www.googleapis.com/auth/youtube.readonly",
]

TOKEN_URI = "https://oauth2.googleapis.com/token"

CHANNEL_NAME = "மாயத்திரை"
CHANNEL_HANDLE = "MaayathiraiTamil"


# ============================================================
# STORY AND HISTORY
# ============================================================

def load_story():
    if not STORY_PATH.is_file():
        raise FileNotFoundError(
            f"Story file not found: {STORY_PATH}"
        )

    with STORY_PATH.open("r", encoding="utf-8") as file:
        story = json.load(file)

    if not isinstance(story, dict):
        raise ValueError("Story must be a JSON object.")

    if not isinstance(story.get("title"), str):
        raise ValueError("Story title is missing.")

    if not story["title"].strip():
        raise ValueError("Story title is empty.")

    scenes = story.get("scenes")

    if not isinstance(scenes, list):
        raise ValueError("Story scenes are missing.")

    if len(scenes) != EXPECTED_SCENES:
        raise ValueError(
            f"Expected {EXPECTED_SCENES} scenes, "
            f"got {len(scenes)}."
        )

    for index, scene in enumerate(scenes, start=1):
        if not isinstance(scene, dict):
            raise ValueError(
                f"Scene {index} must be a JSON object."
            )

    return story


def calculate_story_fingerprint(story):
    canonical = json.dumps(
        story,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )

    return hashlib.sha256(
        canonical.encode("utf-8")
    ).hexdigest()


def load_history():
    HISTORY_PATH.parent.mkdir(
        parents=True,
        exist_ok=True,
    )

    if not HISTORY_PATH.exists():
        return []

    with HISTORY_PATH.open("r", encoding="utf-8") as file:
        history = json.load(file)

    if not isinstance(history, list):
        raise ValueError(
            "Publishing history must be a JSON array."
        )

    for index, entry in enumerate(history):
        if not isinstance(entry, dict):
            raise ValueError(
                f"Invalid publishing history entry at index {index}."
            )

    return history


def save_history(history):
    HISTORY_PATH.parent.mkdir(
        parents=True,
        exist_ok=True,
    )

    temporary_path = HISTORY_PATH.with_suffix(".tmp")

    temporary_path.write_text(
        json.dumps(
            history,
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )

    temporary_path.replace(HISTORY_PATH)


def check_duplicate(fingerprint, history):
    for entry in history:
        if entry.get("story_fingerprint") == fingerprint:
            raise RuntimeError(
                "DUPLICATE PROTECTION: This story already has "
                "a publishing record. Upload blocked."
            )


# ============================================================
# YOUTUBE AUTHENTICATION
# ============================================================

def authenticate():
    client_id = os.getenv("YOUTUBE_CLIENT_ID")
    client_secret = os.getenv("YOUTUBE_CLIENT_SECRET")
    refresh_token = os.getenv("YOUTUBE_REFRESH_TOKEN")

    github_credentials = [
        client_id,
        client_secret,
        refresh_token,
    ]

    if any(github_credentials) and not all(github_credentials):
        raise RuntimeError(
            "Incomplete GitHub YouTube credentials. "
            "Configure all three YOUTUBE_* secrets."
        )

    if all(github_credentials):
        print("Using GitHub Actions YouTube credentials.")

        credentials = Credentials(
            token=None,
            refresh_token=refresh_token,
            token_uri=TOKEN_URI,
            client_id=client_id,
            client_secret=client_secret,
            scopes=SCOPES,
        )

        credentials.refresh(Request())

    else:
        print("Using local YouTube OAuth token.")

        if not TOKEN_PATH.is_file():
            raise FileNotFoundError(
                f"OAuth token not found: {TOKEN_PATH}"
            )

        credentials = Credentials.from_authorized_user_file(
            str(TOKEN_PATH),
            scopes=SCOPES,
        )

        if credentials.expired and credentials.refresh_token:
            credentials.refresh(Request())

            TOKEN_PATH.write_text(
                credentials.to_json(),
                encoding="utf-8",
            )

    if not credentials.valid:
        raise RuntimeError(
            "YouTube authorization is invalid."
        )

    youtube = build(
        "youtube",
        "v3",
        credentials=credentials,
    )

    response = youtube.channels().list(
        part="id,snippet",
        mine=True,
    ).execute()

    channels = response.get("items", [])

    matching_channel = next(
        (
            channel for channel in channels
            if channel.get("id") == EXPECTED_CHANNEL_ID
        ),
        None,
    )

    if not matching_channel:
        found = [
            f"{channel.get('snippet', {}).get('title', 'Unknown')} "
            f"({channel.get('id', 'No ID')})"
            for channel in channels
        ]

        raise RuntimeError(
            "CHANNEL VERIFICATION FAILED. "
            f"Expected: {EXPECTED_CHANNEL_ID}. "
            f"Authenticated channels: {found}"
        )

    print("CHANNEL VERIFICATION SUCCESSFUL")
    print("Channel:", matching_channel["snippet"]["title"])
    print("Channel ID:", matching_channel["id"])

    return youtube


# ============================================================
# VIDEO METADATA
# ============================================================

def build_video_metadata(story):
    story_title = story["title"].strip()

    title = (
        f"{story_title} | தமிழ் Fantasy Adventure | {CHANNEL_NAME}"
    )

    title = title[:100]

    story_description = str(
        story.get("description", "")
    ).strip()

    description = f"""🌙 {CHANNEL_NAME} வழங்கும் – {story_title}

{story_description}

✨ 12 காட்சிகள் கொண்ட தமிழ் Fantasy Adventure.
🎬 ஒவ்வொரு கதையும் தனித்துவமான கற்பனை உலகம்.
🎧 தமிழ் கதை சொல்லல் மற்றும் ஒலியமைப்பு.

இந்தக் கதையை ரசித்தால் Like செய்யுங்கள், உங்கள் நண்பர்களுடன் Share செய்யுங்கள், மேலும் இதுபோன்ற கதைகளுக்காக {CHANNEL_NAME} ({CHANNEL_HANDLE}) சேனலை Subscribe செய்யுங்கள்!

🔔 புதிய கதைகளைத் தவறவிடாமல் இருக்க Bell Icon அழுத்துங்கள்.

{CHANNEL_NAME} – கற்பனைக்கு உயிர் கொடுக்கும் உலகம்!

#மாயத்திரை #TamilFantasy #TamilStories #FantasyAdventure #TamilAIStories #TamilCinema
"""

    tags = [
        "Maayathirai",
        "MaayathiraiTamil",
        "Tamil fantasy",
        "Tamil fantasy story",
        "Tamil adventure story",
        "Tamil AI story",
        "Tamil storytelling",
        "Tamil cinematic story",
        "Tamil mystery story",
        "fantasy adventure Tamil",
        "Tamil movie story",
    ]

    return title, description, tags


# ============================================================
# THUMBNAIL UPLOAD
# ============================================================

def upload_thumbnail(youtube, video_id):
    if not THUMBNAIL_PATH.is_file():
        print(
            "WARNING: Thumbnail not found. "
            "Video upload is still successful."
        )
        return False

    try:
        thumbnail_media = MediaFileUpload(
            str(THUMBNAIL_PATH),
            mimetype="image/jpeg",
        )

        youtube.thumbnails().set(
            videoId=video_id,
            media_body=thumbnail_media,
        ).execute()

        print("CUSTOM THUMBNAIL UPLOAD SUCCESSFUL")
        return True

    except Exception as error:
        print(
            "WARNING: Thumbnail upload failed:",
            str(error),
        )
        print(
            "The video itself has already been uploaded."
        )
        return False


# ============================================================
# VIDEO UPLOAD
# ============================================================

def upload_video():
    if not VIDEO_PATH.is_file():
        raise FileNotFoundError(
            f"Video not found: {VIDEO_PATH}"
        )

    if VIDEO_PATH.stat().st_size < 10000:
        raise RuntimeError(
            "Video file is unexpectedly small."
        )

    if not THUMBNAIL_PATH.is_file():
        raise FileNotFoundError(
            f"Thumbnail not found: {THUMBNAIL_PATH}. "
            "Upload blocked before video publication."
        )

    story = load_story()

    fingerprint = calculate_story_fingerprint(story)

    history = load_history()

    check_duplicate(fingerprint, history)

    title, description, tags = build_video_metadata(story)

    privacy = os.getenv(
        "YOUTUBE_PRIVACY",
        "unlisted",
    ).lower()

    if privacy not in {"private", "unlisted", "public"}:
        raise ValueError(
            f"Invalid YouTube privacy setting: {privacy}"
        )

    print("Story:", story["title"])
    print("Scenes:", len(story["scenes"]))
    print("Privacy:", privacy.upper())
    print("Authenticating YouTube channel...")

    youtube = authenticate()

    history_entry = {
        "story_fingerprint": fingerprint,
        "story_title": story["title"],
        "video_id": None,
        "status": "pending",
        "privacy": privacy,
    }

    history.append(history_entry)
    save_history(history)

    print("Publishing history reservation saved.")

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
        str(VIDEO_PATH),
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
            "YouTube did not return a video ID. "
            "Publishing history remains pending."
        )

    history_entry["video_id"] = video_id
    history_entry["status"] = "uploaded"

    save_history(history)

    print("YOUTUBE VIDEO UPLOAD SUCCESSFUL")
    print("Video ID:", video_id)

    video_url = (
        f"https://www.youtube.com/watch?v={video_id}"
    )

    print("Video URL:", video_url)
    print("Privacy:", privacy.upper())

    upload_thumbnail(youtube, video_id)

    print("YOUTUBE PUBLISHING PROCESS COMPLETED")
    print("Video URL:", video_url)


# ============================================================
# MAIN
# ============================================================

if __name__ == "__main__":
    try:
        upload_video()

    except Exception as error:
        print("YOUTUBE UPLOAD FAILED:", str(error))
        sys.exit(1)
