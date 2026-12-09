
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

SEARCH_LIMIT = 20
MAX_RETRIES = 2
MAX_CANDIDATES_PER_QUERY = 3
MAX_SEARCHES_PER_SCENE = 3

CONNECT_TIMEOUT = 8
READ_TIMEOUT = 15

HEADERS = {
    "User-Agent": (
        "TamilTrendYouTube/1.3 "
        "(Wikimedia Commons media project)"
    ),
    "Referer": "https://commons.wikimedia.org/",
}

SESSION = requests.Session()
SESSION.headers.update(HEADERS)


# =========================================================
# ALTERNATIVE SEARCHES
# =========================================================

SPECIAL_SEARCHES = {

    "ancient parchment map": [
        "antique map",
        "parchment manuscript",
        "old parchment map",
    ],

    "hermit with staff": [
        "old man walking stick",
        "Indian sadhu",
        "hermit monk",
    ],

    "moonbeam through aperture": [
        "moonlight window",
        "moonlight stone window",
        "light through stone window",
    ],

    "palm leaf manuscript": [
        "palm leaf manuscript India",
        "ola leaf manuscript",
        "palm leaf book",
    ],

    "shadow smoke entity": [
        "dark smoke",
        "smoke silhouette",
        "black smoke cloud",
    ],

    "golden pollen sparks": [
        "flower pollen macro",
        "golden flower",
        "pollen closeup",
    ],

    "crystal gear mechanism": [
        "antique mechanical gears",
        "clockwork mechanism",
        "brass gears",
    ],

    "roaring underground waterfall": [
        "underground waterfall",
        "cave waterfall",
        "waterfall cave",
    ],

    "palm leaf manuscript symbols": [
        "palm leaf manuscript",
        "ola leaf manuscript",
        "palm leaf book",
    ],

    "cave wall carvings stone": [
        "Hindu cave temple",
        "Indian rock cut cave",
        "cave temple carvings",
    ],

    "archaeologists resting tree map": [
        "archaeologists outdoors",
        "archaeological fieldwork",
        "archaeological excavation",
    ],

    "candlelight room map": [
        "candlelit room",
        "old map candle",
        "candlelight interior",
    ],

    "antique workshop wooden chest": [
        "wooden chest",
        "antique wooden chest",
        "antique workshop",
    ],

    "parchment map": [
        "antique map",
        "old parchment",
        "parchment manuscript",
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
}


# =========================================================
# TEXT HELPERS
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

    words = normalise(value).split()

    result = []

    for word in words:

        if len(word) < 3:
            continue

        if word in STOPWORDS:
            continue

        if word not in result:
            result.append(word)

    return result[:8]


# =========================================================
# LOAD STORY
# =========================================================

def load_story():

    if not STORY_FILE.exists():
        raise FileNotFoundError(
            f"Story file not found: {STORY_FILE}"
        )

    with open(STORY_FILE, "r", encoding="utf-8") as file:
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
        dedicated = " ".join(str(item) for item in dedicated)

    if dedicated:
        return clean_text(dedicated)

    prompt = (
        scene.get("visual_prompt_english")
        or scene.get("visual_prompt")
        or ""
    )

    terms = extract_subject_terms(prompt)

    return " ".join(terms[:3])


# =========================================================
# BUILD SEARCH QUERIES
# =========================================================

def build_search_queries(query):

    key = normalise(query)

    if key in SPECIAL_SEARCHES:
        queries = SPECIAL_SEARCHES[key]

    else:

        terms = extract_subject_terms(query)

        if len(terms) < 2:
            return []

        queries = [
            " ".join(terms),
            " ".join(terms[:3]),
            " ".join(terms[:2]),
        ]

    result = []
    seen = set()

    for item in queries:

        item = clean_text(item)
        item_key = item.lower()

        if item and item_key not in seen:
            result.append(item)
            seen.add(item_key)

    return result[:MAX_SEARCHES_PER_SCENE]


# =========================================================
# HTTP REQUEST
# =========================================================

def request_with_retry(url, params=None, stream=False):

    for attempt in range(1, MAX_RETRIES + 1):

        response = None

        try:

            response = SESSION.get(
                url,
                params=params,
                timeout=(CONNECT_TIMEOUT, READ_TIMEOUT),
                stream=stream
            )

            if response.status_code == 429:

                retry_after = response.headers.get(
                    "Retry-After",
                    "5"
                )

                try:
                    wait_time = min(int(retry_after), 10)
                except (TypeError, ValueError):
                    wait_time = 5

                print(
                    f"Wikimedia rate limit. Waiting {wait_time}s."
                )

                response.close()

                if attempt < MAX_RETRIES:
                    time.sleep(wait_time)

                continue

            if response.status_code in (502, 503, 504):

                print(
                    f"Temporary HTTP {response.status_code}"
                )

                response.close()

                if attempt < MAX_RETRIES:
                    time.sleep(3)

                continue

            response.raise_for_status()

            return response

        except requests.RequestException as error:

            if response is not None:
                response.close()

            print("Request failed:", error)

            if attempt < MAX_RETRIES:
                time.sleep(2)

    return None


# =========================================================
# LICENCE CHECK
# =========================================================

def get_metadata_value(metadata, key):

    item = metadata.get(key, {})

    if isinstance(item, dict):
        return clean_text(item.get("value", ""))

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

    prohibited_terms = [
        "noncommercial",
        "non-commercial",
        "no derivatives",
        "no-derivatives",
        "cc by-nc",
        "cc-by-nc",
        "cc by-nd",
        "cc-by-nd",
    ]

    if any(term in combined for term in prohibited_terms):
        return False

    allowed_terms = [
        "cc0",
        "cc by",
        "cc-by",
        "public domain",
        "public domain mark",
        "pdm",
    ]

    return any(
        term in combined
        for term in allowed_terms
    )


# =========================================================
# WIKIMEDIA SEARCH
# =========================================================

def search_commons(query):

    print("Searching Wikimedia:", query)

    params = {
        "action": "query",
        "format": "json",
        "generator": "search",
        "gsrsearch": f"filetype:bitmap {query}",
        "gsrnamespace": 6,
        "gsrlimit": SEARCH_LIMIT,
        "prop": "imageinfo",
        "iiprop": "url|extmetadata",
        "iiurlwidth": 1600,
    }

    response = request_with_retry(
        API_URL,
        params=params
    )

    if response is None:
        return []

    try:

        data = response.json()

    except ValueError:

        print("Invalid Wikimedia response.")
        return []

    finally:

        response.close()

    pages = (
        data.get("query", {})
        .get("pages", {})
    )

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

        thumbnail = info.get("thumburl")
        original = info.get("url")

        if not thumbnail and not original:
            continue

        candidates.append({

            "title": title,

            "url": thumbnail or original,

            "original_image_url": original,

            "original_url": info.get(
                "descriptionurl", ""
            ),

            "metadata": metadata,

            "width": info.get("width", 0),

            "height": info.get("height", 0),

        })

    print("Licensed candidates:", len(candidates))

    return candidates


# =========================================================
# FLEXIBLE RELEVANCE SCORING
# =========================================================

def candidate_relevance(candidate, query):

    terms = extract_subject_terms(query)

    if not terms:
        return 0

    title = normalise(candidate.get("title", ""))

    metadata = candidate.get("metadata", {})

    description = normalise(
        get_metadata_value(
            metadata,
            "ImageDescription"
        )
    )

    categories = normalise(
        get_metadata_value(
            metadata,
            "Categories"
        )
    )

    searchable_text = f"{title} {description} {categories}"

    title_matches = [
        term for term in terms
        if term in title
    ]

    description_matches = [
        term for term in terms
        if term in description or term in categories
    ]

    all_matches = set(title_matches + description_matches)

    # Reject completely unrelated files.
    if not all_matches:
        return 0

    # Prefer title matches, but allow relevant descriptions.
    score = (
        len(title_matches) * 6
        + len(description_matches) * 2
    )

    # Reward candidates matching more of the original query.
    score += min(len(all_matches), 5)

    # Prefer higher-resolution original files.
    width = candidate.get("width", 0)
    height = candidate.get("height", 0)

    if width >= 1920 and height >= 1080:
        score += 3
    elif width >= MIN_WIDTH and height >= MIN_HEIGHT:
        score += 1

    return score


# =========================================================
# RANK CANDIDATES
# =========================================================

def rank_candidates(candidates, query, used_titles):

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
            ranked.append((score, candidate))

    ranked.sort(
        key=lambda item: item[0],
        reverse=True
    )

    return [
        item[1]
        for item in ranked
    ]


# =========================================================
# DOWNLOAD AND VALIDATE IMAGE
# =========================================================

def download_from_url(url, destination):

    response = request_with_retry(
        url,
        stream=True
    )

    if response is None:
        return False

    temporary_file = destination.with_suffix(".download")

    try:

        content_type = response.headers.get(
            "Content-Type",
            ""
        ).lower()

        if not content_type.startswith("image/"):

            print("Rejected content type:", content_type)
            return False

        content = bytearray()

        for chunk in response.iter_content(chunk_size=65536):

            if not chunk:
                continue

            content.extend(chunk)

            if len(content) > MAX_DOWNLOAD_BYTES:

                print("Image exceeds size limit.")
                return False

        if not content:
            return False

        with open(temporary_file, "wb") as file:
            file.write(content)

        with Image.open(temporary_file) as image:
            image.verify()

        with Image.open(temporary_file) as image:

            width, height = image.size

            if width < MIN_WIDTH or height < MIN_HEIGHT:

                print(
                    f"Resolution rejected: {width}x{height}"
                )

                return False

            image.convert("RGB").save(
                destination,
                "JPEG",
                quality=90,
                optimize=True
            )

        print(f"Validated image: {width}x{height}")

        return True

    except (
        requests.RequestException,
        UnidentifiedImageError,
        OSError
    ) as error:

        print("Download/validation error:", error)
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

        print(f"Trying image URL {index}/{len(urls)}")

        if download_from_url(url, destination):
            return True

    return False


# =========================================================
# FIND AND DOWNLOAD IMAGE
# =========================================================

def find_and_download_image(
    query,
    destination,
    used_titles
):

    searches = build_search_queries(query)

    for search_index, search_query in enumerate(
        searches,
        start=1
    ):

        print(
            f"Search {search_index}/{len(searches)}: "
            f"{search_query}"
        )

        candidates = search_commons(search_query)

        ranked = rank_candidates(
            candidates,
            search_query,
            used_titles
        )

        print("Relevant candidates:", len(ranked))

        ranked = ranked[:MAX_CANDIDATES_PER_QUERY]

        for candidate_index, candidate in enumerate(
            ranked,
            start=1
        ):

            print(
                f"Candidate {candidate_index}/{len(ranked)}: "
                f"{candidate['title']}"
            )

            if download_image(candidate, destination):

                return candidate, search_query

            print("Candidate failed. Trying next candidate.")

            time.sleep(0.3)

    return None, None


# =========================================================
# ATTRIBUTION
# =========================================================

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
    print("TAMIL SCENE IMAGE DOWNLOADER - IMPROVED")
    print("=" * 60)

    print("Total scenes:", len(scenes))

    successful_images = []
    missing_scenes = []
    attribution_entries = []

    used_titles = set()

    for index, scene in enumerate(scenes, start=1):

        scene_title = (
            scene.get("scene_title")
            or scene.get("title")
            or f"Scene {index}"
        )

        query = get_scene_search_query(scene)

        print()
        print("=" * 60)
        print(f"Processing scene {index}/{len(scenes)}")
        print("Title:", scene_title)
        print("Query:", query)

        if not query:

            missing_scenes.append({
                "scene_number": index,
                "scene_title": scene_title,
                "reason": "No image search query"
            })

            continue

        destination = (
            OUTPUT_DIR / f"scene_{index:02d}.jpg"
        )

        selected, matched_query = find_and_download_image(
            query,
            destination,
            used_titles
        )

        if not selected:

            print("Scene image unavailable.")

            missing_scenes.append({

                "scene_number": index,
                "scene_title": scene_title,
                "search_query": query,

                "reason": (
                    "No relevant licensed image passed "
                    "download and resolution checks"
                )

            })

            continue

        used_titles.add(selected["title"])

        successful_images.append({

            "scene_number": index,
            "scene_title": scene_title,
            "search_query": query,
            "matched_search_query": matched_query,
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
            f"SCENE {index}\n{attribution_text(selected)}"
        )

        print("SUCCESS:", destination)

    # -----------------------------------------------------
    # SAVE MANIFEST
    # -----------------------------------------------------

    with open(MANIFEST_FILE, "w", encoding="utf-8") as file:

        json.dump(
            successful_images,
            file,
            ensure_ascii=False,
            indent=2
        )

    # -----------------------------------------------------
    # SAVE MISSING REPORT
    # -----------------------------------------------------

    with open(MISSING_FILE, "w", encoding="utf-8") as file:

        json.dump(
            missing_scenes,
            file,
            ensure_ascii=False,
            indent=2
        )

    # -----------------------------------------------------
    # SAVE ATTRIBUTION
    # -----------------------------------------------------

    with open(ATTRIBUTION_FILE, "w", encoding="utf-8") as file:

        file.write(
            "\n\n".join(attribution_entries)
        )

    # -----------------------------------------------------
    # SUMMARY
    # -----------------------------------------------------

    print()
    print("=" * 60)
    print("IMAGE DOWNLOAD SUMMARY")
    print("=" * 60)

    print("Total scenes:", len(scenes))
    print("Images downloaded:", len(successful_images))
    print("Scenes missing:", len(missing_scenes))

    print("Manifest:", MANIFEST_FILE)
    print("Missing report:", MISSING_FILE)
    print("Attribution:", ATTRIBUTION_FILE)

    if missing_scenes:

        print("\nMISSING SCENES:")

        for item in missing_scenes:

            print(
                f"Scene {item['scene_number']}: "
                f"{item['scene_title']} - "
                f"{item['reason']}"
            )

    print("=" * 60)


if __name__ == "__main__":
    main()
