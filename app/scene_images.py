
import json
import os
import re
import time
from pathlib import Path
from urllib.parse import urlparse

import requests
from PIL import Image, UnidentifiedImageError


# ---------------------------------------------------------
# Configuration
# ---------------------------------------------------------

API_URL = "https://commons.wikimedia.org/w/api.php"

OUTPUT_DIR = Path("output/scene_images")
MANIFEST_FILE = OUTPUT_DIR / "manifest.json"
MISSING_FILE = OUTPUT_DIR / "missing_scenes.json"
ATTRIBUTION_FILE = OUTPUT_DIR / "attribution.txt"

STORY_FILE = Path("output/story/story.json")

MIN_WIDTH = 1280
MIN_HEIGHT = 720
MAX_DOWNLOAD_BYTES = 30 * 1024 * 1024

SEARCH_LIMIT = 15
MAX_RETRIES = 5
REQUEST_TIMEOUT = 35

HEADERS = {
    "User-Agent": (
        "TamilTrendYouTube/1.0 "
        "(educational and creative media project; "
        "contact: project-maintainer)"
    )
}

SESSION = requests.Session()
SESSION.headers.update(HEADERS)


# These are words describing camera, mood, lighting, or action.
# They should not be used as image-search subjects.
STOPWORDS = set("""
a an the and or but of to in on at by for from with without
is are was were be been being this that these those it its
as into over under through across during while when where
who which what their his her they them he she we you i
scene shot camera view angle lens frame focus perspective
wide close medium macro extreme overhead eye level low high
front rear side background foreground composition
cinematic realistic photorealistic ultra hyper detailed
beautiful dramatic emotional mysterious magical fantasy
atmospheric atmosphere lighting light dark glowing bright
shadow shadows silhouette action dynamic movement moving
looking holding held flying running walking standing sitting
appears appearing shows showing filled full empty
ancient old new golden silver amber indigo
delicate intricate ornate vibrant soft warm cold
""".split())


# Do not use ambiguous single words as substitute search terms.
# Add new phrases only when they describe a real visual subject.
SUBJECT_ALIASES = {
    "research laboratory": "research laboratory interior",
    "laboratory": "laboratory interior",
    "kolli hills": "Kolli Hills landscape",
    "evergreen jungle": "evergreen forest",
    "misty jungle": "misty forest",
    "ceramic mug": "ceramic mug",
    "carved wooden puzzle": "carved wooden puzzle",
    "temple": "Indian temple architecture",
    "ancient temple": "ancient Indian temple",
    "waterfall": "waterfall landscape",
    "mountain": "mountain landscape",
    "forest": "forest landscape",
    "village": "traditional village",
    "castle": "medieval castle",
    "cave": "rock cave",
    "coastline": "rocky coastline",
    "coast": "coastline landscape",
    "roof": "traditional tiled roof",
    "terracotta": "terracotta tiles",
    "tea": "tea cup",
    "mug": "ceramic mug",
    "bridge": "stone bridge",
    "palace": "Indian palace architecture",
    "library": "historic library interior",
}


# ---------------------------------------------------------
# Text helpers
# ---------------------------------------------------------

def clean_text(value):
    if not value:
        return ""

    value = str(value)
    value = re.sub(r"<[^>]+>", " ", value)
    value = re.sub(r"[^a-zA-Z0-9\s-]", " ", value)
    value = re.sub(r"\s+", " ", value)

    return value.strip()


def normalise(value):
    return clean_text(value).lower()


def extract_subject_terms(value):
    """
    Extract likely subject words.
    Camera, action, mood and lighting words are removed.
    """

    words = normalise(value).split()

    result = []

    for word in words:
        if len(word) < 3:
            continue

        if word in STOPWORDS:
            continue

        if word not in result:
            result.append(word)

    return result[:4]


def get_scene_search_query(scene):
    """
    Prefer a dedicated search query generated for the scene.
    Otherwise use a conservative extraction from its visual prompt.
    """

    dedicated = (
        scene.get("image_search_query")
        or scene.get("visual_subject")
        or scene.get("search_keywords")
    )

    if isinstance(dedicated, list):
        dedicated = " ".join(str(x) for x in dedicated)

    if dedicated:
        dedicated = clean_text(dedicated)

        # Keep only a short, subject-focused query.
        terms = extract_subject_terms(dedicated)

        if 1 <= len(terms) <= 4:
            return " ".join(terms)

    prompt = (
        scene.get("visual_prompt_english")
        or scene.get("visual_prompt")
        or ""
    )

    terms = extract_subject_terms(prompt)

    if len(terms) < 2:
        return ""

    return " ".join(terms[:3])


