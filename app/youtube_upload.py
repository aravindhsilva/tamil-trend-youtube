
import json
import os
import sys
from pathlib import Path

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload

VIDEO_PATH = Path("output/phase9/tamil_fantasy_movie.mp4")
STORY_PATH = Path("output/story/story.json")

SCOPES = ["https://www.googleapis.com/auth/youtube.upload"]
TOKEN_URI = "https://oauth2.googleapis.com/token"


def load_story():
    if STORY_PATH.exists():
        with STORY_PATH.open("r", encoding="utf-8") as file:
            return json.load(file)
    return {}


def authenticate():
    client_id = os.environ.get("YT_CLIENT_ID")
    client_secret = os.environ.get("YT_CLIENT_SECRET")
    refresh_token = os.environ.get("YT_REFRESH_TOKEN")

    if not all([client_id, client_secret, refresh_token]):
        raise RuntimeError("One or more YouTube GitHub secrets are missing.")

    credentials = Credentials(
        token=None,
        refresh_token=refresh_token,
        token_uri=TOKEN_URI,
        client_id=client_id,
        client_secret=client_secret,
        scopes=SCOPES,
    )

    credentials.refresh(Request())

    if not credentials.valid:
        raise RuntimeError("Could not refresh YouTube authorization.")

    return build("youtube", "v3", credentials=credentials)


def upload_video():
    if not VIDEO_PATH.is_file():
        raise FileNotFoundError(f"Video not found: {VIDEO_PATH}")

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
    description = str(description)[:5000]

    tags = [
        "Tamil Stories",
        "Tamil Fantasy",
        "Tamil Mystery",
        "Tamil AI Stories",
        "Fantasy Story",
        "Tamil Cinema"
    ]

    youtube = authenticate()

    request_body = {
        "snippet": {
            "title": title,
            "description": description,
            "tags": tags,
            "categoryId": "24"
        },
        "status": {
            "privacyStatus": "private",
            "selfDeclaredMadeForKids": False
        }
    }

    media = MediaFileUpload(
        str(VIDEO_PATH),
        mimetype="video/mp4",
        chunksize=8 * 1024 * 1024,
        resumable=True
    )

    request = youtube.videos().insert(
        part="snippet,status",
        body=request_body,
        media_body=media,
        notifySubscribers=False
    )

    response = None

    while response is None:
        status, response = request.next_chunk()
        if status:
            print(f"Upload progress: {int(status.progress() * 100)}%")

    video_id = response["id"]

    print("YOUTUBE UPLOAD SUCCESSFUL")
    print("Video ID:", video_id)
    print("Video URL:", f"https://www.youtube.com/watch?v={video_id}")
    print("Privacy: PRIVATE")


if __name__ == "__main__":
    try:
        upload_video()
    except Exception as error:
        print("YOUTUBE UPLOAD FAILED:", str(error))
        sys.exit(1)
