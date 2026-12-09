
import json
import random
import re
import time
from io import BytesIO
from pathlib import Path
from urllib.parse import unquote

import requests
from PIL import Image, ImageOps


# ============================================================
# CONFIGURATION
# ============================================================

ROOT = Path(__file__).resolve().parent.parent

STORY_FILE = ROOT / "output" / "story" / "story.json"
OUTPUT_DIR = ROOT / "output" / "scene_images"

MANIFEST_FILE = OUTPUT_DIR / "manifest.json"
ATTRIBUTION_FILE = OUTPUT_DIR / "attribution.txt"

COMMONS_API = "https://commons.wikimedia.org/w/api.php"

USER_AGENT = (
    "TamilTrendYouTubeAutomation/1.0 "
    "(Python automated image downloader)"
)

MIN_WIDTH = 1280
MIN_HEIGHT = 720

MAX_RETRIES = 7
REQUEST_TIMEOUT = 60

MAX_SEARCH_RESULTS = 25

SEARCH_DELAY = 8
DOWNLOAD_DELAY = 10
SCENE_DELAY = 5

THUMBNAIL_WIDTH = 1600


# ============================================================
# WORD FILTERS
# ============================================================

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
    "scene",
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
    "revealing", "surrounded", "illuminated",
    "inside", "outside", "scene",
}

# These words alone are not enough to prove relevance.
GENERIC_MATCH_TERMS = {
    "interior",
    "exterior",
    "wooden",
    "building",
    "structure",
    "view",
    "landscape",
    "nature",
    "beautiful",
    "ancient",
    "historic",
    "historical",
    "old",
    "new",
    "dark",
    "light",
    "large",
    "small",
    "road",
    "mountain",
    "forest",
    "village",
    "house",
    "temple",
    "stone",
    "wall",
    "door",
    "sky",
    "water",
    "river",
    "tree",
    "trees",
    "cloud",
    "clouds",
}


# ============================================================
# TEXT PROCESSING
# ============================================================

def clean_text(value):

    if not value:
        return ""

    value = unquote(str(value))
    value = re.sub(r"<[^>]+>", " ", value)
    value = value.replace("_", " ")

    value = re.sub(
        r"[^a-zA-Z0-9\s-]",
        " ",
        value
    )

    value = re.sub(r"\s+", " ", value)

    return value.strip().lower()


def remove_camera_terms(value):

    value = clean_text(value)

    for term in sorted(
        CAMERA_TERMS,
        key=len,
        reverse=True
    ):

        value = re.sub(
            r"\b" + re.escape(term) + r"\b",
            " ",
            value
        )

    return re.sub(r"\s+", " ", value).strip()


def keywords(value):

    value = remove_camera_terms(value)

    words = re.findall(
        r"[a-z]{3,}",
        value
    )

    result = []

    for word in words:

        if (
            word not in STOPWORDS
            and word not in result
        ):
            result.append(word)

    return result


# ============================================================
# LOAD STORY
# ============================================================

def load_story():

    if not STORY_FILE.exists():

        raise FileNotFoundError(
            f"Story file not found: {STORY_FILE}"
        )

    with open(
        STORY_FILE,
        "r",
        encoding="utf-8"
    ) as file:

        story = json.load(file)

    scenes = story.get("scenes", [])

    if not scenes:

        raise ValueError(
            "No scenes found in story.json"
        )

    return scenes


# ============================================================
# SEARCH QUERY GENERATION
# ============================================================

def get_scene_query(scene):

    title = scene.get("title", "")
    prompt = scene.get(
        "visual_prompt_english",
        ""
    )

    title_words = keywords(title)
    prompt_words = keywords(prompt)

    combined = []

    for word in title_words:

        if word not in combined:
            combined.append(word)

    for word in prompt_words:

        if word not in combined:
            combined.append(word)

    if len(combined) < 2:

        raise ValueError(
            "Not enough useful keywords for scene: "
            + str(title)
        )

    return " ".join(combined[:7])


def build_search_queries(query):

    words = query.split()

    queries = [
        "filetype:bitmap " + query
    ]

    if len(words) >= 4:

        narrower = "filetype:bitmap " + " ".join(
            words[:4]
        )

        if narrower not in queries:
            queries.append(narrower)

    return queries


# ============================================================
# LICENSE VALIDATION
# ============================================================

def license_is_allowed(license_name):

    if not license_name:
        return False

    value = clean_text(license_name)

    # Reject restrictive licenses.
    if (
        "noncommercial" in value
        or "non commercial" in value
        or "no derivatives" in value
        or "no-derivatives" in value
        or "cc by nc" in value
        or "cc-by-nc" in value
        or "cc by nd" in value
        or "cc-by-nd" in value
    ):
        return False

    if "cc0" in value:
        return True

    if "public domain" in value:
        return True

    if re.search(
        r"\bcc[- ]by(?:[- ]sa)?\b",
        value
    ):
        return True

    return False