def build_search_queries(query):
    """
    Only create searches from actual subject terms.
    Never search using the last word of a prompt.
    """

    terms = extract_subject_terms(query)

    if not terms:
        return []

    queries = []

    # Try the complete subject phrase first.
    queries.append(" ".join(terms))

    # Try a known subject alias if available.
    normalised_query = " ".join(terms)

    for key, alias in SUBJECT_ALIASES.items():
        key_terms = extract_subject_terms(key)

        if key_terms and all(
            term in normalised_query.split()
            for term in key_terms
        ):
            alias_terms = extract_subject_terms(alias)

            if len(alias_terms) >= 2:
                alias_query = " ".join(alias_terms[:3])

                if alias_query not in queries:
                    queries.append(alias_query)

            break

    return queries[:2]


# ---------------------------------------------------------
# Story loading
# ---------------------------------------------------------

def load_story():
    if not STORY_FILE.exists():
        raise FileNotFoundError(
            f"Story file not found: {STORY_FILE}"
        )

    with open(STORY_FILE, "r", encoding="utf-8") as file:
        story = json.load(file)

    scenes = story.get("scenes")

    if not isinstance(scenes, list) or not scenes:
        raise ValueError(
            "story.json must contain a non-empty 'scenes' array."
        )

    return scenes


# ---------------------------------------------------------
# HTTP handling
# ---------------------------------------------------------

def request_with_retry(url, params=None, stream=False):
    for attempt in range(1, MAX_RETRIES + 1):
        try:
            response = SESSION.get(
                url,
                params=params,
                timeout=REQUEST_TIMEOUT,
                stream=stream
            )

            if response.status_code == 429:
                retry_after = response.headers.get("Retry-After")

                try:
                    wait_seconds = int(retry_after)
                except (TypeError, ValueError):
                    wait_seconds = 10 * attempt

                wait_seconds = min(90, max(5, wait_seconds))

                print(
                    f"HTTP 429 rate limit. "
                    f"Waiting {wait_seconds} seconds "
                    f"(attempt {attempt}/{MAX_RETRIES})."
                )

                response.close()
                time.sleep(wait_seconds)
                continue

            if response.status_code in (502, 503, 504):
                wait_seconds = min(60, 5 * attempt)

                print(
                    f"Temporary server error "
                    f"{response.status_code}. "
                    f"Retrying in {wait_seconds}s."
                )

                response.close()
                time.sleep(wait_seconds)
                continue

            response.raise_for_status()
            return response

        except requests.RequestException as error:
            print(
                f"Request error on attempt "
                f"{attempt}/{MAX_RETRIES}: {error}"
            )

            if attempt == MAX_RETRIES:
                break

            time.sleep(min(60, 5 * attempt))

    return None


# ---------------------------------------------------------
# Licence verification
# ---------------------------------------------------------

def get_metadata_value(metadata, key):
    item = metadata.get(key, {})

    if isinstance(item, dict):
        return clean_text(item.get("value", ""))

    return clean_text(item)


def license_is_allowed(metadata):
    licence = get_metadata_value(
        metadata, "LicenseShortName"
    ).lower()

    usage = get_metadata_value(
        metadata, "UsageTerms"
    ).lower()

    combined = f"{licence} {usage}"

    # Explicitly reject non-commercial and no-derivatives licences.
    if "noncommercial" in combined or "non-commercial" in combined:
        return False

    if "no derivatives" in combined or "no-derivatives" in combined:
        return False

    allowed_terms = (
        "cc0",
        "cc by",
        "cc-by",
        "cc by-sa",
        "cc-by-sa",
        "public domain",
        "public domain mark",
        "pdm",
    )

    return any(term in combined for term in allowed_terms)


# ---------------------------------------------------------
# Wikimedia search
# ---------------------------------------------------------

