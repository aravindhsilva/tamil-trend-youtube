
import json
import random
import re
import time
from datetime import datetime, timezone
from pathlib import Path

import requests
from PIL import (
    Image,
    ImageDraw,
    ImageEnhance,
    ImageFilter,
    ImageOps,
    UnidentifiedImageError,
)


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

OUTPUT_WIDTH = 1280
OUTPUT_HEIGHT = 720

# Accept smaller images and resize/crop them to 1280x720.
MIN_WIDTH = 1024
MIN_HEIGHT = 600

MAX_DOWNLOAD_BYTES = 30 * 1024 * 1024

SEARCH_LIMIT = 20
MAX_RETRIES = 4
MAX_CANDIDATES_PER_QUERY = 3
MAX_SEARCHES_PER_SCENE = 3

CONNECT_TIMEOUT = 10
READ_TIMEOUT = 30

# Wikimedia requests are deliberately spaced out.
REQUEST_INTERVAL = 2.0
LAST_REQUEST_TIME = 0.0

HEADERS = {
    "User-Agent": (
        "TamilTrendYouTube/2.0 "
        "(educational and creative media project)"
    ),
    "Referer": "https://commons.wikimedia.org/",
}

SESSION = requests.Session()
SESSION.headers.update(HEADERS)


# =========================================================
# ALTERNATIVE SEARCH QUERIES
# =========================================================

SPECIAL_SEARCHES = {

    "ancient parchment map": [
        "antique map",
        "historic map parchment",
        "old map paper",
    ],

    "hermit with staff": [
        "hermit monk portrait",
        "old man walking stick",
        "Hindu ascetic sadhu",
    ],

    "moonbeam through aperture": [
        "moonlight through window",
        "moonlit stone arch",
        "ray of moonlight window",
    ],

    "palm leaf manuscript": [
        "palm leaf manuscript India",
        "ola leaf manuscript",
        "ancient palm leaf book",
    ],

    "shadow smoke entity": [
        "dark smoke cloud",
        "smoke silhouette",
        "dark fog silhouette",
    ],

    "golden pollen sparks": [
        "pollen macro flower",
        "golden pollen",
        "flower stamens macro",
    ],

    "crystal gear mechanism": [
        "brass gears clockwork",
        "antique gears mechanism",
        "clock mechanism",
    ],

    "roaring underground waterfall": [
        "cave waterfall",
        "underground river waterfall",
        "subterranean waterfall",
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
# SCENE QUERY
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

    return " ".join(extract_subject_terms(prompt)[:3])


def build_search_queries(query):

    key = normalise(query)

    if key in SPECIAL_SEARCHES:
        queries = SPECIAL_SEARCHES[key]

    else:

        terms = extract_subject_terms(query)

        if not terms:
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
# RATE-LIMITED HTTP REQUEST
# =========================================================

def wait_before_request():

    global LAST_REQUEST_TIME

    elapsed = time.monotonic() - LAST_REQUEST_TIME
    remaining = REQUEST_INTERVAL - elapsed

    if remaining > 0:
        time.sleep(remaining)

    LAST_REQUEST_TIME = time.monotonic()


def request_with_retry(url, params=None, stream=False):

    global LAST_REQUEST_TIME

    for attempt in range(1, MAX_RETRIES + 1):

        response = None

        try:

            wait_before_request()

            response = SESSION.get(
                url,
                params=params,
                timeout=(CONNECT_TIMEOUT, READ_TIMEOUT),
                stream=stream,
            )

            if response.status_code == 429:

                retry_after = response.headers.get("Retry-After")

                try:
                    wait_time = max(10, int(retry_after))
                except (TypeError, ValueError):
                    wait_time = 15 * attempt

                wait_time = min(wait_time, 180)

                print(
                    f"HTTP 429: waiting {wait_time} seconds "
                    f"(attempt {attempt}/{MAX_RETRIES})"
                )

                response.close()
                response = None

                if attempt < MAX_RETRIES:
                    time.sleep(wait_time)

                continue

            if response.status_code in (500, 502, 503, 504):

                print(
                    f"Temporary HTTP {response.status_code}"
                )

                response.close()
                response = None

                if attempt < MAX_RETRIES:
                    time.sleep(5 * attempt)

                continue

            response.raise_for_status()
            return response

        except requests.RequestException as error:

            if response is not None:
                response.close()

            print("Request error:", error)

            if attempt < MAX_RETRIES:
                time.sleep(5 * attempt)

    return None


# =========================================================
# LICENCE VALIDATION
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
        "iiurlwidth": 2000,
    }

    response = request_with_retry(
        API_URL,
        params=params,
    )

    if response is None:
        print("Search request failed.")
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
            "original_url": info.get("descriptionurl", ""),
            "metadata": metadata,
            "width": info.get("width", 0),
            "height": info.get("height", 0),

        })

    print("Licensed candidates:", len(candidates))

    return candidates


