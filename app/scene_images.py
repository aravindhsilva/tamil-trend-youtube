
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
    "(automated image downloader)"
)

MIN_WIDTH = 1280
MIN_HEIGHT = 720

MAX_RETRIES = 7
REQUEST_TIMEOUT = 60

MAX_SEARCH_RESULTS = 30
THUMBNAIL_WIDTH = 2000

SEARCH_DELAY = 5
DOWNLOAD_DELAY = 5
SCENE_DELAY = 3


# ============================================================
# WORD FILTERS
# ============================================================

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
    "illuminated", "their", "them", "they",
    "scene", "visual", "image", "picture",
    "artwork", "digital", "quality", "resolution",
    "style", "composition", "atmosphere", "mood",
}

# Remove artistic, camera and lighting descriptions.
STYLE_WORDS = {
    "ultra", "hyper", "render", "realistic",
    "photorealistic", "cinematic", "detailed",
    "quality", "resolution", "lighting",
    "dramatic", "beautiful", "epic", "fantasy",
    "style", "visual", "artwork", "image",
    "picture", "illustration", "digital",
    "composition", "atmosphere", "mood",
    "weathered", "foreground", "background",
    "camera", "dimly", "lit", "vintage",
    "antique", "ornate", "mysterious",
    "magical", "dark", "glowing", "ancient",
    "bright", "soft", "warm", "cold",
    "shadowy", "moody", "highly", "intricate",
    "beautifully", "dramatically", "detailed",
    "wide", "close", "shot", "angle",
    "upward", "downward", "tilted",
}

GENERIC_TERMS = {
    "interior", "exterior", "wooden", "building",
    "structure", "view", "landscape", "nature",
    "beautiful", "ancient", "historic", "historical",
    "old", "new", "dark", "light", "large", "small",
    "road", "mountain", "forest", "village", "house",
    "temple", "stone", "wall", "door", "sky", "water",
    "river", "tree", "trees", "cloud", "clouds",
    "tamil", "nadu", "india", "indian",
}


# ============================================================
# SUBJECT ALTERNATIVES
# ============================================================

