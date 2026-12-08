
import json
import re
import time
import html
from pathlib import Path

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

    # Reject non-commercial licenses.
    if re.search(r"\bnon[- ]?commercial\b", name):
        return False

    # Reject no-derivatives licenses.
    if re.search(r"\bno[- ]?derivatives\b", name):
        return False

    # Accept CC0.
    if re.match(r"^cc0(?:\s|$)", name):
        return True

    # Accept CC BY and CC BY-SA.
    if re.match(r"^cc[- ]by(?:-sa)?(?:\s|$)", name):
        return True

    # Accept Public Domain.
    if re.match(r"^public domain(?:\s|$)", name):
        return True

    return False


# ==================================================
# SCENE KEYWORD EXTRACTION
# ==================================================

def get_scene_query(scene):

    title = str(scene.get("title", ""))
    prompt = str(scene.get("visual_prompt_english", ""))

    text = f"{title} {prompt}".lower()

    remove_terms = [
        "eye-level shot",
        "eye level shot",
        "eye-level",
        "eye level",
        "low angle shot",
        "high angle shot",
        "wide angle shot",
        "close-up shot",
        "medium shot",
        "close up",
        "camera angle",
        "camera movement",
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
        "showing", "scene", "image", "view", "near",
        "under", "over", "inside", "outside"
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
# SEARCH QUERY VARIATIONS
# ==================================================

def build_search_queries(query):

    words = query.split()

    queries = [
        query
    ]

    # Try the main subject at the end.
    if len(words) >= 2:
        queries.append(" ".join(words[-2:]))

    # Try the first two keywords.
    if len(words) >= 2:
        queries.append(" ".join(words[:2]))

    # Try individual keywords.
    for word in words:
        if len(word) >= 4:
            queries.append(word)

    # Remove duplicate and empty searches.
    queries = list(dict.fromkeys(
        q.strip() for q in queries if q.strip()
    ))

    return queries


# ==================================================
# WIKIMEDIA COMMONS SEARCH
# ==================================================

def search_commons(query):

    search_queries = build_search_queries(query)

    all_pages = []
    seen_titles = set()

    for search_query in search_queries:

        print("\nDEBUG search query:", search_query)

        params = {
            "action": "query",
            "format": "json",
            "generator": "search",

            # Search bitmap files, not PDF documents.
            "gsrsearch": f"filetype:bitmap {search_query}",

            "gsrnamespace": 6,
            "gsrlimit": 50,

            "prop": "imageinfo",
            "iiprop": "url|size|mime|extmetadata",
            "iiurlwidth": 1920,
        }

        try:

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

            print(
                "DEBUG results:",
                len(pages)
            )

            for page in pages.values():

                title = page.get("title", "")

                if title not in seen_titles:

                    seen_titles.add(title)
                    all_pages.append(page)

                    info = page.get(
                        "imageinfo", [{}]
                    )[0]

                    print(
                        "FOUND:",
                        title,
                        "| MIME:",
                        info.get("mime")
                    )

            # Stop searching if we have enough candidates.
            if len(all_pages) >= 50:
                break

        except requests.RequestException as error:

            print(
                "SEARCH ERROR:",
                error
            )

        time.sleep(0.5)

    print(
        "\nTOTAL UNIQUE CANDIDATES:",
        len(all_pages)
    )

    return all_pages


# ==================================================
# IMAGE METADATA
# ==================================================

def get_metadata(page):

    image_info = page.get(
        "imageinfo", [{}]
    )[0]

    metadata = image_info.get(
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
        "author": field("Artist") or image_info.get("user", "Unknown"),
        "license": field("LicenseShortName"),
        "license_url": field("LicenseUrl"),
        "description": field("ImageDescription"),
        "source_url": image_info.get("descriptionurl", ""),
        "download_url": (
            image_info.get("thumburl")
            or image_info.get("url", "")
        ),
        "mime": image_info.get("mime", ""),
        "width": image_info.get("width", 0),
        "height": image_info.get("height", 0),
    }


# ==================================================
# IMAGE DOWNLOAD
# ==================================================

def download_image(metadata, destination):

    url = metadata.get("download_url", "")

    if not url:
        print("REJECTED: Missing download URL")
        return False

    try:

        response = SESSION.get(
            url,
            timeout=90
        )

        response.raise_for_status()

        # Open and validate the actual downloaded image.
        from io import BytesIO

        image_data = BytesIO(response.content)

        with Image.open(image_data) as image:

            image.verify()

        # Reopen and convert to JPEG.
        image_data.seek(0)

        with Image.open(image_data) as image:

            image = image.convert("RGB")

            image.save(
                destination,
                format="JPEG",
                quality=92,
                optimize=True
            )

        print(
            "IMAGE SAVED:",
            destination
        )

        return True

    except Exception as error:

        print(
            "DOWNLOAD ERROR:",
            error
        )

        destination.unlink(missing_ok=True)

        return False


# ==================================================
# IMAGE CANDIDATE VALIDATION
# ==================================================

def validate_candidate(metadata, used_titles):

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

    # License validation.
    if not license_is_allowed(metadata["license"]):

        print("REJECTED: License")
        return False

    # Image format validation.
    if metadata["mime"] not in (
        "image/jpeg",
        "image/png",
        "image/webp",
    ):

        print("REJECTED: MIME type")
        return False

    # Resolution validation.
    if (
        metadata["width"] < MIN_WIDTH
        or metadata["height"] < MIN_HEIGHT
    ):

        print("REJECTED: Resolution")
        return False

    # Duplicate validation.
    if metadata["title"] in used_titles:

        print("REJECTED: Duplicate image")
        return False

    # Download URL validation.
    if not metadata["download_url"]:

        print("REJECTED: Missing download URL")
        return False

    print(
        "ACCEPTED:",
        metadata["title"]
    )

    return True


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

    print("====================================")
    print("TAMIL SCENE IMAGE DOWNLOADER")
    print("Total scenes:", len(scenes))
    print("====================================")

    # ==================================================
    # PROCESS EACH SCENE
    # ==================================================

    for index, scene in enumerate(
        scenes,
        start=1
    ):

        query = get_scene_query(scene)

        print(
            f"\n\nSEARCHING SCENE {index}/{len(scenes)}"
        )

        print("Scene query:", query)

        candidates = search_commons(query)

        selected = None

        # ==================================================
        # CHECK CANDIDATES
        # ==================================================

        for page in candidates:

            metadata = get_metadata(page)

            if validate_candidate(
                metadata,
                used_titles
            ):

                selected = metadata
                break

        # ==================================================
        # HANDLE NO IMAGE
        # ==================================================

        if not selected:

            raise RuntimeError(
                f"No suitable licensed image found for scene {index}. "
                f"Search query: {query}. "
                "All alternative searches were exhausted. "
                "Review the DEBUG and REJECTED messages."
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
                f"Could not download image for scene {index}"
            )

        used_titles.add(
            selected["title"]
        )

        # ==================================================
        # MANIFEST ENTRY
        # ==================================================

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

        print("\nSCENE COMPLETED:", index)
        print("Image:", destination)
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
    # FINAL RESULT
    # ==================================================

    print("\n====================================")
    print("IMAGE COLLECTION COMPLETE")
    print("====================================")

    print("Total images:", len(manifest))
    print("Manifest:", MANIFEST_FILE)
    print("Attribution:", ATTRIBUTION_FILE)

    print("====================================")


if __name__ == "__main__":

    main()