# =========================================================
# RELEVANCE SCORING
# =========================================================

def candidate_relevance(candidate, query):

    terms = extract_subject_terms(query)

    if not terms:
        return 0

    title = normalise(candidate.get("title", ""))

    metadata = candidate.get("metadata", {})

    description = normalise(
        get_metadata_value(metadata, "ImageDescription")
    )

    categories = normalise(
        get_metadata_value(metadata, "Categories")
    )

    title_matches = [
        term for term in terms if term in title
    ]

    description_matches = [
        term for term in terms
        if term in description or term in categories
    ]

    all_matches = set(title_matches + description_matches)

    # At least one actual subject match is required.
    if not all_matches:
        return 0

    score = (
        len(title_matches) * 6
        + len(description_matches) * 2
        + min(len(all_matches), 5)
    )

    width = candidate.get("width", 0)
    height = candidate.get("height", 0)

    if width >= 1920 and height >= 1080:
        score += 3
    elif width >= MIN_WIDTH and height >= MIN_HEIGHT:
        score += 1

    return score


def rank_candidates(candidates, query, used_titles):

    ranked = []

    for candidate in candidates:

        if candidate["title"] in used_titles:
            continue

        score = candidate_relevance(candidate, query)

        if score > 0:
            ranked.append((score, candidate))

    ranked.sort(
        key=lambda item: item[0],
        reverse=True
    )

    return [item[1] for item in ranked]


# =========================================================
# DOWNLOAD AND STANDARDISE IMAGE
# =========================================================