def search_commons(query):
    params = {
        "action": "query",
        "format": "json",
        "generator": "search",
        "gsrsearch": f"filetype:bitmap {query}",
        "gsrnamespace": 6,
        "gsrlimit": SEARCH_LIMIT,
        "prop": "imageinfo",
        "iiprop": "url|extmetadata",
        "iiurlwidth": 1920,
    }

    response = request_with_retry(API_URL, params=params)

    if response is None:
        print(f"Search failed: {query}")
        return []

    try:
        data = response.json()
    except ValueError:
        print("Wikimedia returned invalid JSON.")
        return []

    pages = data.get("query", {}).get("pages", {})

    candidates = []

    for page in pages.values():
        title = clean_text(page.get("title", ""))

        image_info = page.get("imageinfo", [])

        if not image_info:
            continue

        info = image_info[0]
        metadata = info.get("extmetadata", {})

        if not license_is_allowed(metadata):
            continue

        image_url = info.get("thumburl") or info.get("url")

        if not image_url:
            continue

        if not image_url.startswith("https://"):
            continue

        candidates.append({
            "title": title,
            "url": image_url,
            "original_url": info.get("descriptionurl", ""),
            "metadata": metadata,
            "width": info.get("thumbwidth", info.get("width", 0)),
            "height": info.get("thumbheight", info.get("height", 0)),
        })

    return candidates


# ---------------------------------------------------------
# Relevance checking
# ---------------------------------------------------------

def candidate_relevance(candidate, query):
    """
    Conservative matching:
    - Every subject term must appear in title or description.
    - At least one subject term must appear in the title.
    - A single vague word is not sufficient.
    """

    terms = extract_subject_terms(query)

    if not terms:
        return 0

    title = normalise(candidate.get("title", ""))
    metadata = candidate.get("metadata", {})

    description = normalise(
        get_metadata_value(metadata, "ImageDescription")
    )

    combined = f"{title} {description}"

    if len(terms) >= 2:
        if not all(term in combined for term in terms):
            return 0
    else:
        # One-word searches must match the file title itself.
        if terms[0] not in title.split():
            return 0

    title_matches = sum(
        1 for term in terms if term in title
    )

    description_matches = sum(
        1 for term in terms if term in description
    )

    if title_matches == 0:
        return 0

    return (title_matches * 5) + description_matches


def select_candidate(candidates, query, used_titles):
    ranked = []

    for candidate in candidates:
        title = candidate["title"]

        if title in used_titles:
            continue

        score = candidate_relevance(candidate, query)

        if score > 0:
            ranked.append((score, candidate))

    if not ranked:
        return None

    ranked.sort(
        key=lambda item: item[0],
        reverse=True
    )

    return ranked[0][1]


# ---------------------------------------------------------
# Image download and validation
# ---------------------------------------------------------

def download_image(candidate, destination):
    response = request_with_retry(
        candidate["url"],
        stream=True
    )

    if response is None:
        return False

    try:
        content_type = response.headers.get(
            "Content-Type", ""
        ).lower()

        if not content_type.startswith("image/"):
            print(
                f"Rejected non-image content: {content_type}"
            )
            return False

        content = bytearray()

        for chunk in response.iter_content(chunk_size=65536):
            if not chunk:
                continue

            content.extend(chunk)

            if len(content) > MAX_DOWNLOAD_BYTES:
                print("Image exceeds maximum download size.")
                return False

        if not content:
            return False

        temporary_file = destination.with_suffix(".download")

        with open(temporary_file, "wb") as file:
            file.write(content)

        try:
            with Image.open(temporary_file) as image:
                image.verify()

            with Image.open(temporary_file) as image:
                width, height = image.size

                if width < MIN_WIDTH or height < MIN_HEIGHT:
                    print(
                        f"Rejected low-resolution image: "
                        f"{width}x{height}"
                    )
                    temporary_file.unlink(missing_ok=True)
                    return False

                image = image.convert("RGB")
                image.save(
                    destination,
                    "JPEG",
                    quality=92,
                    optimize=True
                )

            temporary_file.unlink(missing_ok=True)
            return True

        except (UnidentifiedImageError, OSError) as error:
            print(f"Invalid image file: {error}")
            temporary_file.unlink(missing_ok=True)
            return False

    finally:
        response.close()


# ---------------------------------------------------------
# Attribution
# ---------------------------------------------------------

