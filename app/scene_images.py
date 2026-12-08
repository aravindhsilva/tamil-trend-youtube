
import json
import re
import time
import html
from pathlib import Path

import requests
from PIL import Image

STORY_FILE = Path("output/story/story.json")
OUTPUT_DIR = Path("output/scene_images")
ATTRIBUTION_FILE = OUTPUT_DIR / "attribution.txt"
MANIFEST_FILE = OUTPUT_DIR / "manifest.json"

API_URL = "https://commons.wikimedia.org/w/api.php"

HEADERS = {
    "User-Agent": "TamilTrendYouTube/1.0 (personal video project)"
}

SESSION = requests.Session()
SESSION.headers.update(HEADERS)

ALLOWED_LICENSES = (
    "cc0",
    "cc by",
    "cc-by",
    "cc by-sa",
    "cc-by-sa",
    "public domain",
)

def clean_text(value):
    if not value:
        return ""
    value = re.sub(r"<[^>]+>", " ", str(value))
    return re.sub(r"\s+", " ", html.unescape(value)).strip()



def license_is_allowed(license_name):
    name = license_name.lower().strip()

    if "noncommercial" in name or "non-commercial" in name:
        return False

    if "no derivatives" in name or "no-derivatives" in name:
        return False

    return any(item in name for item in ALLOWED_LICENSES)


def get_scene_query(scene):
    title = scene.get("title", "")

    prompt = scene.get("visual_prompt_english", "")

    # Use short, concrete keywords instead of a long cinematic prompt.
    text = f"{title} {prompt}".lower()

    replacements = {
        "cozy cluttered antique workshop": "antique workshop",
        "mysterious ancient temple": "ancient temple",
        "misty hill station village": "mountain village",
        "cinematic lighting": "",
        "wide angle shot": "",
        "camera movement": "",
        "highly detailed": "",
        "photorealistic": "",
        "cinematic": "",
        "dramatic": "",
    }

    for old, new in replacements.items():
        text = text.replace(old, new)

    words = text.split()

    # Remove duplicate words and keep a short search phrase.
    keywords = []
    for word in words:
        word = word.strip(".,!?;:")
        if word and word not in keywords:
            keywords.append(word)

    return " ".join(keywords[:4])


def search_commons(query):
    params = {
        "action": "query",
        "format": "json",
        "generator": "search",
        "gsrsearch": query,
        "gsrnamespace": 6,
        "gsrlimit": 50,
        "prop": "imageinfo",
        "iiprop": "url|size|mime|extmetadata",
        "iiurlwidth": 1920,
    }

    print("DEBUG search query:", query)

    response = SESSION.get(
        API_URL,
        params=params,
        timeout=45
    )
    response.raise_for_status()

    data = response.json()

    print("DEBUG API response keys:", list(data.keys()))

    pages = data.get("query", {}).get("pages", {})

    print("DEBUG search results:", len(pages))

    if not pages:
        print("DEBUG API response:", data)

    return list(pages.values())



def get_metadata(page):
    info = page.get("imageinfo", [{}])[0]
    metadata = info.get("extmetadata", {})

    def field(name):
        return clean_text(
            metadata.get(name, {}).get("value", "")
        )

    return {
        "title": page.get("title", ""),
        "author": field("Artist") or info.get("user", "Unknown"),
        "license": field("LicenseShortName"),
        "license_url": field("LicenseUrl"),
        "description": field("ImageDescription"),
        "source_url": info.get("descriptionurl", ""),
        "download_url": info.get("thumburl", ""),
        "mime": info.get("mime", ""),
        "width": info.get("width", 0),
        "height": info.get("height", 0),
    }


def download_image(metadata, destination):
    url = metadata["download_url"]

    if not url:
        return False

    response = SESSION.get(
        url,
        timeout=90
    )
    response.raise_for_status()

    destination.write_bytes(response.content)

    try:
        with Image.open(destination) as image:
            image.verify()
    except Exception:
        destination.unlink(missing_ok=True)
        return False

    return True


def main():
    if not STORY_FILE.exists():
        raise FileNotFoundError(
            f"Story file not found: {STORY_FILE}"
        )

    story = json.loads(
        STORY_FILE.read_text(encoding="utf-8")
    )

    scenes = story.get("scenes", [])

    if not scenes:
        raise RuntimeError("No scenes found in story.json")

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    manifest = []
    credits = []
    used_titles = set()

    print("Total scenes:", len(scenes))

    for index, scene in enumerate(scenes, start=1):
        query = get_scene_query(scene)

        print(
            f"\nSearching scene {index}/{len(scenes)}: {query}"
        )

        candidates = search_commons(query)
        selected = None

        for page in candidates:
            metadata = get_metadata(page)

            if not license_is_allowed(metadata["license"]):
                continue

            if metadata["mime"] not in (
                "image/jpeg",
                "image/png",
                "image/webp",
            ):
                continue

            if metadata["width"] < 1280:
                continue

            if metadata["height"] < 720:
                continue

            if metadata["title"] in used_titles:
                continue

            selected = metadata
            break

        if not selected:
            raise RuntimeError(
                f"No suitable licensed image found for scene {index}. "
                "Review the scene search terms or select an image manually."
            )

        destination = OUTPUT_DIR / f"scene_{index:02d}.jpg"

        if not download_image(selected, destination):
            raise RuntimeError(
                f"Could not download valid image for scene {index}"
            )

        used_titles.add(selected["title"])

        selected["scene_number"] = index
        selected["search_query"] = query
        selected["local_file"] = str(destination)

        manifest.append(selected)

        credits.append(
            f"Scene {index}\n"
            f"File: {selected['title']}\n"
            f"Creator: {selected['author']}\n"
            f"License: {selected['license']}\n"
            f"License URL: {selected['license_url']}\n"
            f"Source: {selected['source_url']}\n"
            f"------------------------------"
        )

        print("Downloaded:", destination)
        print("License:", selected["license"])

        time.sleep(1)

    MANIFEST_FILE.write_text(
        json.dumps(
            manifest,
            ensure_ascii=False,
            indent=2
        ),
        encoding="utf-8"
    )

    ATTRIBUTION_FILE.write_text(
        "\n\n".join(credits),
        encoding="utf-8"
    )

    print("\nIMAGE COLLECTION COMPLETE")
    print("Images:", len(manifest))
    print("Manifest:", MANIFEST_FILE)
    print("Attribution:", ATTRIBUTION_FILE)


if __name__ == "__main__":
    main()