SUBJECT_ALTERNATIVES = {
    "workshop": [
        "blacksmith workshop",
        "carpenter workshop",
        "workshop tools",
        "artisan workshop",
        "traditional workshop",
    ],
    "mansion": [
        "historic mansion",
        "old manor house",
        "colonial mansion",
        "historic estate",
    ],
    "coastline": [
        "coastal beach",
        "seashore",
        "rocky coast",
        "coastal landscape",
    ],
    "coast": [
        "coastline",
        "beach",
        "seashore",
        "coastal landscape",
    ],
    "temple": [
        "Indian temple",
        "historic temple",
        "temple architecture",
        "Hindu temple",
    ],
    "forest": [
        "tropical forest",
        "dense jungle",
        "woodland",
        "rainforest",
    ],
    "village": [
        "rural village",
        "traditional village",
        "Indian village",
        "village houses",
    ],
    "castle": [
        "medieval castle",
        "historic fortress",
        "stone fortress",
    ],
    "cave": [
        "limestone cave",
        "underground cavern",
        "cave interior",
    ],
    "waterfall": [
        "tropical waterfall",
        "mountain waterfall",
        "waterfalls",
    ],
    "mountain": [
        "mountain landscape",
        "mountain road",
        "mountain scenery",
    ],
    "road": [
        "mountain road",
        "winding road",
        "country road",
    ],
    "palace": [
        "historic palace",
        "royal palace",
        "Indian palace",
    ],
    "library": [
        "historic library",
        "old library interior",
        "library bookshelves",
    ],
    "door": [
        "antique wooden door",
        "historic doorway",
        "wooden entrance door",
    ],
    "ship": [
        "historic sailing ship",
        "wooden ship",
        "old ship",
    ],
    "boat": [
        "fishing boat",
        "wooden boat",
        "traditional boat",
    ],
    "garden": [
        "historic garden",
        "botanical garden",
        "traditional garden",
    ],
    "bridge": [
        "historic bridge",
        "stone bridge",
        "wooden bridge",
    ],
    "cemetery": [
        "historic cemetery",
        "old graveyard",
        "cemetery monuments",
    ],
    "market": [
        "traditional market",
        "street market",
        "Indian market",
    ],
    "water": [
        "river landscape",
        "lake landscape",
        "water scenery",
    ],
    "temple": [
        "Indian temple",
        "historic temple",
        "temple architecture",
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


def keywords(value):

    value = clean_text(value)

    words = re.findall(
        r"[a-z]{3,}",
        value
    )

    result = []

    for word in words:

        if (
            word not in STOPWORDS
            and word not in STYLE_WORDS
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
# GENERATE SEARCH QUERY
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

    # Prefer meaningful words in the scene title.
    for word in title_words:

        if word not in combined:
            combined.append(word)

    # Add visual prompt keywords.
    for word in prompt_words:

        if word not in combined:
            combined.append(word)

    if not combined:

        raise ValueError(
            f"No useful search keywords for scene: {title}"
        )

    # Keep a short searchable phrase.
    return " ".join(combined[:6])


# ============================================================
# BUILD SEARCH QUERIES
# ============================================================

def build_search_queries(query):

    words = query.split()

    queries = []

    if not words:
        return queries

    # 1. Full query.
    queries.append(
        "filetype:bitmap " + query
    )

    # 2. Subject-focused query.
    subject_words = [
        word for word in words
        if word not in GENERIC_TERMS
    ]

    for word in subject_words:

        alternatives = SUBJECT_ALTERNATIVES.get(
            word,
            []
        )

        for alternative in alternatives[:3]:

            queries.append(
                "filetype:bitmap " + alternative
            )

        # Search only one main subject's alternatives.
        if alternatives:
            break

    # 3. Search using the final subject word.
    if words:

        queries.append(
            "filetype:bitmap " + words[-1]
        )

    # Remove duplicate queries.
    return list(dict.fromkeys(queries))[:5]


# ============================================================
# LICENSE VALIDATION
# ============================================================

def license_is_allowed(license_name):

    if not license_name:
        return False

    value = clean_text(license_name)

    # Reject non-commercial and no-derivatives licenses.
    restricted = [
        "noncommercial",
        "non commercial",
        "no derivatives",
        "no-derivatives",
        "cc by nc",
        "cc-by-nc",
        "cc by nd",
        "cc-by-nd",
    ]

    if any(term in value for term in restricted):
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
        ),
    }

    for attempt in range(1, MAX_RETRIES + 1):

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
                    f"Retry {attempt}/{MAX_RETRIES}. "
                    f"Waiting {wait:.1f} seconds."
                )

                time.sleep(wait)
                continue

            response.raise_for_status()

            return response

        except requests.RequestException as error:

            if attempt == MAX_RETRIES:
                raise

            wait = min(
                180,
                20 * (2 ** (attempt - 1))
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
# SEARCH WIKIMEDIA COMMONS
# ============================================================

def search_commons(query):

    candidates = []

    queries = build_search_queries(query)

    print(
        f"Search alternatives: {len(queries)}"
    )

    for search_query in queries:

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
                "height": info.get("height", 0),
            })

        print(
            f"Candidates collected so far: {len(candidates)}"
        )

        time.sleep(SEARCH_DELAY)

    unique = {}

    for candidate in candidates:
        unique[candidate["title"]] = candidate

    return list(unique.values())


# ============================================================
# RELEVANCE SCORING
# ============================================================

def expand_keywords(words):

    expanded = set(words)

    for word in words:

        alternatives = SUBJECT_ALTERNATIVES.get(
            word,
            []
        )

        for alternative in alternatives:
            expanded.update(keywords(alternative))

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

        all_matches = (
            title_matches | description_matches
        )

        subject_matches = (
            expanded_subjects.intersection(
                all_matches
            )
        )

        title_subject_matches = (
            expanded_subjects.intersection(
                title_matches
            )
        )

        print(
            f"Candidate: {candidate['title']} | "
            f"Score: {score} | "
            f"Matches: {sorted(all_matches)}"
        )

        # Require a meaningful subject match.
        # A generic word such as "wooden" is not enough.
        valid = (
            len(subject_matches) >= 1
            and score >= 3
        )

        if valid:

            candidate["relevance_score"] = score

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

    urls = []

    if candidate.get("thumbnail_url"):
        urls.append(candidate["thumbnail_url"])

    if candidate.get("download_url"):
        urls.append(candidate["download_url"])

    urls = list(dict.fromkeys(urls))

    if not urls:
        print("No image URL available.")
        return False

    for image_url in urls:

        print(
            "Trying image URL: "
            + image_url
        )

        time.sleep(DOWNLOAD_DELAY)

        try:

            response = request_with_retry(
                url=image_url
            )

            image_data = response.content

            if not image_data:
                print("Downloaded image is empty.")
                continue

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
                    "Image rejected: insufficient resolution."
                )

                continue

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
                f"Download attempt failed: {error}"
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
