
import json
import re
import time
from pathlib import Path

import requests
from PIL import Image, UnidentifiedImageError


# =========================================================
# CONFIGURATION
# =========================================================

API_URL = "https://commons.wikimedia.org/w/api.php"

PROJECT_ROOT = Path(__file__).resolve().parents[1]

STORY_FILE = PROJECT_ROOT / "output" / "story" / "story.json"

OUTPUT_DIR = PROJECT_ROOT / "output" / "scene_images"

MANIFEST_FILE = OUTPUT_DIR / "manifest.json"
MISSING_FILE = OUTPUT_DIR / "missing_scenes.json"
ATTRIBUTION_FILE = OUTPUT_DIR / "attribution.txt"

MIN_WIDTH = 1280
MIN_HEIGHT = 720

MAX_DOWNLOAD_BYTES = 30 * 1024 * 1024

SEARCH_LIMIT = 30
MAX_RETRIES = 4
MAX_CANDIDATES_PER_QUERY = 10
REQUEST_TIMEOUT = 40

HEADERS = {
    "User-Agent": (
        "TamilTrendYouTube/1.1 "
        "(Wikimedia Commons image research project)"
    ),
    "Referer": "https://commons.wikimedia.org/",
}

SESSION = requests.Session()
SESSION.headers.update(HEADERS)


# =========================================================
# SEARCH FILTERS
# =========================================================

STOPWORDS = set("""
a an the and or but of to in on at by for from with
without is are was were be been being this that these
those it its as into over under through across during
while when where who which what their his her they
them he she we you i scene shot camera view angle lens
frame focus perspective wide close medium macro extreme
overhead eye level low high front rear side background
foreground composition cinematic realistic photorealistic
ultra hyper detailed beautiful dramatic emotional
mysterious magical atmospheric atmosphere lighting light
dark glowing bright shadow shadows silhouette action
dynamic movement moving looking holding held flying
running walking standing sitting appears appearing shows
showing filled full empty ancient old new golden silver
amber indigo delicate intricate ornate vibrant soft warm
cold
""".split())


# =========================================================
# TARGETED ALTERNATIVE SEARCHES
# =========================================================

SPECIAL_SEARCHES = {

    "antique workshop wooden chest": [
        "wooden chest",
        "antique wooden chest",
        "antique workshop",
    ],

    "parchment map": [
        "parchment map",
        "antique map",
        "old parchment",
    ],

    "ancient parchment map": [
        "parchment map",
        "antique map",
        "old parchment",
    ],

    "banyan tree stone gateway": [
        "banyan tree",
        "stone gateway",
        "temple gateway",
    ],

    "granite temple tower steps": [
        "granite temple",
        "stone temple tower",
        "temple steps",
    ],

    "antique hand mirror brass": [
        "brass hand mirror",
        "antique hand mirror",
        "antique mirror",
    ],

    # Scene 2
    "palm leaf manuscript symbols": [
        "palm leaf manuscript",
        "ola leaf manuscript",
        "palm leaf writing",
        "palm leaf book",
    ],

    # Scene 5
    "cave wall carvings stone": [
        "Hindu cave temple",
        "Indian rock cut cave",
        "cave temple carvings",
        "stone cave carvings",
    ],

    # Scene 18
    "archaeologists resting tree map": [
        "archaeological fieldwork",
        "archaeologists outdoors",
        "archaeologist fieldwork",
        "archaeological excavation",
    ],

    # Scene 20
    "candlelight room map": [
        "candlelit room",
        "old map candle",
        "candlelight interior",
        "antique map candle",
    ],
}


# =========================================================
# TEXT HELPERS
# =========================================================

def clean_text(value):

    if not value:
        return ""

    value = str(value)

    value = re.sub(r"<[^>]+>", " ", value)

    value = re.sub(
        r"[^a-zA-Z0-9\s-]",
        " ",
        value
    )

    value = re.sub(r"\s+", " ", value)

    return value.strip()


def normalise(value):

    return clean_text(value).lower()


def extract_subject_terms(value):

    words = normalise(value).split()

    result = []

    for word in words:

        if len(word) < 3:
            continue

        if word in STOPWORDS:
            continue

        if word not in result:
            result.append(word)

    return result[:6]


# =========================================================
# STORY LOADING
# =========================================================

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

    scenes = story.get("scenes")

    if not isinstance(scenes, list) or not scenes:

        raise RuntimeError(
            "Story must contain a non-empty scenes array."
        )

    return scenes


# =========================================================
# SCENE SEARCH QUERY
# =========================================================

