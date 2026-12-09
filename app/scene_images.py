
import os
import re
import json
import time
import random
import requests

from io import BytesIO
from pathlib import Path
from urllib.parse import quote

from PIL import Image, ImageOps


# --------------------------------------------------
# CONFIGURATION
# --------------------------------------------------

ROOT = Path(__file__).resolve().parent.parent

STORY_FILE = ROOT / "output" / "story" / "story.json"
OUTPUT_DIR = ROOT / "output" / "scene_images"

MANIFEST_FILE = OUTPUT_DIR / "manifest.json"
ATTRIBUTION_FILE = OUTPUT_DIR / "attribution.txt"

COMMONS_API = "https://commons.wikimedia.org/w/api.php"

USER_AGENT = (
    "TamilTrendYouTubeAutomation/1.0 "
    "(educational video production; Python requests)"
)

MIN_WIDTH = 1280
MIN_HEIGHT = 720

MAX_RETRIES = 5
REQUEST_TIMEOUT = 40

SEARCH_DELAY = 4
SCENE_DELAY = 2

MAX_SEARCH_RESULTS = 25

ALLOWED_LICENSES = (
    "cc0",
    "cc by",
    "cc-by",
    "public domain",
    "pd-"
)

CAMERA_TERMS = [
    "wide angle",
    "wide shot",
    "close up",
    "close-up",
    "medium shot",
    "long shot",
    "low angle",
    "high angle",
    "eye level",
    "upward tilted",
    "downward tilted",
    "upward angle",
    "downward angle",
    "camera movement",
    "camera slowly",
    "camera pans",
    "camera zooms",
    "cinematic lighting",
    "dramatic lighting",
    "film still",
    "shot of",
    "view of",
    "looking at",
    "facing towards",
    "photorealistic",
    "realistic 3d",
    "3d render",
    "ultra detailed",
    "dramatic composition",
    "depth of field",
    "foreground",
    "background",
    "composition",
    "camera",
    "tilted",
    "upward",
    "downward",
    "angle",
    "wide",
    "close",
    "cinematic",
    "realistic",
    "dramatic",
    "lighting",
    "shot",
    "scene"
]

STOPWORDS = {
    "the", "and", "with", "from", "into", "onto",
    "over", "under", "near", "behind", "before",
    "after", "through", "where", "while", "when",
    "there", "their", "they", "them", "this",
    "that", "these", "those", "his", "her",
    "its", "our", "your", "who", "which",
    "what", "are", "was", "were", "been",
    "being", "have", "has", "had", "will",
    "would", "could", "should", "can", "may",
    "might", "must", "shall", "does", "did",
    "for", "but", "not", "all", "any",
    "one", "two", "three", "four", "five",
    "six", "seven", "eight", "nine", "ten",
    "very", "more", "most", "some", "many",
    "each", "every", "other", "another",
    "ancient", "mysterious", "magical",
    "fantasy", "fantastic", "beautiful",
    "detailed", "ornate", "epic", "powerful",
    "standing", "walking", "sitting",
    "appears", "appearing", "emerges",
    "shows", "showing", "reveals",
    "revealing", "surrounded", "illuminated"
}


# --------------------------------------------------
# TEXT HELPERS
# --------------------------------------------------

def clean_text(value):
    if not value:
        return ""

    value = str(value)
    value = re.sub(r"<[^>]+>", " ", value)
    value = value.replace("_", " ")
    value = re.sub(r"[^a-zA-Z0-9\s-]", " ", value)
    value = re.sub(r"\s+", " ", value)

    return value.strip().lower()


def remove_camera_terms(value):
    value = clean_text(value)

    for term in sorted(CAMERA_TERMS, key=len, reverse=True):
        value = re.sub(
            r"\b" + re.escape(term) + r"\b",
            " ",
            value
        )

    return re.sub(r"\s+", " ", value).strip()


def keywords(value):
    value = remove_camera_terms(value)

    words = re.findall(r"[a-z]{3,}", value)

    result = []

    for word in words:
        if word not in STOPWORDS and word not in result:
            result.append(word)

    return result


# --------------------------------------------------
# STORY LOADING
# --------------------------------------------------

def load_story():

    if not STORY_FILE.exists():
        raise FileNotFoundError(
            f"Story file not found: {STORY_FILE}"
        )

    with open(STORY_FILE, "r", encoding="utf-8") as file:
        story = json.load(file)

    scenes = story.get("scenes", [])

    if not scenes:
        raise ValueError(
            "No scenes found in story.json"
        )

    return scenes


def get_scene_query(scene):

    title = scene.get("title", "")
    prompt = scene.get("visual_prompt_english", "")

    title_words = keywords(title)
    prompt_words = keywords(prompt)

    combined = []

    # Give scene title keywords priority.
    for word in title_words:
        if word not in combined:
            combined.append(word)

    for word in prompt_words:
        if word not in combined:
            combined.append(word)

    # Avoid extremely broad one-word searches.
    if len(combined) < 2:
        raise ValueError(
            f"Not enough useful search keywords for scene: {title}"
        )

    return " ".join(combined[:6])


