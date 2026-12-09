
import io
import json
import math
import os
import random
import re
import time
from pathlib import Path
from urllib.parse import quote

import requests
from PIL import Image, ImageDraw, ImageFilter, ImageFont


# ============================================================
# CONFIGURATION
# ============================================================

API_URL = "https://commons.wikimedia.org/w/api.php"

OUTPUT_DIR = Path("output/scene_images")
STORY_FILE = Path("output/story/story.json")

IMAGE_WIDTH = 1280
IMAGE_HEIGHT = 720

MIN_SOURCE_WIDTH = 800
MIN_SOURCE_HEIGHT = 450
MAX_DOWNLOAD_BYTES = 30 * 1024 * 1024

SEARCH_LIMIT = 12
MAX_SEARCHES_PER_SCENE = 2
MAX_CANDIDATES_PER_QUERY = 2

CONNECT_TIMEOUT = 8
READ_TIMEOUT = 12

# Wikimedia request pacing. A 429 disables Commons for the rest
# of this run; the script never waits for a long Retry-After.
MIN_REQUEST_INTERVAL = 2.0
LAST_REQUEST_TIME = 0.0
COMMONS_DISABLED = False

USER_AGENT = (
    "TamilTrendYouTubeAutomation/1.0 "
    "(educational video project; contact: project maintainer)"
)

ALLOWED_LICENSES = (
    "cc0",
    "cc by",
    "cc-by",
    "public domain",
    "public-domain",
)