def download_from_url(url, destination):

    response = request_with_retry(
        url,
        stream=True,
    )

    if response is None:
        return False

    temporary_file = destination.with_suffix(".download")

    try:

        content_type = response.headers.get(
            "Content-Type", ""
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

                print("Image exceeds maximum download size.")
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

            # Crop and resize to consistent 16:9 dimensions.
            standardised = ImageOps.fit(
                image.convert("RGB"),
                (OUTPUT_WIDTH, OUTPUT_HEIGHT),
                method=Image.Resampling.LANCZOS,
                centering=(0.5, 0.5),
            )

            standardised = ImageEnhance.Contrast(
                standardised
            ).enhance(1.04)

            standardised.save(
                destination,
                "JPEG",
                quality=91,
                optimize=True,
            )

        print(
            f"Validated and resized: {width}x{height} "
            f"-> {OUTPUT_WIDTH}x{OUTPUT_HEIGHT}"
        )

        return True

    except (
        requests.RequestException,
        UnidentifiedImageError,
        OSError,
        ValueError,
    ) as error:

        print("Image validation error:", error)
        return False

    finally:

        response.close()

        if temporary_file.exists():
            temporary_file.unlink()


def download_image(candidate, destination):

    urls = []

    if candidate.get("url"):
        urls.append(candidate["url"])

    original = candidate.get("original_image_url")

    if original and original not in urls:
        urls.append(original)

    for index, url in enumerate(urls, start=1):

        print(f"Download URL {index}/{len(urls)}")

        if download_from_url(url, destination):
            return True

    return False


# =========================================================
# FIND AND DOWNLOAD LICENSED IMAGE
# =========================================================

def find_and_download_image(
    query,
    destination,
    used_titles,
):

    searches = build_search_queries(query)

    for search_index, search_query in enumerate(
        searches,
        start=1,
    ):

        print(
            f"Search {search_index}/{len(searches)}: "
            f"{search_query}"
        )

        candidates = search_commons(search_query)

        ranked = rank_candidates(
            candidates,
            search_query,
            used_titles,
        )

        print("Relevant candidates:", len(ranked))

        ranked = ranked[:MAX_CANDIDATES_PER_QUERY]

        for candidate_index, candidate in enumerate(
            ranked,
            start=1,
        ):

            print(
                f"Candidate {candidate_index}/{len(ranked)}: "
                f"{candidate['title']}"
            )

            if download_image(candidate, destination):
                return candidate, search_query

            print("Candidate failed.")

        # Pause between searches.
        time.sleep(2)

    return None, None


# =========================================================
# ORIGINAL FALLBACK ILLUSTRATIONS
# =========================================================

def make_gradient(width, height, top, bottom):

    image = Image.new("RGB", (width, height))
    draw = ImageDraw.Draw(image)

    for y in range(height):

        ratio = y / max(1, height - 1)

        colour = tuple(
            int(top[i] * (1 - ratio) + bottom[i] * ratio)
            for i in range(3)
        )

        draw.line(
            (0, y, width, y),
            fill=colour,
        )

    return image


def add_stars(draw, seed, count=100):

    rng = random.Random(seed)

    for _ in range(count):

        x = rng.randint(0, OUTPUT_WIDTH - 1)
        y = rng.randint(10, 530)
        radius = rng.choice([1, 1, 2, 3])

        draw.ellipse(
            (
                x - radius,
                y - radius,
                x + radius,
                y + radius,
            ),
            fill=(210, 218, 230),
        )


def draw_mountains(draw):

    draw.polygon(
        [
            (0, 520),
            (190, 290),
            (370, 500),
            (570, 250),
            (790, 520),
            (1010, 300),
            (1280, 530),
            (1280, 720),
            (0, 720),
        ],
        fill=(31, 48, 65),
    )

    draw.polygon(
        [
            (0, 590),
            (260, 430),
            (470, 590),
            (720, 390),
            (960, 590),
            (1140, 440),
            (1280, 570),
            (1280, 720),
            (0, 720),
        ],
        fill=(17, 29, 43),
    )


def draw_temple(draw):

    draw.rectangle(
        (480, 410, 800, 720),
        fill=(32, 35, 43),
    )

    draw.polygon(
        [
            (445, 410),
            (640, 210),
            (835, 410),
        ],
        fill=(49, 51, 58),
    )

    draw.rectangle(
        (595, 490, 685, 720),
        fill=(9, 13, 22),
    )

    for y in range(285, 405, 30):

        width = 220 - (y - 285)

        draw.rectangle(
            (
                640 - width // 2,
                y,
                640 + width // 2,
                y + 12,
            ),
            fill=(75, 74, 76),
        )


def draw_gear(draw, cx, cy, radius, colour):

    teeth = 12
    points = []

    for i in range(teeth * 4):

        angle = (i / (teeth * 4)) * 6.2831853

        r = radius if i % 4 in (0, 1) else radius * 0.82

        points.append(
            (
                cx + int(r * __import__("math").cos(angle)),
                cy + int(r * __import__("math").sin(angle)),
            )
        )

    draw.polygon(points, fill=colour)

    draw.ellipse(
        (
            cx - radius * 0.55,
            cy - radius * 0.55,
            cx + radius * 0.55,
            cy + radius * 0.55,
        ),
        fill=(24, 30, 42),
        outline=(190, 154, 93),
        width=8,
    )

    draw.ellipse(
        (
            cx - 12,
            cy - 12,
            cx + 12,
            cy + 12,
        ),
        fill=(225, 190, 115),
    )


def create_fallback_illustration(scene, index, destination):

    title = clean_text(
        scene.get("scene_title")
        or scene.get("title")
        or ""
    )

    query = get_scene_search_query(scene)

    prompt = clean_text(
        scene.get("visual_prompt_english")
        or scene.get("visual_prompt")
        or ""
    )

    combined = f"{title} {query} {prompt}".lower()

    image = make_gradient(
        OUTPUT_WIDTH,
        OUTPUT_HEIGHT,
        (18, 26, 51),
        (4, 10, 23),
    )

    draw = ImageDraw.Draw(image)

    add_stars(draw, index)

    # Moon and distant landscape.
    draw.ellipse(
        (900, 90, 1040, 230),
        fill=(211, 204, 177),
    )

    draw_mountains(draw)

    if any(word in combined for word in [
        "map", "parchment", "antique map"
    ]):

        # Ancient parchment map.
        draw.rounded_rectangle(
            (240, 125, 1040, 600),
            radius=22,
            fill=(184, 147, 91),
            outline=(235, 204, 146),
            width=12,
        )

        draw.rectangle(
            (275, 160, 1005, 565),
            fill=(207, 174, 118),
        )

        map_draw = ImageDraw.Draw(image)

        map_draw.line(
            [
                (350, 470),
                (450, 350),
                (580, 400),
                (690, 250),
                (830, 350),
                (930, 210),
            ],
            fill=(100, 65, 39),
            width=8,
        )

        for x, y in [
            (350, 470),
            (580, 400),
            (690, 250),
            (830, 350),
        ]:

            map_draw.ellipse(
                (x - 10, y - 10, x + 10, y + 10),
                fill=(115, 47, 34),
            )

    elif any(word in combined for word in [
        "hermit", "sadhu", "staff", "monk", "walking stick"
    ]):

        # Hermit silhouette with staff.
        draw.ellipse(
            (565, 185, 715, 340),
            fill=(12, 15, 24),
        )

        draw.polygon(
            [
                (570, 300),
                (710, 300),
                (820, 690),
                (440, 690),
            ],
            fill=(15, 19, 28),
        )

        draw.line(
            (790, 260, 850, 670),
            fill=(143, 100, 55),
            width=15,
        )

        draw.line(
            (560, 390, 430, 560),
            fill=(15, 19, 28),
            width=42,
        )

    elif any(word in combined for word in [
        "moonbeam", "moonlight", "aperture", "window", "ray"
    ]):

        # Stone window and moonbeam.
        draw.rectangle(
            (350, 130, 930, 720),
            fill=(57, 60, 70),
        )

        draw.rectangle(
            (480, 210, 800, 600),
            fill=(4, 10, 26),
        )

        draw.polygon(
            [
                (570, 210),
                (720, 210),
                (1080, 720),
                (360, 720),
            ],
            fill=(93, 110, 139),
        )

        draw.ellipse(
            (605, 90, 740, 225),
            fill=(228, 218, 185),
        )

    elif any(word in combined for word in [
        "palm", "manuscript", "ola leaf", "parchment symbols"
    ]):

        # Palm-leaf manuscript.
        for y in range(270, 540, 38):

            draw.rounded_rectangle(
                (240, y, 1040, y + 24),
                radius=8,
                fill=(174, 135, 76),
                outline=(225, 187, 118),
                width=2,
            )

            for x in range(300, 970, 45):

                draw.line(
                    (x, y + 8, x + 18, y + 17),
                    fill=(69, 46, 32),
                    width=3,
                )

        draw.ellipse(
            (620, 110, 660, 150),
            fill=(110, 72, 43),
        )

    elif any(word in combined for word in [
        "smoke", "shadow", "entity", "demon", "dark fog"
    ]):

        # Blurred shadow creature.
        overlay = Image.new("RGBA", image.size, (0, 0, 0, 0))
        overlay_draw = ImageDraw.Draw(overlay)

        for radius in range(180, 35, -15):

            overlay_draw.ellipse(
                (
                    640 - radius,
                    350 - radius,
                    640 + radius,
                    350 + radius,
                ),
                fill=(5, 5, 13, 12),
            )

        overlay_draw.ellipse(
            (520, 170, 760, 540),
            fill=(8, 9, 20, 230),
        )

        overlay_draw.ellipse(
            (570, 300, 610, 325),
            fill=(238, 95, 58, 255),
        )

        overlay_draw.ellipse(
            (670, 300, 710, 325),
            fill=(238, 95, 58, 255),
        )

        overlay = overlay.filter(
            ImageFilter.GaussianBlur(18)
        )

        image = Image.alpha_composite(
            image.convert("RGBA"),
            overlay,
        ).convert("RGB")

        draw = ImageDraw.Draw(image)

    elif any(word in combined for word in [
        "pollen", "flower", "herb", "golden", "plant"
    ]):

        # Glowing flower and medicinal herbs.
        for angle in range(0, 360, 45):

            import math

            rad = math.radians(angle)

            cx = 640 + int(math.cos(rad) * 100)
            cy = 350 + int(math.sin(rad) * 100)

            draw.ellipse(
                (cx - 65, cy - 45, cx + 65, cy + 45),
                fill=(191, 146, 62),
                outline=(236, 203, 125),
                width=4,
            )

        draw.ellipse(
            (595, 305, 685, 395),
            fill=(75, 48, 24),
            outline=(248, 205, 90),
            width=8,
        )

        draw.line(
            (640, 400, 600, 690),
            fill=(64, 119, 69),
            width=14,
        )

        draw.line(
            (615, 530, 480, 460),
            fill=(69, 137, 74),
            width=12,
        )

        draw.line(
            (620, 575, 780, 480),
            fill=(69, 137, 74),
            width=12,
        )

        rng = random.Random(index)

        for _ in range(100):

            x = rng.randint(350, 930)
            y = rng.randint(170, 600)

            draw.ellipse(
                (x, y, x + 4, y + 4),
                fill=(247, 201, 100),
            )

    elif any(word in combined for word in [
        "gear", "clockwork", "mechanism", "crystal", "dial"
    ]):

        # Clockwork mechanism.
        draw_gear(draw, 470, 370, 170, (156, 111, 57))
        draw_gear(draw, 760, 300, 130, (188, 147, 83))
        draw_gear(draw, 780, 560, 105, (120, 94, 63))

        draw.ellipse(
            (590, 420, 690, 520),
            fill=(12, 20, 35),
            outline=(228, 185, 103),
            width=8,
        )

    elif any(word in combined for word in [
        "waterfall", "cave", "underground", "river"
    ]):

        # Cave waterfall.
        draw.arc(
            (190, 70, 1090, 920),
            180,
            360,
            fill=(92, 103, 119),
            width=90,
        )

        draw.polygon(
            [
                (0, 260),
                (210, 90),
                (380, 260),
                (450, 720),
                (0, 720),
            ],
            fill=(24, 32, 45),
        )

        draw.polygon(
            [
                (1280, 230),
                (1080, 80),
                (930, 260),
                (850, 720),
                (1280, 720),
            ],
            fill=(24, 32, 45),
        )

        draw.polygon(
            [
                (565, 160),
                (715, 160),
                (770, 650),
                (520, 650),
            ],
            fill=(73, 150, 193),
        )

        draw.ellipse(
            (380, 610, 900, 790),
            fill=(45, 119, 158),
        )

        for x in [570, 620, 680, 725]:
            draw.line(
                (x, 200, x + 15, 620),
                fill=(154, 213, 226),
                width=8,
            )

    elif any(word in combined for word in [
        "temple", "stone", "gateway", "shrine"
    ]):

        draw_temple(draw)

    else:

        # General fantasy landscape.
        draw_temple(draw)

        draw.ellipse(
            (590, 300, 690, 400),
            fill=(190, 148, 80),
        )

    # Cinematic dark border.
    overlay = Image.new("RGBA", image.size, (0, 0, 0, 0))
    overlay_draw = ImageDraw.Draw(overlay)

    overlay_draw.rectangle(
        (0, 0, OUTPUT_WIDTH, OUTPUT_HEIGHT),
        outline=(0, 0, 0, 100),
        width=30,
    )

    image = Image.alpha_composite(
        image.convert("RGBA"),
        overlay,
    ).convert("RGB")

    image.save(
        destination,
        "JPEG",
        quality=92,
        optimize=True,
    )

    print("ORIGINAL FALLBACK ILLUSTRATION CREATED:", destination)

    return True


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
        exist_ok=True,
    )

    scenes = load_story()

    print("=" * 65)
    print("TAMIL SCENE IMAGE DOWNLOADER - VERSION 2")
    print("=" * 65)

    print("Total scenes:", len(scenes))

    manifest = []
    missing_scenes = []
    fallback_scenes = []
    attribution_entries = []

    used_titles = set()

    for index, scene in enumerate(scenes, start=1):

        scene_title = (
            scene.get("scene_title")
            or scene.get("title")
            or f"Scene {index}"
        )

        query = get_scene_search_query(scene)

        destination = (
            OUTPUT_DIR / f"scene_{index:02d}.jpg"
        )

        print()
        print("=" * 65)
        print(f"PROCESSING SCENE {index}/{len(scenes)}")
        print("Title:", scene_title)
        print("Query:", query)

        selected = None
        matched_query = None

        if query:

            selected, matched_query = find_and_download_image(
                query,
                destination,
                used_titles,
            )

        if selected:

            used_titles.add(selected["title"])

            entry = {

                "scene_number": index,
                "scene_title": scene_title,
                "search_query": query,
                "matched_search_query": matched_query,
                "image_file": str(destination),
                "source_type": "Wikimedia Commons",
                "source_title": selected["title"],
                "source_url": selected["original_url"],
                "license": get_metadata_value(
                    selected["metadata"],
                    "LicenseShortName",
                ),
                "width": OUTPUT_WIDTH,
                "height": OUTPUT_HEIGHT,

            }

            attribution_entries.append(
                f"SCENE {index}\n{attribution_text(selected)}"
            )

            print("WIKIMEDIA IMAGE SUCCESS:", destination)

        else:

            print(
                "No suitable licensed image found. "
                "Creating original fallback illustration."
            )

            try:

                created = create_fallback_illustration(
                    scene,
                    index,
                    destination,
                )

            except Exception as error:

                print("Fallback generation failed:", error)
                created = False

            if not created:

                missing_scenes.append({

                    "scene_number": index,
                    "scene_title": scene_title,
                    "search_query": query,
                    "reason": "Wikimedia and fallback generation failed",

                })

                continue

            fallback_scenes.append({

                "scene_number": index,
                "scene_title": scene_title,
                "image_file": str(destination),
                "source_type": "Original Pillow illustration",

            })

            entry = {

                "scene_number": index,
                "scene_title": scene_title,
                "search_query": query,
                "matched_search_query": None,
                "image_file": str(destination),
                "source_type": "Original Pillow illustration",
                "source_title": "Original locally generated artwork",
                "source_url": None,
                "license": "Original project artwork",
                "width": OUTPUT_WIDTH,
                "height": OUTPUT_HEIGHT,

            }

            attribution_entries.append(
                f"SCENE {index}\n"
                "Source: Original locally generated Pillow illustration\n"
                "External image attribution: Not applicable\n"
            )

        manifest.append(entry)

    # =====================================================
    # SAVE MANIFEST
    # =====================================================

    with open(
        MANIFEST_FILE,
        "w",
        encoding="utf-8",
    ) as file:

        json.dump(
            manifest,
            file,
            ensure_ascii=False,
            indent=2,
        )

    # =====================================================
    # SAVE MISSING REPORT
    # =====================================================

    with open(
        MISSING_FILE,
        "w",
        encoding="utf-8",
    ) as file:

        json.dump(
            missing_scenes,
            file,
            ensure_ascii=False,
            indent=2,
        )

    # =====================================================
    # SAVE ATTRIBUTION
    # =====================================================

    with open(
        ATTRIBUTION_FILE,
        "w",
        encoding="utf-8",
    ) as file:

        file.write(
            "\n\n".join(attribution_entries)
        )

    # =====================================================
    # SUMMARY
    # =====================================================

    print()
    print("=" * 65)
    print("FINAL IMAGE SUMMARY")
    print("=" * 65)

    print("Total story scenes:", len(scenes))
    print("Manifest entries:", len(manifest))

    print(
        "Wikimedia images:",
        sum(
            1 for item in manifest
            if item["source_type"] == "Wikimedia Commons"
        ),
    )

    print("Original fallback illustrations:", len(fallback_scenes))
    print("Scenes without images:", len(missing_scenes))

    print("Manifest:", MANIFEST_FILE)
    print("Missing report:", MISSING_FILE)
    print("Attribution:", ATTRIBUTION_FILE)

    if fallback_scenes:

        print()
        print("FALLBACK ILLUSTRATIONS:")

        for item in fallback_scenes:
            print(
                f"Scene {item['scene_number']}: "
                f"{item['scene_title']}"
            )

    if missing_scenes:

        print()
        print("SCENES STILL MISSING:")

        for item in missing_scenes:
            print(
                f"Scene {item['scene_number']}: "
                f"{item['scene_title']}"
            )

    print("=" * 65)

    # Do not report success unless every scene has an image.
    if len(manifest) != len(scenes):
        raise RuntimeError(
            f"Only {len(manifest)}/{len(scenes)} scenes have images."
        )

    print("SUCCESS: All scenes have image files.")


if __name__ == "__main__":
    main()
