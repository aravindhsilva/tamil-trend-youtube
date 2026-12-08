
import json
import re
import time
import html
from pathlib import Path
from urllib.parse import urlparse

import requests
from PIL import Image

# ==================================================
# CONFIGURATION
# ==================================================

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

MIN_WIDTH = 1280
MIN_HEIGHT = 720

# ==================================================
# TEXT CLEANING
# ==================================================

def clean_text(value):

    if not value:
        return ""

    value = re.sub(r"<[^>]+>", " ", str(value))

    return re.sub(
        r"\s+",
        " ",
        html.unescape(value)
    ).strip()


# ==================================================
# LICENSE VALIDATION
# ==================================================

def license_is_allowed(license_name):

    name = clean_text(license_name).lower()
    name = name.replace("–", "-").replace("—", "-")
    name = re.sub(r"\s+", " ", name).strip()

    if not name:
        return False

    # Explicitly reject non-commercial and no-derivatives licenses.
    if re.search(r"\bnon[- ]?commercial\b", name):
        return False

    if re.search(r"\bno[- ]?derivatives\b", name):
        return False

    # Accept CC0.
    if re.match(r"^cc0(?:\s|$)", name):
        return True

    # Accept CC BY and CC BY-SA only.
    # The boundary prevents CC BY-NC and CC BY-ND from passing.
    if re.match(r"^cc[- ]by(?:-sa)?(?:\s|$)", name):
        return True

    # Accept public domain.
    if re.match(r"^public domain(?:\s|$)", name):
        return True

    return False


# ==================================================
# SCENE SEARCH QUERY
# ==================================================

def get_scene_query(scene):

    title = str(scene.get("title", ""))
    prompt = str(scene.get("visual_prompt_english", ""))

    text = f"{title} {prompt}".lower()

    remove_terms = [
        "eye-level shot",
        "low angle shot",
        "high angle shot",
        "wide angle shot",
        "close-up shot",
        "medium shot",
        "3d",
        "hyper-realistic",
        "photorealistic",
        "cinematic",
        "lighting",
        "camera",
        "render",
        "detailed",
        "dramatic",
        "realistic",
        "movie",
        "shot",
        "angle",
    ]

    for term in remove_terms:
        text = text.replace(term, " ")

    words = re.findall(r"[a-z]+", text)

    stop_words = {
        "the", "a", "an", "and", "with", "in", "of",
        "on", "at", "to", "from", "is", "are", "filled",
        "showing", "scene", "image", "view"
    }

    keywords = []

    for word in words:

        if (
            word not in stop_words
            and word not in keywords
        ):
            keywords.append(word)

    return " ".join(keywords[:4])


# ==================================================
# WIKIMEDIA COMMONS IMAGE SEARCH
# ==================================================