# ============================================================
# HTTP REQUEST WITH EXPONENTIAL BACKOFF
# ============================================================

def request_with_retry(params=None, url=None):

    headers = {
        "User-Agent": USER_AGENT,
        "Accept": (
            "image/avif,image/webp,image/apng,"
            "image/jpeg,image/png,*/*"
        ),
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

            if response.status_code in (
                429, 502, 503, 504
            ):

                retry_after = response.headers.get(
                    "Retry-After"
                )

                if retry_after:

                    try:
                        wait = float(retry_after)

                    except ValueError:

                        wait = min(
                            300,
                            30 * (2 ** attempt)
                        )

                else:

                    wait = min(
                        300,
                        30 * (2 ** attempt)
                    )

                wait += random.uniform(2, 8)

                print(
                    f"HTTP {response.status_code}. "
                    f"Retry {attempt + 1}/{MAX_RETRIES}. "
                    f"Waiting {wait:.1f} seconds."
                )

                time.sleep(wait)

                continue

            response.raise_for_status()

            return response

        except requests.RequestException as error:

            if attempt == MAX_RETRIES - 1:

                print(
                    "Final request failure: "
                    + str(error)
                )

                raise

            wait = min(
                180,
                20 * (2 ** attempt)
            )

            print(
                f"Request error: {error}. "
                f"Retrying after {wait} seconds."
            )

            time.sleep(wait)

    raise RuntimeError(
        "Wikimedia request failed after all retries."
    )


# ============================================================
# WIKIMEDIA COMMONS SEARCH
# ============================================================

def search_commons(query):

    candidates = []

    search_queries = build_search_queries(query)

    for search_query in search_queries:

        print(
            f"Commons search: {search_query}"
        )

        params = {
            "action": "query",
            "format": "json",
            "generator": "search",
            "gsrsearch": search_query,
            "gsrnamespace": 6,
            "gsrlimit": MAX_SEARCH_RESULTS,
            "prop": "imageinfo",
            "iiprop": (
                "url|size|mime|extmetadata"
            ),
            "iiurlwidth": THUMBNAIL_WIDTH,
        }

        response = request_with_retry(
            params=params
        )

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

            image_info = page.get(
                "imageinfo",
                []
            )

            if not image_info:
                continue

            info = image_info[0]

            metadata = info.get(
                "extmetadata",
                {}
            )

            license_name = metadata.get(
                "LicenseShortName",
                {}
            ).get("value", "")

            if not license_is_allowed(
                license_name
            ):
                continue

            mime = info.get("mime", "")

            if mime not in (
                "image/jpeg",
                "image/png",
                "image/webp"
            ):
                continue

            thumbnail_url = info.get(
                "thumburl",
                ""
            )

            original_url = info.get(
                "url",
                ""
            )

            if not thumbnail_url and not original_url:
                continue

            candidate = {
                "title": page.get("title", ""),
                "description": metadata.get(
                    "ImageDescription",
                    {}
                ).get("value", ""),
                "author": metadata.get(
                    "Artist",
                    {}
                ).get(
                    "value",
                    "Unknown"
                ),
                "license": license_name,
                "license_url": metadata.get(
                    "LicenseUrl",
                    {}
                ).get("value", ""),
                "source_url": info.get(
                    "descriptionurl",
                    ""
                ),
                "download_url": original_url,
                "thumbnail_url": thumbnail_url,
                "mime": mime,
                "width": info.get("width", 0),
                "height": info.get("height", 0),
            }

            candidates.append(candidate)

        # Avoid rapid successive API requests.
        time.sleep(SEARCH_DELAY)

    unique = {}

    for candidate in candidates:

        unique[candidate["title"]] = candidate

    return list(unique.values())


# ============================================================
# RELEVANCE SCORING
# ============================================================

def relevance_score(candidate, query):

    query_words = set(keywords(query))

    title_words = set(
        keywords(candidate.get("title", ""))
    )

    description_words = set(
        keywords(candidate.get("description", ""))
    )

    title_matches = query_words.intersection(
        title_words
    )

    description_matches = query_words.intersection(
        description_words
    )

    score = (
        len(title_matches) * 4
        + len(description_matches)
    )

    return (
        score,
        title_matches,
        description_matches
    )


def select_candidate(candidates, query):

    ranked = []

    query_words = set(keywords(query))

    specific_words = (
        query_words - GENERIC_MATCH_TERMS
    )

    print(
        "Scene-specific keywords: "
        + ", ".join(sorted(specific_words))
    )

    for candidate in candidates:

        (
            score,
            title_matches,
            description_matches
        ) = relevance_score(
            candidate,
            query
        )

        candidate["relevance_score"] = score

        print(
            f"Candidate: {candidate['title']} | "
            f"Score: {score} | "
            f"Title matches: "
            f"{sorted(title_matches)}"
        )

        specific_title_matches = (
            title_matches.intersection(
                specific_words
            )
        )

        # Require at least two title matches.
        # At least one must be a scene-specific term.
        # This intentionally rejects weak matches.
        valid = (
            len(title_matches) >= 2
            and len(specific_title_matches) >= 1
            and score >= 8
        )

        if valid:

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


# ============================================================
# DOWNLOAD AND VERIFY IMAGE
# ============================================================

def download_image(candidate, output_path):

    image_url = (
        candidate.get("thumbnail_url")
        or candidate.get("download_url")
    )

    if not image_url:

        print("No image URL available.")
        return False

    print(
        "Selected image URL: "
        + image_url
    )

    print(
        f"Waiting {DOWNLOAD_DELAY} seconds "
        "before image download."
    )

    time.sleep(DOWNLOAD_DELAY)

    try:

        response = request_with_retry(
            url=image_url
        )

        image_data = response.content

        if not image_data:

            print("Downloaded file is empty.")
            return False

        image = Image.open(
            BytesIO(image_data)
        )

        image.verify()

        image = Image.open(
            BytesIO(image_data)
        )

        image = ImageOps.exif_transpose(
            image
        ).convert("RGB")

        width, height = image.size

        print(
            f"Actual image dimensions: "
            f"{width}x{height}"
        )

        if (
            width < MIN_WIDTH
            or height < MIN_HEIGHT
        ):

            print(
                "Rejected: insufficient resolution. "
                f"Required: {MIN_WIDTH}x{MIN_HEIGHT}."
            )

            return False

        image.save(
            output_path,
            format="JPEG",
            quality=92,
            optimize=True
        )

        print(
            f"Image successfully saved: {output_path}"
        )

        return True

    except Exception as error:

        print(
            "Image download failed: "
            + str(error)
        )

        return False


# ============================================================
# SAVE MANIFEST AND ATTRIBUTION
# ============================================================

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

        file.write("=" * 60 + "\n\n")

        for item in manifest:

            file.write(
                f"Scene: {item['scene_number']}\n"
            )

            file.write(
                f"Scene title: {item['scene_title']}\n"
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

            file.write(
                f"Local file: {item['local_file']}\n"
            )

            file.write("\n" + "-" * 60 + "\n\n")


# ============================================================
# MAIN PROCESS
# ============================================================

def main():

    OUTPUT_DIR.mkdir(
        parents=True,
        exist_ok=True
    )

    scenes = load_story()

    print(
        f"Total scenes: {len(scenes)}"
    )

    manifest = []

    for index, scene in enumerate(
        scenes,
        start=1
    ):

        print("\n" + "=" * 65)

        print(
            f"Processing scene {index}/{len(scenes)}"
        )

        title = scene.get(
            "title",
            f"Scene {index}"
        )

        print(
            f"Scene title: {title}"
        )

        output_path = OUTPUT_DIR / (
            f"scene_{index:02d}.jpg"
        )

        query = get_scene_query(scene)

        print(
            f"Search query: {query}"
        )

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
                f"No sufficiently relevant licensed "
                f"image found for scene {index}: {title}. "
                f"Search query: {query}. "
                "The script stopped rather than accepting "
                "an unrelated image."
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
                f"Image download or validation failed "
                f"for scene {index}: {title}. "
                "Check Wikimedia rate limits and image URL."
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
            "thumbnail_url": selected["thumbnail_url"],
            "mime": selected["mime"],
            "width": selected["width"],
            "height": selected["height"],
            "relevance_score": selected["relevance_score"],
            "local_file": str(
                output_path.relative_to(ROOT)
            ),
        }

        manifest.append(record)

        # Save progress after every successful scene.
        save_progress(manifest)

        print(
            f"Scene {index} completed successfully."
        )

        time.sleep(SCENE_DELAY)

    print("\n" + "=" * 65)

    print("ALL SCENE IMAGE DOWNLOADS COMPLETED")

    print(
        f"Images downloaded: {len(manifest)}"
    )

    print(
        f"Manifest: {MANIFEST_FILE}"
    )

    print(
        f"Attribution: {ATTRIBUTION_FILE}"
    )


if __name__ == "__main__":
    main()