def get_scene_search_query(scene):

    dedicated = (
        scene.get("image_search_query")
        or scene.get("visual_subject")
        or scene.get("search_keywords")
    )

    if isinstance(dedicated, list):

        dedicated = " ".join(
            str(item) for item in dedicated
        )

    if dedicated:

        return clean_text(dedicated)

    prompt = (
        scene.get("visual_prompt_english")
        or scene.get("visual_prompt")
        or ""
    )

    terms = extract_subject_terms(prompt)

    if len(terms) < 2:
        return ""

    return " ".join(terms[:3])


# =========================================================
# BUILD SEARCH QUERIES
# =========================================================

def build_search_queries(query):

    normalised = normalise(query)

    if normalised in SPECIAL_SEARCHES:

        queries = SPECIAL_SEARCHES[normalised]

    else:

        terms = extract_subject_terms(query)

        if len(terms) < 2:
            return []

        queries = [
            " ".join(terms),
            " ".join(terms[:2]),
        ]

    # Remove duplicate alternatives.
    result = []

    for item in queries:

        item = clean_text(item)

        if item and item.lower() not in [
            existing.lower() for existing in result
        ]:

            result.append(item)

    return result


# =========================================================
# HTTP REQUEST WITH RETRIES
# =========================================================

def request_with_retry(
    url,
    params=None,
    stream=False
):

    for attempt in range(1, MAX_RETRIES + 1):

        response = None

        try:

            response = SESSION.get(
                url,
                params=params,
                timeout=REQUEST_TIMEOUT,
                stream=stream
            )

            if response.status_code == 429:

                retry_after = response.headers.get(
                    "Retry-After"
                )

                try:
                    wait_seconds = int(retry_after)
                except (TypeError, ValueError):
                    wait_seconds = 10 * attempt

                wait_seconds = min(
                    90,
                    max(5, wait_seconds)
                )

                print(
                    f"Rate limited. Waiting {wait_seconds}s."
                )

                response.close()
                time.sleep(wait_seconds)
                continue

            if response.status_code in (502, 503, 504):

                wait_seconds = min(60, 5 * attempt)

                print(
                    f"Temporary HTTP {response.status_code}. "
                    f"Retrying in {wait_seconds}s."
                )

                response.close()
                time.sleep(wait_seconds)
                continue

            # Do not repeatedly retry permanent HTTP errors.
            if response.status_code in (400, 401, 403, 404):

                print(
                    f"Permanent HTTP error: "
                    f"{response.status_code}"
                )

                response.close()
                return None

            response.raise_for_status()

            return response

        except requests.RequestException as error:

            if response is not None:
                response.close()

            print(
                f"Request error: {error}. "
                f"Attempt {attempt}/{MAX_RETRIES}"
            )

            if attempt < MAX_RETRIES:
                time.sleep(min(30, 5 * attempt))

    return None


# =========================================================
# LICENCE CHECK
# =========================================================

def get_metadata_value(metadata, key):

    item = metadata.get(key, {})

    if isinstance(item, dict):

        return clean_text(
            item.get("value", "")
        )

    return clean_text(item)


def license_is_allowed(metadata):

    licence = get_metadata_value(
        metadata,
        "LicenseShortName"
    ).lower()

    usage = get_metadata_value(
        metadata,
        "UsageTerms"
    ).lower()

    combined = f"{licence} {usage}"

    if (
        "noncommercial" in combined
        or "non-commercial" in combined
        or "no derivatives" in combined
        or "no-derivatives" in combined
    ):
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

    return any(
        term in combined
        for term in allowed_terms
    )


# =========================================================
# WIKIMEDIA COMMONS SEARCH
# =========================================================

def search_commons(query):

    print(f"Wikimedia search: {query}")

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

    response = request_with_retry(
        API_URL,
        params=params
    )

    if response is None:
        print("Wikimedia search failed.")
        return []

    try:

        data = response.json()

    except ValueError:

        print("Invalid Wikimedia JSON response.")
        return []

    finally:

        response.close()

    pages = (
        data.get("query", {})
        .get("pages", {})
    )

    candidates = []

    for page in pages.values():

        title = clean_text(
            page.get("title", "")
        )

        image_info = page.get(
            "imageinfo", []
        )

        if not image_info:
            continue

        info = image_info[0]

        metadata = info.get(
            "extmetadata", {}
        )

        if not license_is_allowed(metadata):
            continue

        thumbnail_url = info.get("thumburl")
        original_image_url = info.get("url")

        if not thumbnail_url and not original_image_url:
            continue

        candidates.append({

            "title": title,

            "url": thumbnail_url or original_image_url,

            "original_image_url": original_image_url,

            "original_url": info.get(
                "descriptionurl", ""
            ),

            "metadata": metadata,

            "width": info.get("width", 0),

            "height": info.get("height", 0),

        })

    print(
        f"Licence-approved candidates: {len(candidates)}"
    )

    return candidates


# =========================================================
# RELEVANCE CHECK
# =========================================================