def build_search_queries(query):

    words = query.split()

    queries = []

    # Primary search.
    queries.append("filetype:bitmap " + query)

    # One narrower alternative.
    if len(words) >= 3:
        queries.append(
            "filetype:bitmap " + " ".join(words[:3])
        )

    return list(dict.fromkeys(queries))


# --------------------------------------------------
# LICENSE VALIDATION
# --------------------------------------------------

def license_is_allowed(license_name):

    if not license_name:
        return False

    value = clean_text(license_name)

    # Explicitly reject restrictive licenses.
    if "noncommercial" in value or "non commercial" in value:
        return False

    if "no derivatives" in value or "no-derivatives" in value:
        return False

    if "cc by nc" in value or "cc-by-nc" in value:
        return False

    if "cc by nd" in value or "cc-by-nd" in value:
        return False

    if "cc0" in value:
        return True

    if "public domain" in value:
        return True

    if re.search(r"\bcc[- ]by(?:[- ]sa)?\b", value):
        return True

    return False


# --------------------------------------------------
# HTTP WITH RETRIES
# --------------------------------------------------

def request_with_retry(params=None, url=None):

    headers = {
        "User-Agent": USER_AGENT
    }

    for attempt in range(MAX_RETRIES):

        try:

            if url:
                response = requests.get(
                    url,
                    headers=headers,
                    timeout=REQUEST_TIMEOUT
                )
            else:
                response = requests.get(
                    COMMONS_API,
                    params=params,
                    headers=headers,
                    timeout=REQUEST_TIMEOUT
                )

            if response.status_code in (429, 503, 502, 504):

                retry_after = response.headers.get("Retry-After")

                if retry_after:
                    try:
                        wait = float(retry_after)
                    except ValueError:
                        wait = min(60, 5 * (2 ** attempt))
                else:
                    wait = min(60, 5 * (2 ** attempt))

                wait += random.uniform(0, 2)

                print(
                    f"HTTP {response.status_code}. "
                    f"Retry {attempt + 1}/{MAX_RETRIES} "
                    f"after {wait:.1f} seconds."
                )

                time.sleep(wait)
                continue

            response.raise_for_status()

            return response

        except requests.RequestException as error:

            if attempt == MAX_RETRIES - 1:
                raise

            wait = min(60, 5 * (2 ** attempt))

            print(
                f"Request error: {error}. "
                f"Retrying in {wait} seconds."
            )

            time.sleep(wait)

    raise RuntimeError(
        "Wikimedia request failed after all retries."
    )


# --------------------------------------------------
# SEARCH WIKIMEDIA COMMONS
# --------------------------------------------------

def search_commons(query):

    candidates = []

    for search_query in build_search_queries(query):

        print(f"Commons search: {search_query}")

        params = {
            "action": "query",
            "format": "json",
            "generator": "search",
            "gsrsearch": search_query,
            "gsrnamespace": 6,
            "gsrlimit": MAX_SEARCH_RESULTS,
            "prop": "imageinfo",
            "iiprop": "url|size|mime|extmetadata",
            "iiurlwidth": 1600
        }

        response = request_with_retry(params=params)

        data = response.json()

        if "error" in data:
            raise RuntimeError(
                "Wikimedia API error: "
                + str(data["error"])
            )

        pages = (
            data.get("query", {})
            .get("pages", {})
        )

        for page in pages.values():

            image_info = page.get("imageinfo", [])

            if not image_info:
                continue

            info = image_info[0]
            metadata = info.get("extmetadata", {})

            license_name = metadata.get(
                "LicenseShortName", {}
            ).get("value", "")

            if not license_is_allowed(license_name):
                continue

            mime = info.get("mime", "")

            if mime not in (
                "image/jpeg",
                "image/png",
                "image/webp"
            ):
                continue

            candidate = {
                "title": page.get("title", ""),
                "description": metadata.get(
                    "ImageDescription", {}
                ).get("value", ""),
                "author": metadata.get(
                    "Artist", {}
                ).get("value", "Unknown"),
                "license": license_name,
                "license_url": metadata.get(
                    "LicenseUrl", {}
                ).get("value", ""),
                "source_url": info.get("descriptionurl", ""),
                "download_url": info.get("url", ""),
                "mime": mime,
                "width": info.get("width", 0),
                "height": info.get("height", 0)
            }

            candidates.append(candidate)

        # Respect Wikimedia request limits.
        time.sleep(SEARCH_DELAY)

    # Remove duplicates.
    unique = {}
    for candidate in candidates:
        unique[candidate["title"]] = candidate

    return list(unique.values())


# --------------------------------------------------
# RELEVANCE SCORING
# --------------------------------------------------

def relevance_score(candidate, query):

    query_words = set(keywords(query))

    title_words = set(
        keywords(candidate.get("title", ""))
    )

    description_words = set(
        keywords(candidate.get("description", ""))
    )

    matched_title = query_words.intersection(title_words)
    matched_description = query_words.intersection(
        description_words
    )

    # Title matches are stronger than description matches.
    score = (
        len(matched_title) * 3
        + len(matched_description)
    )

    return score, matched_title, matched_description


