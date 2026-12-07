import json, os
from pathlib import Path
from .trends import get_india_trends, choose_topic
from .writer import generate_episode
from .assets import find_commons_image
from .voice import make_voice
from .render import render_episode
from .youtube import upload_video

HISTORY = Path("data/used_topics.json")

def main():
    if not os.getenv("GEMINI_API_KEY"):
        raise RuntimeError("GEMINI_API_KEY secret is missing.")
    used = set(json.loads(HISTORY.read_text(encoding="utf-8"))) if HISTORY.exists() else set()
    topics = get_india_trends()
    if not topics:
        raise RuntimeError("No India trending topics were returned.")
    topic = choose_topic(topics, used)
    if not topic:
        raise RuntimeError("All current trend titles have already been used. Safe skip.")
    print("Selected topic:", topic["title"])
    episode = generate_episode(topic)
    attributions = []
    for i, scene in enumerate(episode["scenes"], 1):
        image_path = f"work/source_{i:02}.jpg"
        Path("work").mkdir(exist_ok=True)
        attribution = find_commons_image(scene["image_query"], image_path)
        scene["_image"] = image_path
        attributions.append(
            f'{i}. {attribution["title"]}\n   Author: {attribution["author"]}\n'
            f'   License: {attribution["license"]} ({attribution["license_url"]})\n'
            f'   Source: {attribution["url"]}'
        )
    Path("output").mkdir(exist_ok=True)
    Path("output/script.json").write_text(json.dumps(episode, ensure_ascii=False, indent=2), encoding="utf-8")
    Path("output/attribution.txt").write_text("\n\n".join(attributions), encoding="utf-8")
    video, seconds = render_episode(episode, make_voice)
    print(f"Rendered {seconds/60:.1f} minutes: {video}")
    video_id = upload_video(video, episode)
    print("Uploaded video:", f"https://youtu.be/{video_id}")
    used.add(topic["title"].casefold())
    HISTORY.write_text(json.dumps(sorted(used), ensure_ascii=False, indent=2), encoding="utf-8")

if __name__ == "__main__":
    main()
