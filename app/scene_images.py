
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
    "(Python requests image downloader)"
)

MIN_WIDTH = 1280
MIN_HEIGHT = 720

MAX_RETRIES = 7
REQUEST_TIMEOUT = 60

MAX_SEARCH_RESULTS = 25
THUMBNAIL_WIDTH = 2000

SEARCH_DELAY = 8
DOWNLOAD_DELAY = 10
SCENE_DELAY = 5


# ============================================================
# WORD FILTERS
# ============================================================

CAMERA_TERMS = [
    "wide angle", "wide shot", "close up", "close-up",
    "medium shot", "long shot", "low angle", "high angle",
    "eye level", "upward tilted", "downward tilted",
    "upward angle", "downward angle", "camera movement",
    "camera slowly", "camera pans", "camera zooms",
    "cinematic lighting", "dramatic lighting", "film still",
    "shot of", "view of", "looking at", "facing towards",
    "photorealistic", "realistic 3d", "3d render",
    "ultra detailed", "dramatic composition",
    "depth of field", "foreground", "background",
    "composition", "camera", "tilted", "upward",
    "downward", "angle", "cinematic", "realistic",
    "dramatic", "lighting", "render", "ultra",
    "detailed", "shot", "scene"
]

STOPWORDS = {
    "the", "and", "with", "from", "into", "onto",
    "over", "under", "near", "behind", "before",
    "after", "through", "where", "while", "when",
    "there", "their", "they", "them", "this",
    "that", "these", "those", "his", "her",
    "its", "our", "your", "who", "which", "what",
    "are", "was", "were", "been", "being",
    "have", "has", "had", "will", "would",
    "could", "should", "can", "may", "might",
    "must", "shall", "does", "did", "for",
    "but", "not", "all", "any", "one", "two",
    "three", "four", "five", "six", "seven",
    "eight", "nine", "ten", "very", "more",
    "most", "some", "many", "each", "every",
    "other", "another", "inside", "outside",
    "standing", "walking", "sitting", "appears",
    "appearing", "emerges", "shows", "showing",
    "reveals", "revealing", "surrounded",
    "illuminated", "beautiful", "magical",
    "mysterious", "fantasy", "fantastic",
    "ornate", "epic", "powerful", "file",
    "image", "picture", "visual", "artwork",
    "digital", "quality", "resolution", "style",
    "atmosphere", "mood"
}

# Words that should not independently prove relevance.
GENERIC_TERMS = {
    "interior", "exterior", "wooden", "building",
    "structure", "view", "landscape", "nature",
    "beautiful", "ancient", "historic", "historical",
    "old", "new", "dark", "light", "large", "small",
    "road", "mountain", "forest", "village", "house",
    "temple", "stone", "wall", "door", "sky", "water",
    "river", "tree", "trees", "cloud", "clouds",
    "tamil", "nadu", "india", "indian"
}

# Alternative terms for common visual subjects.
SYNONYMS = {
    "coastline": [
        "coast", "beach", "shore", "seashore",
        "seaside", "coastal"
    ],
    "coast": [
        "coastline", "beach", "shore", "seashore"
    ],
    "dawn": [
        "sunrise", "morning", "sunlight"
    ],
    "sunrise": [
        "dawn", "morning", "sunlight"
    ],
    "mountain": [
        "mountains", "peak", "hill", "highlands"
    ],
    "mountains": [
        "mountain", "peak", "hill", "highlands"
    ],
    "forest": [
        "woodland", "jungle", "trees"
    ],
    "village": [
        "hamlet", "rural", "settlement"
    ],
    "mansion": [
        "manor", "estate", "palace", "house"
    ],
    "temple": [
        "shrine", "sanctuary", "pagoda"
    ],
    "river": [
        "stream", "waterway"
    ],
    "waterfall": [
        "falls", "cascade"
    ],
    "desert": [
        "sand dunes", "dunes", "arid"
    ],
    "cave": [
        "cavern", "grotto"
    ],
    "castle": [
        "fortress", "fort", "palace"
    ],
    "ruins": [
        "ruined", "archaeological", "remains"
    ],
}


# ============================================================
# TEXT HELPERS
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
# STORY LOADING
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
# SCENE QUERY GENERATION
# ============================================================

def get_scene_query(scene):

    title = scene.get("title", "")
    prompt = scene.get(
        "visual_prompt_english",
        ""
    )

    ignored_terms = {
        "ultra", "render", "realistic",
        "photorealistic", "cinematic",
        "detailed", "quality", "resolution",
        "lighting", "dramatic", "beautiful",
        "epic", "fantasy", "style", "visual",
        "artwork", "image", "picture",
        "illustration", "digital", "composition",
        "atmosphere", "mood", "weathered",
        "foreground", "background", "camera"
    }

    combined = []

    for word in keywords(title) + keywords(prompt):

        if (
            word not in ignored_terms
            and word not in combined
        ):
            combined.append(word)

    if not combined:

        raise ValueError(
            f"No useful search keywords for scene: {title}"
        )

    return " ".join(combined[:6])