def select_candidate(candidates, query):

    ranked = []

    for candidate in candidates:

        score, title_matches, description_matches = (
            relevance_score(candidate, query)
        )

        candidate["relevance_score"] = score

        print(
            f"Candidate: {candidate['title']} | "
            f"Score: {score} | "
            f"Title matches: {sorted(title_matches)}"
        )

        # Require at least two meaningful matching terms.
        # A title match is preferred.
        if len(title_matches) >= 1 and score >= 3:
            ranked.append(candidate)

    if not ranked:
        return None

    ranked.sort(
        key=lambda item: (
            item["relevance_score"],
            item["width"] * item["height"]
        ),
        reverse=True
    )

    return ranked[0]


# --------------------------------------------------
# DOWNLOAD AND VERIFY IMAGE
# --------------------------------------------------

def download_image(candidate, output_path):

    response = request_with_retry(
        url=candidate["download_url"]
    )

    image_data = response.content

    try:

        image = Image.open(BytesIO(image_data))
        image.verify()

        image = Image.open(BytesIO(image_data))
        image = ImageOps.exif_transpose(image).convert("RGB")

        width, height = image.size

        if width < MIN_WIDTH or height < MIN_HEIGHT:
            print(
                f"Rejected image dimensions: {width}x{height}"
            )
            return False

        image.save(
            output_path,
            format="JPEG",
            quality=92,
            optimize=True
        )

        return True

    except Exception as error:

        print(f"Invalid image: {error}")
        return False


# --------------------------------------------------
# SAVE PROGRESS
# --------------------------------------------------

def save_progress(manifest):

    with open(
        MANIFEST_FILE,
        "w",
        encoding="utf-8"
    ) as file:

        json.dump(
            manifest,
            file,
            indent=2,
            ensure_ascii=False
        )

    with open(
        ATTRIBUTION_FILE,
        "w",
        encoding="utf-8"
    ) as file:

        file.write(
            "IMAGE ATTRIBUTION AND LICENSE INFORMATION\n"
        )

        file.write("=" * 55 + "\n\n")

        for item in manifest:

            file.write(
                f"Scene: {item['scene_number']}\n"
            )

            file.write(
                f"Image: {item['title']}\n"
            )

            file.write(
                f"Author: {item['author']}\n"
            )

            file.write(
                f"License: {item['license']}\n"
            )

            file.write(
                f"License URL: {item['license_url']}\n"
            )

            file.write(
                f"Source: {item['source_url']}\n"
            )

            file.write(
                f"Search query: {item['search_query']}\n"
            )

            file.write("\n" + "-" * 55 + "\n\n")


# --------------------------------------------------
# MAIN
# --------------------------------------------------

def main():

    OUTPUT_DIR.mkdir(
        parents=True,
        exist_ok=True
    )

    scenes = load_story()

    print(f"Total scenes: {len(scenes)}")

    manifest = []

    for index, scene in enumerate(scenes, start=1):

        print("\n" + "=" * 60)
        print(f"Processing scene {index}/{len(scenes)}")

        title = scene.get("title", f"Scene {index}")

        print(f"Scene title: {title}")

        output_path = OUTPUT_DIR / (
            f"scene_{index:02d}.jpg"
        )

        query = get_scene_query(scene)

        print(f"Search query: {query}")

        candidates = search_commons(query)

        print(
            f"Total unique licensed candidates: "
            f"{len(candidates)}"
        )

        selected = select_candidate(
            candidates,
            query
        )

        if selected is None:

            raise RuntimeError(
                f"No sufficiently relevant licensed image "
                f"found for scene {index}: {title}. "
                f"Search query: {query}. "
                f"Please review this scene manually rather "
                f"than publishing an unrelated image."
            )

        print(
            "Selected image: "
            + selected["title"]
        )

        print(
            "Relevance score: "
            + str(selected["relevance_score"])
        )

        downloaded = download_image(
            selected,
            output_path
        )

        if not downloaded:

            raise RuntimeError(
                f"Selected image failed validation "
                f"for scene {index}: {title}"
            )

        record = {
            "scene_number": index,
            "scene_title": title,
            "search_query": query,
            "title": selected["title"],
            "author": selected["author"],
            "license": selected["license"],
            "license_url": selected["license_url"],
            "description": selected["description"],
            "source_url": selected["source_url"],
            "download_url": selected["download_url"],
            "mime": selected["mime"],
            "width": selected["width"],
            "height": selected["height"],
            "relevance_score": selected["relevance_score"],
            "local_file": str(output_path.relative_to(ROOT))
        }

        manifest.append(record)

        # Save after every completed scene.
        save_progress(manifest)

        print(
            f"Scene {index} image saved successfully."
        )

        time.sleep(SCENE_DELAY)

    print("\n" + "=" * 60)
    print("IMAGE DOWNLOAD COMPLETED")
    print(f"Images downloaded: {len(manifest)}")
    print(f"Manifest: {MANIFEST_FILE}")
    print(f"Attribution: {ATTRIBUTION_FILE}")


if __name__ == "__main__":
    main()
