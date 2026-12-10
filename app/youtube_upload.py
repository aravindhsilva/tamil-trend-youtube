
import json
import os
import sys
from pathlib import Path

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload

EXPECTED_CHANNEL_ID = "UCB2NefdLfgoOWmjB96P2U3A"

VIDEO_PATH = Path("output/phase9/tamil_fantasy_movie.mp4")
STORY_PATH = Path("output/story/story.json")

SCOPES = [
    "https://www.googleapis.com/auth/youtube.upload",
    "https://www.googleapis.com/auth/youtube.readonly",
]

TOKEN_URI = "https://oauth2.googleapis.com/token"


def load_story():
    if STORY_PATH.exists():
        with STORY_PATH.open("r", encoding="utf-8") as file:
            return json.load(file)
    return {}


def authenticate():
    required = [
        "YOUTUBE_CLIENT_ID",
        "YOUTUBE_CLIENT_SECRET",
        "YOUTUBE_REFRESH_TOKEN",
    ]

    missing = [name for name in required if not os.environ.get(name)]

    if missing:
        raise RuntimeError(
            "Missing GitHub secrets: " + ", ".join(missing)
        )

    credentials = Credentials(
        token=None,
        refresh_token=os.environ["YOUTUBE_REFRESH_TOKEN"],
        token_uri=TOKEN_URI,
        client_id=os.environ["YOUTUBE_CLIENT_ID"],
        client_secret=os.environ["YOUTUBE_CLIENT_SECRET"],
        scopes=SCOPES,
    )

    credentials.refresh(Request())

    if not credentials.valid:
        raise RuntimeError("YouTube authorization refresh failed.")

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
            "Upload cancelled. Expected மாயத்திரை channel ID "
            f"{EXPECTED_CHANNEL_ID}. "
            f"Authenticated channels: {found}"
        )

    print("CHANNEL VERIFICATION SUCCESSFUL")
    print("Channel:", matching_channel["snippet"]["title"])
    print("Channel ID:", matching_channel["id"])

    return youtube


def upload_video():
    if not VIDEO_PATH.is_file():
        raise FileNotFoundError(
            f"Video not found: {VIDEO_PATH}"
        )

    story = load_story()

    title = (
        story.get("title")
        or story.get("story_title")
        or "Tamil Fantasy Mystery Story"
    )
    title = str(title)[:100]

    description = (
        story.get("description")
        or "An original Tamil fantasy and mystery story.\n\n"
           "Created with AI-assisted storytelling, narration and visuals."
    )
    description = str(description)[:4900]

    tags = [
        "Tamil Stories",
        "Tamil Fantasy",
        "Tamil Mystery",
        "Tamil AI Stories",
        "Fantasy Story",
        "Tamil Cinema",
    ]

    youtube = authenticate()

    privacy = os.getenv("YOUTUBE_PRIVACY", "unlisted").lower()

    if privacy not in {"private", "unlisted", "public"}:
        raise ValueError(f"Invalid YouTube privacy setting: {privacy}")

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

    video_id = response["id"]

    print("YOUTUBE UPLOAD SUCCESSFUL")
    print("Video ID:", video_id)
    print(
        "Video URL:",
        f"https://www.youtube.com/watch?v={video_id}",
    )
    print("Privacy:", privacy.upper())


if __name__ == "__main__":
    try:
        upload_video()
    except Exception as error:
        print("YOUTUBE UPLOAD FAILED:", str(error))
        sys.exit(1)
