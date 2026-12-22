
import os
import sys

import youtube_upload as uploader


def get_story_and_history():
    story = uploader.load_story()
    fingerprint = uploader.calculate_story_fingerprint(story)
    history = uploader.load_history()
    return story, fingerprint, history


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

    privacy = os.getenv("YOUTUBE_PRIVACY", "public").lower()
    if privacy not in {"private", "unlisted", "public"}:
        raise ValueError("Invalid YouTube privacy setting.")

    entry = {
        "story_fingerprint": fingerprint,
        "story_title": story["title"],
        "video_id": None,
        "status": "pending",
        "privacy": privacy,
    }

    history.append(entry)
    uploader.save_history(history)

    print("RESERVATION SAVED")
    print("Story:", story["title"])
    print("Privacy:", privacy.upper())
    print("No YouTube upload was performed.")


def publish_reserved():
    video_path = uploader.Path(
        os.getenv(
            "YOUTUBE_VIDEO_PATH",
            "output/daily/maayathirai_daily.mp4",
        )
    )

    thumbnail_path = uploader.Path(
        os.getenv(
            "YOUTUBE_THUMBNAIL_PATH",
            "output/daily/maayathirai_thumbnail.jpg",
        )
    )

    if not video_path.is_file():
        raise FileNotFoundError(f"Video not found: {video_path}")

    if video_path.stat().st_size < 10000:
        raise RuntimeError("Video file is too small to publish.")

    story, fingerprint, history = get_story_and_history()

    matches = [
        entry for entry in history
        if entry.get("story_fingerprint") == fingerprint
    ]

    if len(matches) != 1:
        raise RuntimeError(
            "Expected exactly one reservation for this story."
        )

    entry = matches[0]

    if entry.get("status") != "pending":
        raise RuntimeError(
            "Reservation is not pending. Upload blocked."
        )

    if entry.get("video_id"):
        raise RuntimeError(
            "Reservation already contains a video ID. Upload blocked."
        )

    other_pending = [
        item for item in history
        if item.get("status") == "pending"
        and item is not entry
    ]

    if other_pending:
        raise RuntimeError(
            "Another pending reservation exists. Upload blocked."
        )

    privacy = entry.get("privacy")
    if privacy != "public":
        raise RuntimeError(
            "Daily publishing requires an explicitly public reservation."
        )

    configured_privacy = os.getenv("YOUTUBE_PRIVACY", "public").lower()
    if configured_privacy != privacy:
        raise RuntimeError("Privacy setting does not match reservation.")

    print("Story:", story["title"])
    print("Privacy:", privacy.upper())
    print("Authenticating and verifying channel...")

    youtube = uploader.authenticate()
    title, description, tags = uploader.build_video_metadata(story)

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

    response = None

    while response is None:
        status, response = request.next_chunk()
        if status:
            print(f"Upload progress: {int(status.progress() * 100)}%")

    video_id = response.get("id")
    if not video_id:
        raise RuntimeError(
            "YouTube returned no video ID. Reservation remains pending."
        )

    entry["video_id"] = video_id
    entry["status"] = "uploaded"
    uploader.save_history(history)

    print("YOUTUBE VIDEO UPLOAD SUCCESSFUL")
    print("Video URL:", f"https://www.youtube.com/watch?v={video_id}")

    uploader.THUMBNAIL_PATH = thumbnail_path
    uploader.upload_thumbnail(youtube, video_id)

    print("PUBLISHING COMPLETED")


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
            raise ValueError("Unknown publishing mode.")

    except Exception as error:
        print("DAILY PUBLISHING FAILED:", str(error))
        sys.exit(1)