def build_search_queries(query):

    words = query.split()

    queries = []

    # Full query.
    queries.append(
        "filetype:bitmap " + query
    )

    # Shorter query.
    if len(words) >= 3:

        queries.append(
            "filetype:bitmap "
            + " ".join(words[:3])
        )

    # Search the subject using alternative terms.
    subject_words = [
        word for word in words
        if word not in GENERIC_TERMS
    ]

    for word in subject_words:

        alternatives = SYNONYMS.get(word, [])

        if alternatives:

            alternative_query = (
                "filetype:bitmap "
                + " ".join(alternatives[:2])
            )

            queries.append(alternative_query)

            break

    # Keep API traffic controlled.
    return list(dict.fromkeys(queries))[:3]


# ============================================================
# LICENSE VALIDATION
# ============================================================

def license_is_allowed(license_name):

    if not license_name:
        return False

    value = clean_text(license_name)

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
# HTTP REQUEST WITH RETRIES
# ============================================================

def request_with_retry(params=None, url=None):

    headers = {
        "User-Agent": USER_AGENT,
        "Accept": (
            "image/avif,image/webp,image/apng,"
            "image/jpeg,image/png,*/*"
        )
    }

    for attempt in range(1, 8):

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
                            30 * (2 ** (attempt - 1))
                        )

                else:

                    wait = min(
                        300,
                        30 * (2 ** (attempt - 1))
                    )

                wait += random.uniform(2, 8)

                print(
                    f"HTTP {response.status_code}. "
                    f"Retry {attempt}/7. "
                    f"Waiting {wait:.1f} seconds."
                )

                time.sleep(wait)
                continue

            response.raise_for_status()

            return response

        except requests.RequestException as error:

            if attempt == 7:
                raise

            wait = min(
                180,
                20 * (2 ** (attempt - 1))
            )

            print(
                f"Request error: {error}. "
                f"Retrying in {wait} seconds."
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

    for search_query in build_search_queries(query):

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
            "iiurlwidth": THUMBNAIL_WIDTH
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

            original_url = info.get("url", "")
            thumbnail_url = info.get("thumburl", "")

            if not original_url and not thumbnail_url:
                continue

            candidates.append({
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
                "source_url": info.get(
                    "descriptionurl", ""
                ),
                "download_url": original_url,
                "thumbnail_url": thumbnail_url,
                "mime": mime,
                "width": info.get("width", 0),
                "height": info.get("height", 0)
            })

        time.sleep(SEARCH_DELAY)

    unique = {}

    for candidate in candidates:
        unique[candidate["title"]] = candidate

    return list(unique.values())


# ============================================================
# SEMANTIC RELEVANCE
# ============================================================

def expand_keywords(words):

    expanded = set(words)

    for word in words:

        for synonym in SYNONYMS.get(word, []):

            expanded.update(
                keywords(synonym)
            )

    return expanded


def relevance_score(candidate, query):

    query_words = set(keywords(query))

    title_words = set(
        keywords(candidate.get("title", ""))
    )

    description_words = set(
        keywords(candidate.get("description", ""))
    )

    expanded = expand_keywords(query_words)

    title_matches = expanded.intersection(
        title_words
    )

    description_matches = expanded.intersection(
        description_words
    )

    title_score = len(title_matches) * 4
    description_score = len(description_matches)

    score = title_score + description_score

    return (
        score,
        title_matches,
        description_matches
    )


def select_candidate(candidates, query):

    ranked = []

    query_words = set(keywords(query))

    subject_words = (
        query_words - GENERIC_TERMS
    )

    expanded_subjects = expand_keywords(
        subject_words
    )

    print(
        "Subject keywords: "
        + ", ".join(sorted(subject_words))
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

        all_matches = (
            title_matches | description_matches
        )

        subject_matches = (
            expanded_subjects.intersection(
                all_matches
            )
        )

        print(
            f"Candidate: {candidate['title']} | "
            f"Score: {score} | "
            f"Matches: {sorted(all_matches)}"
        )

        # At least one subject-specific match is required.
        # Prefer a match in the image title.
        title_subject_matches = (
            expanded_subjects.intersection(
                title_matches
            )
        )

        valid = (
            len(subject_matches) >= 1
            and score >= 3
        )

        if valid:

            # Prefer candidates with subject matches in title.
            candidate["title_subject_matches"] = len(
                title_subject_matches
            )

            ranked.append(candidate)

    if not ranked:
        return None

    ranked.sort(
        key=lambda item: (
            item["title_subject_matches"],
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
        "Using image URL: "
        + image_url
    )

    print(
        f"Waiting {DOWNLOAD_DELAY} seconds "
        "before downloading."
    )

    time.sleep(DOWNLOAD_DELAY)

    try:

        response = request_with_retry(
            url=image_url
        )

        image_data = response.content

        if not image_data:
            print("Downloaded image is empty.")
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
            f"Actual dimensions: {width}x{height}"
        )

        if (
            width < MIN_WIDTH
            or height < MIN_HEIGHT
        ):

            print(
                "Image rejected: insufficient resolution."
            )

            return False

        image.save(
            output_path,
            format="JPEG",
            quality=92,
            optimize=True
        )

        print(
            f"Image saved: {output_path}"
        )

        return True

    except Exception as error:

        print(
            f"Image download failed: {error}"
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

            file.write(
                "\n" + "-" * 60 + "\n\n"
            )


# ============================================================
# MAIN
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
            f"Unique licensed candidates: "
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
                "No unrelated image was accepted."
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
                f"for scene {index}: {title}."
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
            )
        }

        manifest.append(record)

        # Save progress after each successful download.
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
