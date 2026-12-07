import os
import re
import time
import random
from io import BytesIO
from urllib.parse import urlsplit, urlunsplit

import requests
from PIL import Image, ImageDraw, ImageFilter

OUTPUT_DIR = "output/assets"
WIDTH, HEIGHT = 1280, 720

HEADERS = {
    "User-Agent": "TamilTrendYouTube/1.0 (educational video production)"
}

SEARCH_TERMS = [
    "ancient Indian temple",
    "Indian village night",
    "ancient stone architecture",
]

# Only use licenses that permit commercial reuse.
ALLOWED_LICENSES = (
    "public domain",
    "cc0",
    "cc by",
    "cc by-sa",
)


def clean_url(url):
    """Remove tracking/query parameters from Wikimedia image URLs."""
    parts = urlsplit(url)
    return urlunsplit((parts.scheme, parts.netloc, parts.path, "", ""))


def search_commons(term, limit=8):
    api = "https://commons.wikimedia.org/w/api.php"

    params = {
        "action": "query",
        "generator": "search",
        "gsrsearch": f"filetype:bitmap {term}",
        "gsrnamespace": 6,
        "gsrlimit": limit,
        "prop": "imageinfo",
        "iiprop": "url|extmetadata",
        "iiurlwidth": 1280,
        "format": "json",
    }

    response = requests.get(
        api, params=params, headers=HEADERS, timeout=30
    )
    response.raise_for_status()

    pages = response.json().get("query", {}).get("pages", {})
    return list(pages.values())


def download_commons_image(page, number):
    info = page.get("imageinfo", [{}])[0]
    metadata = info.get("extmetadata", {})

    license_name = metadata.get("LicenseShortName", {}).get("value", "")
    license_lower = re.sub("<.*?>", "", license_name).lower()

    if not any(item in license_lower for item in ALLOWED_LICENSES):
        print(f"Skipping non-approved license: {license_name}")
        return False

    image_url = info.get("thumburl") or info.get("url")
    if not image_url:
        return False

    image_url = clean_url(image_url)

    try:
        response = requests.get(
            image_url,
            headers={
                **HEADERS,
                "Referer": "https://commons.wikimedia.org/",
            },
            timeout=40,
        )
        response.raise_for_status()

        image = Image.open(BytesIO(response.content)).convert("RGB")
        image.thumbnail((WIDTH, HEIGHT))

        canvas = Image.new("RGB", (WIDTH, HEIGHT), (15, 20, 35))
        x = (WIDTH - image.width) // 2
        y = (HEIGHT - image.height) // 2
        canvas.paste(image, (x, y))

        path = os.path.join(OUTPUT_DIR, f"commons_{number}.jpg")
        canvas.save(path, "JPEG", quality=90)

        title = page.get("title", "Unknown title")
        artist = metadata.get("Artist", {}).get("value", "Unknown")
        artist = re.sub("<.*?>", "", artist)
        source_page = info.get("descriptionurl", "")
        license_url = metadata.get("LicenseUrl", {}).get("value", "")

        with open(
            os.path.join(OUTPUT_DIR, "attribution.txt"),
            "a",
            encoding="utf-8",
        ) as file:
            file.write(
                f"File: {title}\n"
                f"Artist: {artist}\n"
                f"License: {license_name}\n"
                f"License URL: {license_url}\n"
                f"Source: {source_page}\n\n"
            )

        print(f"Downloaded: {title} ({license_name})")
        return True

    except Exception as error:
        print(f"Image download skipped: {error}")
        return False


def create_fallback_background(number, theme):
    """Create an original illustrated background if external images fail."""
    random.seed(number)

    palettes = [
        ((8, 14, 38), (100, 48, 65)),
        ((12, 25, 42), (30, 90, 90)),
        ((28, 18, 42), (130, 75, 48)),
        ((10, 20, 35), (75, 65, 110)),
    ]

    top, bottom = palettes[number % len(palettes)]
    image = Image.new("RGB", (WIDTH, HEIGHT))
    pixels = image.load()

    for y in range(HEIGHT):
        ratio = y / HEIGHT
        color = tuple(
            int(top[i] * (1 - ratio) + bottom[i] * ratio)
            for i in range(3)
        )
        for x in range(WIDTH):
            pixels[x, y] = color

    draw = ImageDraw.Draw(image, "RGBA")

    # Stars / distant lights
    for _ in range(100):
        x = random.randint(0, WIDTH - 1)
        y = random.randint(0, 430)
        radius = random.choice([1, 2, 3])
        draw.ellipse(
            (x - radius, y - radius, x + radius, y + radius),
            fill=(255, 230, 180, 170),
        )

    # Distant hills
    draw.polygon(
        [(0, 520), (180, 390), (390, 530), (620, 370),
         (850, 520), (1080, 400), (1280, 510), (1280, 720), (0, 720)],
        fill=(12, 18, 29, 255),
    )

    # Simple temple-like silhouette
    center = WIDTH // 2
    draw.rectangle((center - 190, 520, center + 190, 720),
                   fill=(8, 12, 20, 255))
    draw.polygon(
        [(center - 150, 520), (center, 300), (center + 150, 520)],
        fill=(8, 12, 20, 255),
    )
    draw.rectangle((center - 115, 430, center + 115, 540),
                   fill=(8, 12, 20, 255))

    for level in range(5):
        y = 330 + level * 38
        half_width = 35 + level * 25
        draw.rectangle(
            (center - half_width, y, center + half_width, y + 12),
            fill=(8, 12, 20, 255),
        )

    # Warm light near the horizon
    glow = Image.new("RGBA", (WIDTH, HEIGHT), (0, 0, 0, 0))
    glow_draw = ImageDraw.Draw(glow)
    glow_draw.ellipse((center - 180, 400, center + 180, 760),
                      fill=(255, 145, 65, 45))
    glow = glow.filter(ImageFilter.GaussianBlur(65))
    image = Image.alpha_composite(image.convert("RGBA"), glow)

    path = os.path.join(OUTPUT_DIR, f"original_fallback_{number}.jpg")
    image.convert("RGB").save(path, "JPEG", quality=90)
    print(f"Created original fallback background: {path}")


def download_assets():
    os.makedirs(OUTPUT_DIR, exist_ok=True)

    attribution_file = os.path.join(OUTPUT_DIR, "attribution.txt")
    if os.path.exists(attribution_file):
        os.remove(attribution_file)

    downloaded = 0

    for term in SEARCH_TERMS:
        print(f"Searching: {term}")

        try:
            pages = search_commons(term)
        except Exception as error:
            print(f"Wikimedia search unavailable: {error}")
            continue

        for page in pages:
            if downloaded >= 6:
                break

            if download_commons_image(page, downloaded + 1):
                downloaded += 1

            time.sleep(1)

    print(f"Wikimedia images downloaded: {downloaded}")

    # Always create six usable images for the next video test.
    fallback_count = max(0, 6 - downloaded)

    for index in range(fallback_count):
        create_fallback_background(
            downloaded + index + 1,
            SEARCH_TERMS[index % len(SEARCH_TERMS)],
        )

    print("Visual asset stage completed.")
    print(f"Total usable backgrounds: {downloaded + fallback_count}")


if __name__ == "__main__":
    download_assets()