def search_commons(query):

    params = {
        "action": "query",
        "format": "json",
        "generator": "search",

        # Important: restrict search to bitmap files.
        "gsrsearch": f"filetype:bitmap {query}",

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

    pages = data.get(
        "query", {}
    ).get(
        "pages", {}
    )

    print("DEBUG search results:", len(pages))

    for page in pages.values():

        info = page.get("imageinfo", [{}])[0]

        print(
            "FOUND:",
            page.get("title"),
            "| MIME:",
            info.get("mime")
        )

    return list(pages.values())


# ==================================================
# IMAGE METADATA
# ==================================================

def get_metadata(page):

    info = page.get(
        "imageinfo", [{}]
    )[0]

    metadata = info.get(
        "extmetadata", {}
    )

    def field(name):

        return clean_text(
            metadata.get(
                name, {}
            ).get("value", "")
        )

    return {
        "title": page.get("title", ""),
        "author": field("Artist") or info.get("user", "Unknown"),
        "license": field("LicenseShortName"),
        "license_url": field("LicenseUrl"),
        "description": field("ImageDescription"),
        "source_url": info.get("descriptionurl", ""),
        "download_url": info.get("thumburl") or info.get("url", ""),
        "mime": info.get("mime", ""),
        "width": info.get("width", 0),
        "height": info.get("height", 0),
    }


# ==================================================
# IMAGE DOWNLOAD AND VALIDATION
# ==================================================

def download_image(metadata, destination):

    url = metadata["download_url"]

    if not url:
        print("REJECTED: Missing download URL")
        return False

    try:

        response = SESSION.get(
            url,
            timeout=90
        )

        response.raise_for_status()

        destination.write_bytes(
            response.content
        )

        with Image.open(destination) as image:

            image.verify()

        return True

    except Exception as error:

        print("DOWNLOAD ERROR:", error)

        destination.unlink(missing_ok=True)

        return False


# ==================================================
# MAIN PROCESS
# ==================================================

def main():

    if not STORY_FILE.exists():

        raise FileNotFoundError(
            f"Story file not found: {STORY_FILE}"
        )

    story = json.loads(
        STORY_FILE.read_text(
            encoding="utf-8"
        )
    )

    scenes = story.get("scenes", [])

    if not scenes:

        raise RuntimeError(
            "No scenes found in story.json"
        )

    OUTPUT_DIR.mkdir(
        parents=True,
        exist_ok=True
    )

    manifest = []
    credits = []

    used_titles = set()

    print("Total scenes:", len(scenes))

    # ==================================================
    # PROCESS ALL SCENES
    # ==================================================

    for index, scene in enumerate(
        scenes,
        start=1
    ):

        query = get_scene_query(scene)

        print(
            f"\nSearching scene {index}/{len(scenes)}: {query}"
        )

        candidates = search_commons(query)

        selected = None

        # ==================================================
        # CHECK EACH SEARCH RESULT
        # ==================================================

        for page in candidates:

            metadata = get_metadata(page)

            print(
                "\nCHECK:",
                metadata["title"],
                "| License:", metadata["license"],
                "| MIME:", metadata["mime"],
                "| Size:",
                metadata["width"],
                "x",
                metadata["height"]
            )

            # Check license.
            if not license_is_allowed(
                metadata["license"]
            ):

                print("REJECTED: License")
                continue

            # Check image format.
            if metadata["mime"] not in (
                "image/jpeg",
                "image/png",
                "image/webp",
            ):

                print("REJECTED: MIME type")
                continue

            # Check image resolution.
            if (
                metadata["width"] < MIN_WIDTH
                or metadata["height"] < MIN_HEIGHT
            ):

                print("REJECTED: Resolution")
                continue

            # Avoid duplicate images.
            if metadata["title"] in used_titles:

                print("REJECTED: Duplicate image")
                continue

            selected = metadata

            print(
                "ACCEPTED:",
                metadata["title"]
            )

            break

        # ==================================================
        # HANDLE MISSING IMAGE
        # ==================================================

        if not selected:

            raise RuntimeError(
                f"No suitable licensed image found for scene {index}. "
                f"Search query: {query}. "
                "Review the search and rejection messages."
            )

        # ==================================================
        # DOWNLOAD IMAGE
        # ==================================================

        destination = OUTPUT_DIR / (
            f"scene_{index:02d}.jpg"
        )

        if not download_image(
            selected,
            destination
        ):

            raise RuntimeError(
                f"Could not download valid image for scene {index}"
            )

        used_titles.add(
            selected["title"]
        )

        selected["scene_number"] = index
        selected["search_query"] = query
        selected["local_file"] = str(destination)

        manifest.append(selected)

        # ==================================================
        # ATTRIBUTION
        # ==================================================

        credits.append(
            f"Scene {index}\n"
            f"File: {selected['title']}\n"
            f"Creator: {selected['author']}\n"
            f"License: {selected['license']}\n"
            f"License URL: {selected['license_url']}\n"
            f"Source: {selected['source_url']}\n"
            f"------------------------------"
        )

        print("\nDownloaded:", destination)
        print("License:", selected["license"])

        time.sleep(1)

    # ==================================================
    # SAVE MANIFEST
    # ==================================================

    MANIFEST_FILE.write_text(
        json.dumps(
            manifest,
            ensure_ascii=False,
            indent=2
        ),
        encoding="utf-8"
    )

    # ==================================================
    # SAVE ATTRIBUTION
    # ==================================================

    ATTRIBUTION_FILE.write_text(
        "\n\n".join(credits),
        encoding="utf-8"
    )

    # ==================================================
    # COMPLETE
    # ==================================================

    print("\n====================================")
    print("IMAGE COLLECTION COMPLETE")
    print("Images:", len(manifest))
    print("Manifest:", MANIFEST_FILE)
    print("Attribution:", ATTRIBUTION_FILE)
    print("====================================")


if __name__ == "__main__":

    main()