def candidate_relevance(candidate, query):

    terms = extract_subject_terms(query)

    if len(terms) < 2:
        return 0

    title = normalise(
        candidate.get("title", "")
    )

    metadata = candidate.get(
        "metadata", {}
    )

    description = normalise(
        get_metadata_value(
            metadata,
            "ImageDescription"
        )
    )

    title_matches = [
        term for term in terms
        if term in title
    ]

    description_matches = [
        term for term in terms
        if term in description
    ]

    all_matches = set(
        title_matches + description_matches
    )

    # Require at least two subject matches.
    if len(all_matches) < 2:
        return 0

    # At least one subject must appear in the title.
    if not title_matches:
        return 0

    return (
        len(title_matches) * 5
        + len(description_matches)
    )


# =========================================================
# RANK ALL SUITABLE CANDIDATES
# =========================================================

def rank_candidates(
    candidates,
    query,
    used_titles
):

    ranked = []

    for candidate in candidates:

        title = candidate["title"]

        if title in used_titles:
            continue

        score = candidate_relevance(
            candidate,
            query
        )

        if score > 0:

            ranked.append({
                "score": score,
                "candidate": candidate
            })

    ranked.sort(
        key=lambda item: item["score"],
        reverse=True
    )

    return [
        item["candidate"]
        for item in ranked
    ]


# =========================================================
# IMAGE DOWNLOAD AND VALIDATION
# =========================================================

def download_from_url(url, destination):

    response = request_with_retry(
        url,
        stream=True
    )

    if response is None:
        return False

    temporary_file = destination.with_suffix(
        ".download"
    )

    try:

        content_type = response.headers.get(
            "Content-Type",
            ""
        ).lower()

        if not content_type.startswith("image/"):

            print(
                f"Rejected content type: {content_type}"
            )

            return False

        content = bytearray()

        for chunk in response.iter_content(
            chunk_size=65536
        ):

            if not chunk:
                continue

            content.extend(chunk)

            if len(content) > MAX_DOWNLOAD_BYTES:

                print("Image exceeds maximum size.")
                return False

        if not content:
            return False

        with open(
            temporary_file,
            "wb"
        ) as file:

            file.write(content)

        with Image.open(temporary_file) as image:
            image.verify()

        with Image.open(temporary_file) as image:

            width, height = image.size

            if (
                width < MIN_WIDTH
                or height < MIN_HEIGHT
            ):

                print(
                    f"Rejected low resolution: "
                    f"{width}x{height}"
                )

                return False

            image = image.convert("RGB")

            image.save(
                destination,
                "JPEG",
                quality=92,
                optimize=True
            )

        print(
            f"Image validated: {width}x{height}"
        )

        return True

    except (
        requests.RequestException,
        UnidentifiedImageError,
        OSError
    ) as error:

        print(
            f"Image download/validation error: {error}"
        )

        return False

    finally:

        response.close()

        if temporary_file.exists():
            temporary_file.unlink()


def download_image(candidate, destination):

    urls = []

    thumbnail = candidate.get("url")
    original = candidate.get("original_image_url")

    if thumbnail:
        urls.append(thumbnail)

    if original and original not in urls:
        urls.append(original)

    for index, url in enumerate(urls, start=1):

        print(
            f"URL attempt {index}/{len(urls)}"
        )

        if download_from_url(
            url,
            destination
        ):
            return True

        print(
            "URL failed. Trying another URL if available."
        )

        time.sleep(1)

    return False


# =========================================================
# TRY MULTIPLE CANDIDATES
# =========================================================

def find_and_download_image(
    query,
    destination,
    used_titles
):

    search_queries = build_search_queries(query)

    for search_query in search_queries:

        print()
        print(
            f"Trying alternative search: {search_query}"
        )

        candidates = search_commons(search_query)

        ranked = rank_candidates(
            candidates,
            search_query,
            used_titles
        )

        if not ranked:

            print("No relevant licensed candidates.")
            time.sleep(2)
            continue

        print(
            f"Ranked candidates available: {len(ranked)}"
        )

        # Try multiple candidates, not just the first one.
        candidates_to_try = ranked[
            :MAX_CANDIDATES_PER_QUERY
        ]

        for candidate_index, candidate in enumerate(
            candidates_to_try,
            start=1
        ):

            print()
            print(
                f"Candidate {candidate_index}/"
                f"{len(candidates_to_try)}"
            )

            print(
                f"Title: {candidate['title']}"
            )

            if download_image(
                candidate,
                destination
            ):

                return candidate, search_query

            print(
                "Candidate failed. Trying the next candidate."
            )

            time.sleep(2)

        time.sleep(2)

    return None, None


# =========================================================
# ATTRIBUTION
# =========================================================

