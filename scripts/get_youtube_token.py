
import sys

from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build

EXPECTED_CHANNEL_ID = "UCB2NefdLfgoOWmjB96P2U3A"

SCOPES = [
    "https://www.googleapis.com/auth/youtube.upload",
    "https://www.googleapis.com/auth/youtube.readonly",
]


def main():
    if len(sys.argv) != 2:
        raise SystemExit(
            "Usage: python scripts/get_youtube_token.py "
            "/path/to/client_secret.json"
        )

    flow = InstalledAppFlow.from_client_secrets_file(
        sys.argv[1],
        scopes=SCOPES,
    )

    print("Opening Google authorization...")
    print("Sign in with the Google account that owns மாயத்திரை.")

    credentials = flow.run_local_server(
        port=0,
        access_type="offline",
        prompt="consent",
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

    if not channels:
        raise SystemExit("ERROR: No authorized YouTube channel found.")

    channel = channels[0]
    actual_id = channel["id"]
    channel_name = channel["snippet"]["title"]

    print("\nAuthorized channel:", channel_name)
    print("Authorized channel ID:", actual_id)

    if actual_id != EXPECTED_CHANNEL_ID:
        raise SystemExit(
            "\nSECURITY CHECK FAILED.\n"
            "Expected மாயத்திரை but received another channel.\n"
            "No credentials have been issued."
        )

    if not credentials.refresh_token:
        raise SystemExit(
            "ERROR: No refresh token received. "
            "Authorization must be repeated with offline access."
        )

    print("\nSUCCESS: மாயத்திரை channel verified.")
    print("\nSave these as GitHub Actions secrets.")
    print("YOUTUBE_CLIENT_ID=" + credentials.client_id)
    print("YOUTUBE_CLIENT_SECRET=" + credentials.client_secret)
    print("YOUTUBE_REFRESH_TOKEN=" + credentials.refresh_token)


if __name__ == "__main__":
    main()
