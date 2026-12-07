import json, sys
from google_auth_oauthlib.flow import InstalledAppFlow

if len(sys.argv) != 2:
    raise SystemExit("Usage: python scripts/get_youtube_token.py /path/to/client_secret.json")
flow = InstalledAppFlow.from_client_secrets_file(
    sys.argv[1], scopes=["https://www.googleapis.com/auth/youtube.upload"]
)
creds = flow.run_local_server(port=0, access_type="offline", prompt="consent")
print("\nSAVE THESE VALUES AS GITHUB ACTIONS SECRETS. DO NOT COMMIT THEM.\n")
print("YOUTUBE_CLIENT_ID=" + creds.client_id)
print("YOUTUBE_CLIENT_SECRET=" + creds.client_secret)
print("YOUTUBE_REFRESH_TOKEN=" + creds.refresh_token)
