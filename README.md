# Tamil Trend-to-YouTube Cloud Starter

A zero-subscription-cost starter for a **GitHub Actions public-repository** workflow:
India trends RSS -> Gemini Tamil script -> Tamil TTS -> licensed Commons stills ->
FFmpeg motion video -> YouTube upload.

## Honest limits
- Free services have quotas and can change. This is not unlimited compute or unlimited AI video generation.
- Visuals are moving still-image scenes (slow pan/zoom, captions and narration), not generated moving footage.
- The workflow intentionally uploads as **unlisted** initially. Change `YOUTUBE_PRIVACY` to `public` only after a successful test.
- The YouTube API OAuth setup is user-authorized. Never commit OAuth files or tokens.
- GitHub Actions usage is free for standard runners in public repositories, subject to GitHub terms.
- Gemini free-tier models/quotas vary. Pick a currently free model in Google AI Studio and set `GEMINI_MODEL`.
- Edge TTS is an unofficial client of an online service; availability and terms can change.
- Commons media is selected only when a usable license/attribution record is returned. Review each final asset and attribution.

## 1. Create the repository
1. Create a **public** GitHub repository, e.g. `tamil-trend-youtube`.
2. Upload the contents of this ZIP to the repository root.
3. In GitHub, open **Settings -> Secrets and variables -> Actions** and add repository secrets:
   - `GEMINI_API_KEY`
   - `YOUTUBE_CLIENT_ID`
   - `YOUTUBE_CLIENT_SECRET`
   - `YOUTUBE_REFRESH_TOKEN`
   - `YOUTUBE_API_KEY` (optional; only needed if enabling YouTube popular-video trend source later)
4. Add repository variables (Settings -> Secrets and variables -> Actions -> Variables):
   - `GEMINI_MODEL` = `gemini-2.5-flash` (change to a currently available free model if needed)
   - `YOUTUBE_PRIVACY` = `unlisted`
   - `VIDEO_LANGUAGE` = `ta`
   - `TREND_REGION` = `IN`

## 2. YouTube OAuth refresh token (one-time setup)
Use Google's official OAuth consent setup:
1. In Google Cloud Console, create a project and enable **YouTube Data API v3**.
2. Configure OAuth consent screen for your own account.
3. Create OAuth Client ID -> **Desktop app**.
4. Download the client JSON to your own computer (do not upload it to GitHub).
5. On your computer, install Python 3.11+ and run:
   ```bash
   pip install -r requirements.txt
   python scripts/get_youtube_token.py /path/to/client_secret.json
   ```
6. Complete Google's sign-in/consent. Copy the printed refresh token into GitHub secret `YOUTUBE_REFRESH_TOKEN`; copy client ID and secret into their corresponding secrets.
7. Delete the local token output securely after adding the secret.

If Google displays a testing-mode warning, add your Google account as a test user in the OAuth consent screen. Keep the OAuth app private to your own channel.

## 3. First safe test
- Keep `YOUTUBE_PRIVACY=unlisted`.
- In GitHub -> Actions -> `Tamil daily production` -> Run workflow.
- Inspect the run log, generated MP4 artifact, script and `attribution.txt`.
- Watch the entire unlisted video and verify Tamil pronunciation, factual claims, visuals and attribution.
- Only then set `YOUTUBE_PRIVACY=public`.

## 4. Schedule
The workflow runs daily at 00:30 UTC (06:00 India time). GitHub scheduled jobs can be delayed during busy periods. You can also run it manually from the Actions tab.

## 5. What this first version does
- Reads Google's India trending RSS feed.
- Selects a topic not already present in `data/used_topics.json`.
- Asks Gemini for an original Tamil documentary/story-explainer script with source URLs and scene narration.
- Searches Wikimedia Commons for scene images and records attribution.
- Generates Tamil narration using `ta-IN-PallaviNeural` with `ta-IN-ValluvarNeural` fallback.
- Uses FFmpeg to create 1280x720 motion still scenes and joins them into one MP4.
- Uploads the MP4 with title, description, tags and disclosure text.

## Important quality gate
The script rejects short narration and skips upload if no usable licensed images/audio/video can be produced. The generated script must still be reviewed by you before switching to public uploads. Fully automatic publishing of current affairs without human fact-checking is not recommended.

## Troubleshooting
- `429` from Gemini: wait for quota reset or choose a free model with available quota.
- RSS empty: run again later; Google Trends feed is an external source.
- No image found: change scene search terms or rerun. No unlicensed fallback is used.
- YouTube `invalid_grant`: repeat OAuth token generation and update the secret.
- Video too short: increase `TARGET_WORDS` in the workflow environment (the model may still return a shorter script; the duration gate prevents upload).