def attribution_text(candidate):
    metadata = candidate.get("metadata", {})

    artist = get_metadata_value(metadata, "Artist")
    credit = get_metadata_value(metadata, "Credit")
    licence = get_metadata_value(metadata, "LicenseShortName")
    licence_url = get_metadata_value(metadata, "LicenseUrl")

    return (
        f"Title: {candidate.get('title', '')}\n"
        f"Artist: {artist or 'Not supplied'}\n"
        f"Credit: {credit or 'Not supplied'}\n"
        f"Licence: {licence or 'Not supplied'}\n"
        f"Licence URL: {licence_url or 'Not supplied'}\n"
        f"Source: {candidate.get('original_url', '')}\n"
    )


# ---------------------------------------------------------
# Main processing
# ---------------------------------------------------------

def main():
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    scenes = load_story()

    print(f"Total scenes: {len(scenes)}")

    successful_images = []
    missing_scenes = []
    attribution_entries = []

    used_titles = set()

    for index, scene in enumerate(scenes, start=1):
        scene_title = (
            scene.get("title")
            or scene.get("scene_title")
            or f"Scene {index}"
        )

        query = get_scene_search_query(scene)

        print()
        print(f"Processing scene {index}/{len(scenes)}")
        print(f"Scene title: {scene_title}")
        print(f"Search query: {query or '[no reliable query]'}")

        if not query:
            missing_scenes.append({
                "scene_number": index,
                "scene_title": scene_title,
                "reason": "No reliable subject keywords found",
            })
            continue

        selected = None

        for search_query in build_search_queries(query):
            print(f"Searching Wikimedia: {search_query}")

            candidates = search_commons(search_query)

            print(
                f"Licence-approved candidates: "
                f"{len(candidates)}"
            )

            candidate = select_candidate(
                candidates,
                search_query,
                used_titles
            )

            if candidate:
                selected = candidate
                break

            # Allow the Commons API a short pause.
            time.sleep(3)

        if not selected:
            print("No sufficiently relevant image. Skipping scene.")

            missing_scenes.append({
                "scene_number": index,
                "scene_title": scene_title,
                "search_query": query,
                "reason": "No sufficiently relevant licensed image found",
            })

            continue

        destination = OUTPUT_DIR / f"scene_{index:02d}.jpg"

        print(f"Selected: {selected['title']}")

        if not download_image(selected, destination):
            print("Download or image validation failed.")

            missing_scenes.append({
                "scene_number": index,
                "scene_title": scene_title,
                "search_query": query,
                "selected_title": selected["title"],
                "reason": "Download or image validation failed",
            })

            continue

        used_titles.add(selected["title"])

        successful_images.append({
            "scene_number": index,
            "scene_title": scene_title,
            "search_query": query,
            "image_file": str(destination),
            "source_title": selected["title"],
            "source_url": selected["original_url"],
            "license": get_metadata_value(
                selected["metadata"], "LicenseShortName"
            ),
            "width": selected["width"],
            "height": selected["height"],
        })

        attribution_entries.append(
            f"SCENE {index}\n{attribution_text(selected)}"
        )

        print(f"Saved: {destination}")

        # Be polite to Wikimedia Commons.
        time.sleep(3)

    with open(
        MANIFEST_FILE, "w", encoding="utf-8"
    ) as file:
        json.dump(
            successful_images,
            file,
            ensure_ascii=False,
            indent=2
        )

    with open(
        MISSING_FILE, "w", encoding="utf-8"
    ) as file:
        json.dump(
            missing_scenes,
            file,
            ensure_ascii=False,
            indent=2
        )

    with open(
        ATTRIBUTION_FILE, "w", encoding="utf-8"
    ) as file:
        file.write(
            "\n\n".join(attribution_entries)
        )

    print()
    print("=" * 55)
    print("SCENE IMAGE SEARCH SUMMARY")
    print("=" * 55)
    print(f"Total scenes: {len(scenes)}")
    print(f"Images downloaded: {len(successful_images)}")
    print(f"Scenes skipped: {len(missing_scenes)}")
    print(f"Manifest: {MANIFEST_FILE}")
    print(f"Missing report: {MISSING_FILE}")
    print(f"Attribution: {ATTRIBUTION_FILE}")

    if missing_scenes:
        print()
        print("Some scenes need better search keywords.")
        print("Check missing_scenes.json before continuing.")

    print("=" * 55)


if __name__ == "__main__":
    main()