def attribution_text(candidate):

    metadata = candidate.get(
        "metadata", {}
    )

    artist = get_metadata_value(
        metadata,
        "Artist"
    )

    credit = get_metadata_value(
        metadata,
        "Credit"
    )

    licence = get_metadata_value(
        metadata,
        "LicenseShortName"
    )

    licence_url = get_metadata_value(
        metadata,
        "LicenseUrl"
    )

    return (
        f"Title: {candidate.get('title', '')}\n"
        f"Artist: {artist or 'Not supplied'}\n"
        f"Credit: {credit or 'Not supplied'}\n"
        f"Licence: {licence or 'Not supplied'}\n"
        f"Licence URL: {licence_url or 'Not supplied'}\n"
        f"Source: {candidate.get('original_url', '')}\n"
    )


# =========================================================
# MAIN
# =========================================================

def main():

    OUTPUT_DIR.mkdir(
        parents=True,
        exist_ok=True
    )

    scenes = load_story()

    print("=" * 60)
    print("TAMIL SCENE IMAGE DOWNLOAD")
    print("=" * 60)

    print(f"Total scenes: {len(scenes)}")

    successful_images = []
    missing_scenes = []
    attribution_entries = []

    used_titles = set()

    for index, scene in enumerate(
        scenes,
        start=1
    ):

        scene_title = (
            scene.get("scene_title")
            or scene.get("title")
            or f"Scene {index}"
        )

        query = get_scene_search_query(scene)

        print()
        print("=" * 60)

        print(
            f"Processing scene {index}/{len(scenes)}"
        )

        print(
            f"Title: {scene_title}"
        )

        print(
            f"Search query: {query or 'MISSING'}"
        )

        if not query:

            missing_scenes.append({

                "scene_number": index,

                "scene_title": scene_title,

                "reason": (
                    "No reliable image search query"
                ),

            })

            continue

        destination = (
            OUTPUT_DIR
            / f"scene_{index:02d}.jpg"
        )

        selected, selected_query = find_and_download_image(
            query,
            destination,
            used_titles
        )

        if not selected:

            print(
                "Scene skipped: no suitable image downloaded."
            )

            missing_scenes.append({

                "scene_number": index,

                "scene_title": scene_title,

                "search_query": query,

                "reason": (
                    "No relevant licensed image could be "
                    "downloaded and validated"
                ),

            })

            continue

        used_titles.add(
            selected["title"]
        )

        successful_images.append({

            "scene_number": index,

            "scene_title": scene_title,

            "search_query": query,

            "matched_search_query": selected_query,

            "image_file": str(destination),

            "source_title": selected["title"],

            "source_url": selected["original_url"],

            "license": get_metadata_value(
                selected["metadata"],
                "LicenseShortName"
            ),

            "width": selected["width"],

            "height": selected["height"],

        })

        attribution_entries.append(
            f"SCENE {index}\n"
            f"{attribution_text(selected)}"
        )

        print(
            f"SUCCESS: Saved {destination}"
        )

        time.sleep(2)

    # -----------------------------------------------------
    # SAVE MANIFEST
    # -----------------------------------------------------

    with open(
        MANIFEST_FILE,
        "w",
        encoding="utf-8"
    ) as file:

        json.dump(
            successful_images,
            file,
            ensure_ascii=False,
            indent=2
        )

    # -----------------------------------------------------
    # SAVE MISSING REPORT
    # -----------------------------------------------------

    with open(
        MISSING_FILE,
        "w",
        encoding="utf-8"
    ) as file:

        json.dump(
            missing_scenes,
            file,
            ensure_ascii=False,
            indent=2
        )

    # -----------------------------------------------------
    # SAVE ATTRIBUTION
    # -----------------------------------------------------

    with open(
        ATTRIBUTION_FILE,
        "w",
        encoding="utf-8"
    ) as file:

        file.write(
            "\n\n".join(attribution_entries)
        )

    # -----------------------------------------------------
    # FINAL SUMMARY
    # -----------------------------------------------------

    print()
    print("=" * 60)
    print("SCENE IMAGE SEARCH SUMMARY")
    print("=" * 60)

    print(
        f"Total scenes: {len(scenes)}"
    )

    print(
        f"Images downloaded: {len(successful_images)}"
    )

    print(
        f"Scenes missing: {len(missing_scenes)}"
    )

    print(
        f"Manifest: {MANIFEST_FILE}"
    )

    print(
        f"Missing report: {MISSING_FILE}"
    )

    print(
        f"Attribution: {ATTRIBUTION_FILE}"
    )

    if missing_scenes:

        print()
        print("MISSING SCENES:")

        for item in missing_scenes:

            print(
                f"Scene {item['scene_number']}: "
                f"{item['scene_title']} - "
                f"{item['reason']}"
            )

    print("=" * 60)


if __name__ == "__main__":

    main()