SPECIAL_SEARCHES = {
    "ancient parchment map": [
        "antique map",
        "old parchment map",
        "historical map",
    ],
    "hermit with staff": [
        "hermit monk",
        "Indian sadhu",
        "old man walking stick",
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
}

STOPWORDS = {
    "the", "and", "with", "from", "into", "through",
    "near", "over", "under", "ancient", "beautiful",
    "cinematic", "wide", "view", "scene", "image",
    "background", "dark", "light", "a", "an", "of",
    "in", "on", "at", "to", "for", "by", "is",
    "are", "was", "were", "their", "his", "her",
    "showing", "shows", "looking", "dramatic",
}

SESSION = requests.Session()
SESSION.headers.update({"User-Agent": USER_AGENT})


# ============================================================
# GENERAL HELPERS
# ============================================================

def log(message):
    print(message, flush=True)


def normalize_text(value):
    value = str(value or "").lower()
    value = re.sub(r"[^a-z0-9\s-]", " ", value)
    value = re.sub(r"\s+", " ", value)
    return value.strip()


def tokenize(value):
    words = normalize_text(value).split()
    return [
        word for word in words
        if len(word) > 2 and word not in STOPWORDS
    ]


def safe_filename(value):
    value = re.sub(r"[^a-zA-Z0-9_-]+", "_", str(value))
    return value.strip("_")[:60] or "scene"


def load_font(size=30):
    candidates = [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/liberation2/LiberationSans-Regular.ttf",
        "/usr/share/fonts/truetype/freefont/FreeSans.ttf",
    ]

    for font_path in candidates:
        if os.path.exists(font_path):
            try:
                return ImageFont.truetype(font_path, size)
            except Exception:
                pass

    return ImageFont.load_default()


def load_story():
    if not STORY_FILE.exists():
        raise FileNotFoundError(
            f"Story file not found: {STORY_FILE}"
        )

    with open(STORY_FILE, "r", encoding="utf-8") as file:
        story = json.load(file)

    scenes = story.get("scenes", [])

    if not isinstance(scenes, list) or not scenes:
        raise ValueError("Story JSON does not contain scenes.")

    return scenes


# ============================================================
# WIKIMEDIA REQUEST HANDLING
# ============================================================

def pace_commons_requests():
    global LAST_REQUEST_TIME

    elapsed = time.monotonic() - LAST_REQUEST_TIME

    if elapsed < MIN_REQUEST_INTERVAL:
        time.sleep(MIN_REQUEST_INTERVAL - elapsed)

    LAST_REQUEST_TIME = time.monotonic()


def request_commons(url, params=None, stream=False):
    """
    Make a bounded Wikimedia request.

    Important:
    - HTTP 429 disables Commons for the rest of this run.
    - No long Retry-After waits.
    - Only one short retry for temporary server/network errors.
    """

    global COMMONS_DISABLED

    if COMMONS_DISABLED:
        return None

    for attempt in range(2):
        pace_commons_requests()

        try:
            response = SESSION.get(
                url,
                params=params,
                timeout=(CONNECT_TIMEOUT, READ_TIMEOUT),
                stream=stream,
            )

            if response.status_code == 429:
                COMMONS_DISABLED = True
                log(
                    "WIKIMEDIA RATE LIMIT (429): "
                    "Disabling Commons requests for the rest of this run. "
                    "Local fallback images will be generated."
                )
                response.close()
                return None

            if response.status_code in (502, 503, 504):
                response.close()

                if attempt == 0:
                    log(
                        f"Wikimedia temporary HTTP "
                        f"{response.status_code}; retrying once."
                    )
                    time.sleep(3)
                    continue

                return None

            response.raise_for_status()
            return response

        except requests.RequestException as exc:
            if attempt == 0:
                log(f"Temporary Wikimedia request error: {exc}")
                time.sleep(2)
                continue

            log(f"Wikimedia request failed: {exc}")
            return None

    return None


# ============================================================
# SEARCH QUERY CREATION
# ============================================================

def get_scene_search_query(scene):
    query = scene.get("image_search_query")

    if query and isinstance(query, str):
        query = query.strip()

        if query:
            return query

    visual_prompt = scene.get("visual_prompt", "")

    if not visual_prompt:
        visual_prompt = scene.get("description", "")

    words = tokenize(visual_prompt)

    if words:
        return " ".join(words[:4])

    return scene.get("scene_title", "fantasy landscape")


def build_search_queries(scene):
    primary = get_scene_search_query(scene)

    queries = [primary]

    normalized_primary = normalize_text(primary)

    for key, alternatives in SPECIAL_SEARCHES.items():
        if (
            normalize_text(key) == normalized_primary
            or normalized_primary in normalize_text(key)
            or normalize_text(key) in normalized_primary
        ):
            queries.extend(alternatives)
            break

    # Keep the original query first and use only one alternative
    # if a special search mapping exists.
    unique = []

    for query in queries:
        query = str(query).strip()

        if query and query.lower() not in {
            item.lower() for item in unique
        }:
            unique.append(query)

    return unique[:MAX_SEARCHES_PER_SCENE]


# ============================================================
# LICENSE VALIDATION
# ============================================================

def license_is_allowed(license_name, usage_terms):
    license_text = normalize_text(
        f"{license_name or ''} {usage_terms or ''}"
    )

    # Reject restrictive licences before checking allowed text.
    if "non commercial" in license_text:
        return False

    if "noncommercial" in license_text:
        return False

    if "by nc" in license_text or "by-nc" in license_text:
        return False

    if "no derivatives" in license_text:
        return False

    if "by nd" in license_text or "by-nd" in license_text:
        return False

    if "all rights reserved" in license_text:
        return False

    return any(
        allowed in license_text
        for allowed in ALLOWED_LICENSES
    )


# ============================================================
# COMMONS SEARCH
# ============================================================

def search_commons(query):
    if COMMONS_DISABLED:
        return []

    params = {
        "action": "query",
        "format": "json",
        "generator": "search",
        "gsrsearch": f"filetype:bitmap {query}",
        "gsrnamespace": 6,
        "gsrlimit": SEARCH_LIMIT,
        "prop": "imageinfo",
        "iiprop": "url|size|extmetadata",
        "iiurlwidth": 1600,
    }

    response = request_commons(API_URL, params=params)

    if response is None:
        return []

    try:
        data = response.json()
    except ValueError:
        log("Wikimedia returned invalid JSON.")
        return []
    finally:
        response.close()

    pages = data.get("query", {}).get("pages", {})

    results = []

    for page in pages.values():
        imageinfo = page.get("imageinfo", [])

        if not imageinfo:
            continue

        info = imageinfo[0]
        metadata = info.get("extmetadata", {})

        license_name = (
            metadata.get("LicenseShortName", {}).get("value", "")
        )

        usage_terms = (
            metadata.get("UsageTerms", {}).get("value", "")
        )

        if not license_is_allowed(license_name, usage_terms):
            continue

        width = info.get("width", 0)
        height = info.get("height", 0)

        if width < MIN_SOURCE_WIDTH or height < MIN_SOURCE_HEIGHT:
            continue

        title = page.get("title", "")

        description = (
            metadata.get("ImageDescription", {}).get("value", "")
        )

        description = re.sub(
            r"<[^>]+>", " ", str(description)
        )

        thumbnail_url = info.get("thumburl")
        original_url = info.get("url")

        download_url = thumbnail_url or original_url

        if not download_url:
            continue

        results.append({
            "title": title,
            "description": description,
            "url": download_url,
            "original_url": original_url or download_url,
            "page_url": (
                "https://commons.wikimedia.org/wiki/"
                + quote(title.replace(" ", "_"))
            ),
            "license": license_name or usage_terms,
            "width": width,
            "height": height,
        })

    return results


# ============================================================
# IMAGE RELEVANCE
# ============================================================

def candidate_relevance(candidate, query, scene_title):
    query_terms = set(tokenize(query))

    candidate_text = normalize_text(
        candidate.get("title", "")
        + " "
        + candidate.get("description", "")
    )

    title_text = normalize_text(candidate.get("title", ""))

    if not query_terms:
        return 0

    matched_terms = {
        term for term in query_terms
        if term in candidate_text
    }

    title_matches = {
        term for term in query_terms
        if term in title_text
    }

    # Reject weak one-word matches.
    required_matches = 2 if len(query_terms) >= 2 else 1

    if len(matched_terms) < required_matches:
        return 0

    if not title_matches:
        return 0

    score = len(matched_terms) * 10
    score += len(title_matches) * 5

    scene_terms = set(tokenize(scene_title))

    scene_matches = scene_terms.intersection(
        set(tokenize(candidate_text))
    )

    score += len(scene_matches) * 2

    width = candidate.get("width", 0)
    height = candidate.get("height", 0)

    if width and height:
        ratio = width / height

        if 1.5 <= ratio <= 2.0:
            score += 5
        elif ratio < 1.0:
            score -= 5

    return score


def rank_candidates(candidates, query, scene_title):
    ranked = []

    for candidate in candidates:
        score = candidate_relevance(
            candidate,
            query,
            scene_title
        )

        if score > 0:
            ranked.append((score, candidate))

    ranked.sort(key=lambda item: item[0], reverse=True)

    return [item[1] for item in ranked]


# ============================================================
# IMAGE DOWNLOAD AND PROCESSING
# ============================================================

def prepare_image(image_bytes, output_path):
    try:
        image = Image.open(io.BytesIO(image_bytes))
        image.load()

        if image.width < MIN_SOURCE_WIDTH:
            return False

        if image.height < MIN_SOURCE_HEIGHT:
            return False

        image = image.convert("RGB")

        source_ratio = image.width / image.height
        target_ratio = IMAGE_WIDTH / IMAGE_HEIGHT

        # Crop to 16:9 without stretching or distorting.
        if source_ratio > target_ratio:
            new_width = int(image.height * target_ratio)
            left = (image.width - new_width) // 2

            image = image.crop((
                left,
                0,
                left + new_width,
                image.height,
            ))

        else:
            new_height = int(image.width / target_ratio)
            top = (image.height - new_height) // 2

            image = image.crop((
                0,
                top,
                image.width,
                top + new_height,
            ))

        image = image.resize(
            (IMAGE_WIDTH, IMAGE_HEIGHT),
            Image.Resampling.LANCZOS
        )

        image.save(
            output_path,
            "JPEG",
            quality=90,
            optimize=True
        )

        return True

    except Exception as exc:
        log(f"Image processing failed: {exc}")
        return False


def download_candidate(candidate, output_path):
    if COMMONS_DISABLED:
        return False

    response = request_commons(
        candidate["url"],
        stream=True
    )

    if response is None:
        return False

    try:
        content = bytearray()

        for chunk in response.iter_content(1024 * 64):
            if not chunk:
                continue

            content.extend(chunk)

            if len(content) > MAX_DOWNLOAD_BYTES:
                log("Skipping image larger than 30 MB.")
                return False

        if not content:
            return False

        return prepare_image(bytes(content), output_path)

    except Exception as exc:
        log(f"Image download failed: {exc}")
        return False

    finally:
        response.close()


def find_and_download_image(scene, output_path):
    scene_title = scene.get("scene_title", "Untitled scene")
    queries = build_search_queries(scene)

    for query in queries:
        if COMMONS_DISABLED:
            return None

        log(f"Searching Commons: {query}")

        candidates = search_commons(query)

        if not candidates:
            continue

        ranked = rank_candidates(
            candidates,
            query,
            scene_title
        )

        if not ranked:
            log("No sufficiently relevant licensed candidates.")
            continue

        for candidate in ranked[:MAX_CANDIDATES_PER_QUERY]:
            if COMMONS_DISABLED:
                return None

            log(
                "Checking candidate: "
                + candidate.get("title", "Unknown")
            )

            if download_candidate(candidate, output_path):
                candidate["matched_search_query"] = query
                return candidate

    return None


# ============================================================
# ORIGINAL LOCAL FALLBACK IMAGE GENERATOR
# ============================================================

def draw_gradient(width, height, seed):
    random.seed(seed)

    top = (
        random.randint(5, 25),
        random.randint(8, 25),
        random.randint(25, 55),
    )

    bottom = (
        random.randint(15, 45),
        random.randint(15, 35),
        random.randint(35, 70),
    )

    image = Image.new("RGB", (width, height))
    pixels = image.load()

    for y in range(height):
        ratio = y / max(1, height - 1)

        color = tuple(
            int(top[i] * (1 - ratio) + bottom[i] * ratio)
            for i in range(3)
        )

        for x in range(width):
            pixels[x, y] = color

    return image


def add_glow(image, center, radius, color):
    overlay = Image.new("RGBA", image.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)

    cx, cy = center

    for r in range(radius, 0, -12):
        alpha = int(3 + 18 * (1 - r / radius))

        draw.ellipse(
            (
                cx - r,
                cy - r,
                cx + r,
                cy + r,
            ),
            fill=(*color, alpha)
        )

    overlay = overlay.filter(ImageFilter.GaussianBlur(35))

    image_rgba = image.convert("RGBA")
    image_rgba.alpha_composite(overlay)

    return image_rgba.convert("RGB")


def draw_stars(draw, seed, count=100):
    random.seed(seed)

    for _ in range(count):
        x = random.randint(0, IMAGE_WIDTH - 1)
        y = random.randint(0, IMAGE_HEIGHT - 1)
        radius = random.choice([1, 1, 2, 3])

        brightness = random.randint(130, 240)

        draw.ellipse(
            (
                x - radius,
                y - radius,
                x + radius,
                y + radius,
            ),
            fill=(
                brightness,
                brightness,
                min(255, brightness + 10),
            )
        )


def draw_mountains(draw, seed):
    random.seed(seed)

    points = [(0, 560)]

    for x in range(0, IMAGE_WIDTH + 100, 100):
        y = random.randint(380, 570)
        points.append((x, y))

    points.extend([
        (IMAGE_WIDTH, IMAGE_HEIGHT),
        (0, IMAGE_HEIGHT),
    ])

    draw.polygon(points, fill=(12, 18, 35))


def draw_temple(draw):
    base_y = 570

    draw.rectangle(
        (430, 360, 850, base_y),
        fill=(30, 32, 52)
    )

    draw.polygon(
        [
            (430, 360),
            (640, 180),
            (850, 360),
        ],
        fill=(42, 44, 66)
    )

    draw.rectangle(
        (590, 440, 690, base_y),
        fill=(10, 12, 25)
    )

    for x in (490, 770):
        draw.rectangle(
            (x, 410, x + 35, base_y),
            fill=(65, 55, 54)
        )


def draw_person(draw):
    # A symbolic silhouette, not a realistic human photograph.
    draw.ellipse(
        (600, 280, 680, 360),
        fill=(8, 10, 20)
    )

    draw.polygon(
        [
            (600, 345),
            (680, 345),
            (735, 600),
            (545, 600),
        ],
        fill=(8, 10, 20)
    )

    draw.line(
        (680, 390, 760, 580),
        fill=(110, 85, 55),
        width=8
    )


def draw_map(draw):
    parchment = (172, 137, 85)
    draw.rounded_rectangle(
        (250, 210, 1030, 570),
        radius=22,
        fill=parchment,
        outline=(225, 190, 125),
        width=8
    )

    for i in range(6):
        x = 340 + i * 105
        y = 280 + (i % 2) * 90

        draw.line(
            (x, y, x + 90, y + 50),
            fill=(95, 65, 40),
            width=5
        )

    draw.ellipse(
        (800, 350, 850, 400),
        outline=(95, 35, 25),
        width=6
    )


def draw_book(draw):
    draw.polygon(
        [(280, 320), (630, 260), (640, 540), (300, 590)],
        fill=(135, 86, 48),
        outline=(220, 180, 110)
    )

    draw.polygon(
        [(640, 260), (1000, 320), (980, 590), (640, 540)],
        fill=(155, 105, 60),
        outline=(220, 180, 110)
    )

    for y in range(350, 520, 35):
        draw.line(
            (350, y, 590, y - 30),
            fill=(65, 40, 25),
            width=3
        )

        draw.line(
            (690, y - 30, 930, y),
            fill=(65, 40, 25),
            width=3
        )


def draw_gears(draw):
    def gear(cx, cy, radius, teeth, fill):
        for i in range(teeth):
            angle = (2 * math.pi * i) / teeth

            x = cx + math.cos(angle) * radius
            y = cy + math.sin(angle) * radius

            draw.rectangle(
                (
                    x - 15,
                    y - 15,
                    x + 15,
                    y + 15,
                ),
                fill=fill
            )

        draw.ellipse(
            (
                cx - radius,
                cy - radius,
                cx + radius,
                cy + radius,
            ),
            outline=fill,
            width=18
        )

        draw.ellipse(
            (
                cx - 25,
                cy - 25,
                cx + 25,
                cy + 25,
            ),
            fill=(12, 18, 35),
            outline=fill,
            width=8
        )

    gear(500, 390, 120, 12, (170, 125, 65))
    gear(760, 440, 90, 10, (195, 155, 85))


def draw_waterfall(draw):
    draw.polygon(
        [
            (280, 180),
            (1000, 180),
            (1120, 620),
            (160, 620),
        ],
        fill=(25, 35, 55)
    )

    draw.polygon(
        [
            (520, 200),
            (760, 200),
            (850, 590),
            (430, 590),
        ],
        fill=(85, 155, 185)
    )

    draw.ellipse(
        (350, 530, 950, 680),
        fill=(45, 105, 145)
    )

    for x in range(500, 800, 45):
        draw.line(
            (x, 230, x + random.randint(-20, 20), 570),
            fill=(180, 220, 230),
            width=5
        )


def draw_flower(draw, seed):
    random.seed(seed)

    cx, cy = 640, 400

    for i in range(12):
        angle = (2 * math.pi * i) / 12

        x = cx + math.cos(angle) * 95
        y = cy + math.sin(angle) * 95

        draw.ellipse(
            (x - 50, y - 70, x + 50, y + 70),
            fill=(210, 160, 65),
            outline=(245, 210, 120),
            width=3
        )

    draw.ellipse(
        (cx - 55, cy - 55, cx + 55, cy + 55),
        fill=(95, 55, 25)
    )

    for _ in range(70):
        x = random.randint(300, 980)
        y = random.randint(180, 600)

        draw.ellipse(
            (x, y, x + 4, y + 4),
            fill=(245, 205, 95)
        )


def draw_smoke(image, seed):
    random.seed(seed)

    overlay = Image.new("RGBA", image.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)

    for _ in range(45):
        x = random.randint(300, 980)
        y = random.randint(180, 650)
        radius = random.randint(25, 100)

        draw.ellipse(
            (
                x - radius,
                y - radius,
                x + radius,
                y + radius,
            ),
            fill=(
                random.randint(35, 80),
                random.randint(35, 80),
                random.randint(45, 95),
                random.randint(15, 45),
            )
        )

    overlay = overlay.filter(ImageFilter.GaussianBlur(28))

    result = image.convert("RGBA")
    result.alpha_composite(overlay)

    return result.convert("RGB")


def generate_fallback_image(scene, output_path, scene_number):
    """
    Generate an original illustrated background using Pillow.
    This is not a real photograph or AI-generated photorealistic image.
    """

    seed = scene_number * 137

    title = str(scene.get("scene_title", "Fantasy Scene"))
    query = get_scene_search_query(scene)

    text = normalize_text(title + " " + query)

    image = draw_gradient(
        IMAGE_WIDTH,
        IMAGE_HEIGHT,
        seed
    )

    image = add_glow(
        image,
        (640, 300),
        420,
        (95, 85, 155)
    )

    draw = ImageDraw.Draw(image)

    draw_stars(draw, seed)

    if "map" in text or "parchment" in text:
        draw_map(draw)

    elif (
        "hermit" in text
        or "sadhu" in text
        or "monk" in text
        or "man" in text
        or "person" in text
    ):
        draw_mountains(draw, seed)
        draw_person(draw)

    elif (
        "moon" in text
        or "window" in text
        or "beam" in text
        or "aperture" in text
    ):
        draw_mountains(draw, seed)

        draw.rectangle(
            (470, 180, 810, 550),
            outline=(170, 175, 205),
            width=18
        )

        draw.line(
            (640, 190, 640, 550),
            fill=(185, 195, 225),
            width=10
        )

        draw.line(
            (480, 365, 800, 365),
            fill=(185, 195, 225),
            width=10
        )

        draw.polygon(
            [
                (640, 190),
                (810, 550),
                (470, 550),
            ],
            fill=(100, 115, 160)
        )

    elif (
        "manuscript" in text
        or "palm" in text
        or "book" in text
        or "leaf" in text
    ):
        draw_book(draw)

    elif (
        "smoke" in text
        or "shadow" in text
        or "entity" in text
    ):
        image = draw_smoke(image, seed)
        draw = ImageDraw.Draw(image)
        draw_person(draw)

    elif (
        "flower" in text
        or "pollen" in text
        or "golden" in text
        or "spark" in text
    ):
        draw_flower(draw, seed)

    elif (
        "gear" in text
        or "crystal" in text
        or "mechanism" in text
        or "clockwork" in text
    ):
        draw_gears(draw)

    elif (
        "waterfall" in text
        or "cave" in text
        or "underground" in text
    ):
        draw_waterfall(draw)

    else:
        draw_mountains(draw, seed)
        draw_temple(draw)

    # Add a subtle dark overlay for a cinematic title area.
    overlay = Image.new("RGBA", image.size, (0, 0, 0, 0))
    overlay_draw = ImageDraw.Draw(overlay)

    overlay_draw.rectangle(
        (0, 625, IMAGE_WIDTH, IMAGE_HEIGHT),
        fill=(0, 0, 0, 105)
    )

    image_rgba = image.convert("RGBA")
    image_rgba.alpha_composite(overlay)
    image = image_rgba.convert("RGB")

    draw = ImageDraw.Draw(image)

    font = load_font(25)
    small_font = load_font(18)

    # English scene title is used because the GitHub runner may not
    # have a Tamil font installed.
    title_display = title[:75]

    draw.text(
        (45, 640),
        title_display,
        font=font,
        fill=(245, 235, 210),
        stroke_width=1,
        stroke_fill=(15, 15, 25)
    )

    draw.text(
        (45, 685),
        f"ORIGINAL ILLUSTRATION  |  SCENE {scene_number:02d}",
        font=small_font,
        fill=(190, 190, 205)
    )

    image.save(
        output_path,
        "JPEG",
        quality=92,
        optimize=True
    )

    return output_path.exists()


# ============================================================
# ATTRIBUTION
# ============================================================

def write_attribution(manifest):
    lines = [
        "TAMIL TREND YOUTUBE - IMAGE ATTRIBUTION",
        "=" * 55,
        "",
        "Wikimedia Commons images:",
        "",
    ]

    commons_entries = [
        item for item in manifest
        if item.get("image_source") == "wikimedia_commons"
    ]

    if not commons_entries:
        lines.append("No Wikimedia Commons images were used.")
    else:
        for item in commons_entries:
            lines.extend([
                f"Scene: {item['scene_number']} - {item['scene_title']}",
                f"Title: {item.get('source_title', '')}",
                f"Source: {item.get('source_url', '')}",
                f"License: {item.get('license', '')}",
                "",
            ])

    lines.extend([
        "",
        "Generated fallback illustrations:",
        "These images were created locally by app/scene_images.py "
        "using Pillow drawing operations.",
        "They are original programmatically generated illustrations, "
        "not external photographs.",
        "",
    ])

    with open(
        OUTPUT_DIR / "attribution.txt",
        "w",
        encoding="utf-8"
    ) as file:
        file.write("\n".join(lines))


# ============================================================
# MAIN
# ============================================================

def main():
    global COMMONS_DISABLED

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    scenes = load_story()

    log("=" * 65)
    log("TAMIL SCENE IMAGE DOWNLOADER - VERSION 3")
    log("=" * 65)
    log(f"Total scenes: {len(scenes)}")
    log("Wikimedia 429 protection: ENABLED")
    log("Local Pillow fallback images: ENABLED")
    log("")

    manifest = []
    missing_scenes = []

    commons_count = 0
    fallback_count = 0

    for index, scene in enumerate(scenes, start=1):
        scene_number = scene.get("scene_number", index)
        scene_title = str(
            scene.get("scene_title", f"Scene {scene_number}")
        )

        filename = (
            f"scene_{int(scene_number):02d}_"
            f"{safe_filename(scene_title)}.jpg"
        )

        output_path = OUTPUT_DIR / filename

        log("-" * 65)
        log(f"Processing scene {index}/{len(scenes)}")
        log(f"Scene title: {scene_title}")

        query = get_scene_search_query(scene)

        candidate = None

        if not COMMONS_DISABLED:
            candidate = find_and_download_image(
                scene,
                output_path
            )

        if candidate:
            commons_count += 1

            log(
                "WIKIMEDIA IMAGE DOWNLOADED: "
                + candidate.get("title", "Unknown")
            )

            manifest.append({
                "scene_number": scene_number,
                "scene_title": scene_title,
                "search_query": query,
                "matched_search_query": candidate.get(
                    "matched_search_query", ""
                ),
                "image_file": filename,
                "image_source": "wikimedia_commons",
                "source_title": candidate.get("title", ""),
                "source_url": candidate.get("page_url", ""),
                "license": candidate.get("license", ""),
                "width": IMAGE_WIDTH,
                "height": IMAGE_HEIGHT,
            })

        else:
            log(
                "No suitable Wikimedia image. "
                "Generating original local fallback."
            )

            try:
                generated = generate_fallback_image(
                    scene,
                    output_path,
                    int(scene_number)
                )
            except Exception as exc:
                generated = False
                log(f"Fallback generation error: {exc}")

            if generated:
                fallback_count += 1

                manifest.append({
                    "scene_number": scene_number,
                    "scene_title": scene_title,
                    "search_query": query,
                    "matched_search_query": "",
                    "image_file": filename,
                    "image_source": "generated_fallback",
                    "source_title": "Original Pillow illustration",
                    "source_url": "",
                    "license": (
                        "Original illustration generated locally "
                        "by this script; no external asset."
                    ),
                    "width": IMAGE_WIDTH,
                    "height": IMAGE_HEIGHT,
                    "fallback_reason": (
                        "No suitable licensed Commons image found "
                        "or Wikimedia unavailable."
                    ),
                })

                log("FALLBACK IMAGE GENERATED.")

            else:
                log("ERROR: Could not create fallback image.")

                missing_scenes.append({
                    "scene_number": scene_number,
                    "scene_title": scene_title,
                    "search_query": query,
                    "reason": "Commons unavailable and fallback failed.",
                })

    # --------------------------------------------------------
    # Save manifest and reports
    # --------------------------------------------------------

    manifest_path = OUTPUT_DIR / "manifest.json"

    with open(
        manifest_path,
        "w",
        encoding="utf-8"
    ) as file:
        json.dump(
            manifest,
            file,
            ensure_ascii=False,
            indent=2
        )

    missing_path = OUTPUT_DIR / "missing_scenes.json"

    with open(
        missing_path,
        "w",
        encoding="utf-8"
    ) as file:
        json.dump(
            missing_scenes,
            file,
            ensure_ascii=False,
            indent=2
        )

    write_attribution(manifest)

    # --------------------------------------------------------
    # Final verification
    # --------------------------------------------------------

    total_images = len(manifest)

    log("")
    log("=" * 65)
    log("IMAGE DOWNLOAD SUMMARY")
    log("=" * 65)
    log(f"Total story scenes: {len(scenes)}")
    log(f"Wikimedia images: {commons_count}")
    log(f"Generated fallback images: {fallback_count}")
    log(f"Total usable images: {total_images}")
    log(f"Missing images: {len(missing_scenes)}")
    log(f"Wikimedia disabled by rate limit: {COMMONS_DISABLED}")
    log("")
    log(f"Manifest: {manifest_path}")
    log(f"Attribution: {OUTPUT_DIR / 'attribution.txt'}")
    log(f"Missing report: {missing_path}")

    if missing_scenes:
        log("")
        log("WARNING: Some scenes do not have images.")
        raise RuntimeError(
            f"{len(missing_scenes)} scene images could not be generated."
        )

    if total_images != len(scenes):
        raise RuntimeError(
            f"Expected {len(scenes)} images, got {total_images}."
        )

    log("")
    log("SUCCESS: Every scene has an image.")
    log("=" * 65)


if __name__ == "__main__":
    main()
