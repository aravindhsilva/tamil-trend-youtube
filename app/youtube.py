import os, google.auth
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload
from google.oauth2.credentials import Credentials

SCOPES = ["https://www.googleapis.com/auth/youtube.upload"]

def upload_video(path, episode):
    required = ["YOUTUBE_CLIENT_ID", "YOUTUBE_CLIENT_SECRET", "YOUTUBE_REFRESH_TOKEN"]
    missing = [x for x in required if not os.getenv(x)]
    if missing:
        raise RuntimeError("Missing YouTube secrets: " + ", ".join(missing))
    creds = Credentials(
        None,
        refresh_token=os.environ["YOUTUBE_REFRESH_TOKEN"],
        token_uri="https://oauth2.googleapis.com/token",
        client_id=os.environ["YOUTUBE_CLIENT_ID"],
        client_secret=os.environ["YOUTUBE_CLIENT_SECRET"],
        scopes=SCOPES
    )
    youtube = build("youtube", "v3", credentials=creds)
    description = episode.get("description", "")
    description += "\n\nAI disclosure: இந்த வீடியோவில் AI உதவியுடன் உருவாக்கப்பட்ட குரல்/காட்சிகள் இடம்பெறலாம்."
    body = {
        "snippet": {
            "title": episode["title"][:100],
            "description": description[:4900],
            "tags": episode.get("tags", [])[:15],
            "categoryId": "27",
            "defaultLanguage": "ta",
            "defaultAudioLanguage": "ta"
        },
        "status": {
            "privacyStatus": os.getenv("YOUTUBE_PRIVACY", "unlisted"),
            "selfDeclaredMadeForKids": False
        }
    }
    media = MediaFileUpload(path, mimetype="video/mp4", resumable=True, chunksize=8*1024*1024)
    request = youtube.videos().insert(part="snippet,status", body=body, media_body=media)
    response = None
    while response is None:
        status, response = request.next_chunk()
    return response["id"]
