
import json
import hashlib
import subprocess
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageOps


# ============================================================
# PATHS AND CONFIGURATION
# ============================================================

ROOT = Path(__file__).resolve().parents[1]

STORY_FILE = ROOT / "output" / "story" / "story.json"
MANIFEST_FILE = ROOT / "output" / "scene_images" / "manifest.json"
IMAGE_DIR = ROOT / "output" / "scene_images"

OUTPUT_DIR = ROOT / "output" / "daily"
OUTPUT_FILE = OUTPUT_DIR / "maayathirai_thumbnail.jpg"

WIDTH = 1280
HEIGHT = 720

EXPECTED_SCENES = 12

# Keep the user's preferred scene as the main visual.
HERO_SCENE = 11

# Four supporting scenes create a multi-character collage.
SUPPORT_SCENES = [1, 4, 7, 12]

CHANNEL_NAME = "மாயத்திரை"
CHANNEL_TAGLINE = "தமிழ் கற்பனை உலகம்"


# ============================================================
# LOGGING AND STORY FINGERPRINT
# ============================================================

def log(message):
    print(message, flush=True)


def calculate_fingerprint(story):
    content = json.dumps(
        story,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )

    return hashlib.sha256(
        content.encode("utf-8")
    ).hexdigest()


# ============================================================
# FONT LOADING
# ============================================================

def load_font(size, bold=True):
    candidates = []

    if bold:
        candidates.extend([
            Path("C:/Windows/Fonts/NirmalaB.ttf"),
            Path("C:/Windows/Fonts/Nirmala.ttf"),
            Path("C:/Windows/Fonts/NirmalaUIB.ttf"),
            Path("/usr/share/fonts/truetype/noto/NotoSansTamil-Bold.ttf"),
            Path("/usr/share/fonts/opentype/noto/NotoSansTamil-Bold.ttf"),
        ])
    else:
        candidates.extend([
            Path("C:/Windows/Fonts/Nirmala.ttf"),
            Path("C:/Windows/Fonts/NirmalaUI.ttf"),
            Path("/usr/share/fonts/truetype/noto/NotoSansTamil-Regular.ttf"),
            Path("/usr/share/fonts/opentype/noto/NotoSansTamil-Regular.ttf"),
        ])

    for font_path in candidates:
        if font_path.is_file():
            try:
                return ImageFont.truetype(
                    str(font_path),
                    size=size,
                    layout_engine=ImageFont.Layout.RAQM,
                )
            except (OSError, AttributeError):
                try:
                    return ImageFont.truetype(
                        str(font_path),
                        size=size,
                    )
                except OSError:
                    continue

    try:
        result = subprocess.run(
            [
                "fc-match",
                "-f",
                "%{file}",
                "Noto Sans Tamil:style=Bold"
                if bold else "Noto Sans Tamil",
            ],
            capture_output=True,
            text=True,
            check=True,
            timeout=15,
        )

        font_path = Path(result.stdout.strip())

        if font_path.is_file():
            return ImageFont.truetype(
                str(font_path),
                size=size,
            )

    except (
        FileNotFoundError,
        subprocess.CalledProcessError,
        subprocess.TimeoutExpired,
    ):
        pass

    raise RuntimeError(
        "Tamil font not found. Install Noto Sans Tamil "
        "or ensure Nirmala UI is available."
    )


def load_english_font(size, bold=True):
    candidates = [
        Path(
            "C:/Windows/Fonts/arialbd.ttf"
            if bold else "C:/Windows/Fonts/arial.ttf"
        ),
        Path(
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
            if bold else "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
        ),
    ]

    for font_path in candidates:
        if font_path.is_file():
            try:
                return ImageFont.truetype(
                    str(font_path),
                    size=size,
                )
            except OSError:
                continue

    return ImageFont.load_default()


# ============================================================
# IMAGE VALIDATION AND SELECTION
# ============================================================

def load_current_story_images(story, manifest):
    fingerprint = calculate_fingerprint(story)

    if not isinstance(manifest, list):
        raise RuntimeError(
            "Image manifest must contain a list."
        )

    current_entries = [
        item for item in manifest
        if isinstance(item, dict)
        and item.get("story_fingerprint") == fingerprint
    ]

    scene_map = {}

    for item in current_entries:
        number = item.get("scene_number")

        if not isinstance(number, int):
            continue

        if number in scene_map:
            raise RuntimeError(
                f"Duplicate manifest entry for scene {number}."
            )

        scene_map[number] = item

    missing_scenes = [
        number
        for number in range(1, EXPECTED_SCENES + 1)
        if number not in scene_map
    ]

    if missing_scenes:
        raise RuntimeError(
            "Current story is missing scene images: "
            + ", ".join(map(str, missing_scenes))
        )

    selected_numbers = [HERO_SCENE] + SUPPORT_SCENES

    selected_images = {}

    for number in selected_numbers:
        item = scene_map[number]

        image_name = item.get("image_file")

        if not image_name:
            raise RuntimeError(
                f"Image filename missing for scene {number}."
            )

        image_path = (IMAGE_DIR / image_name).resolve()

        # Prevent manifest paths from escaping the image directory.
        if not image_path.is_relative_to(IMAGE_DIR.resolve()):
            raise RuntimeError(
                f"Invalid image path for scene {number}."
            )

        if not image_path.is_file():
            raise FileNotFoundError(
                f"Scene {number} image missing: {image_path}"
            )

        try:
            with Image.open(image_path) as image:
                image.verify()

        except Exception as exc:
            raise RuntimeError(
                f"Scene {number} image is invalid: {image_path}"
            ) from exc

        selected_images[number] = image_path

    return fingerprint, selected_images


def open_fitted_image(image_path, size):
    with Image.open(image_path) as original:
        image = original.convert("RGB")

        return ImageOps.fit(
            image,
            size,
            method=Image.Resampling.LANCZOS,
            centering=(0.5, 0.45),
        )


# ============================================================
# CINEMATIC COLLAGE
# ============================================================

def create_cinematic_collage(selected_images):
    """
    Five-image composition:

    - Main hero scene occupies the left 60%.
    - Four supporting scenes occupy a 2x2 grid on the right.
    - Gold borders visually separate the scenes.
    """

    image = Image.new(
        "RGB",
        (WIDTH, HEIGHT),
        (8, 8, 15),
    )

    gold = (231, 185, 100)

    gap = 8
    border = 3

    hero_width = 760
    right_width = WIDTH - hero_width - gap

    right_x = hero_width + gap

    top_height = (HEIGHT - gap) // 2
    bottom_height = HEIGHT - top_height - gap

    # Main hero image.
    hero = open_fitted_image(
        selected_images[HERO_SCENE],
        (hero_width, HEIGHT),
    )

    image.paste(hero, (0, 0))

    # Supporting image positions.
    support_positions = [
        (
            right_x,
            0,
            right_width // 2,
            top_height,
            SUPPORT_SCENES[0],
        ),
        (
            right_x + right_width // 2 + gap // 2,
            0,
            right_width - right_width // 2 - gap // 2,
            top_height,
            SUPPORT_SCENES[1],
        ),
        (
            right_x,
            top_height + gap,
            right_width // 2,
            bottom_height,
            SUPPORT_SCENES[2],
        ),
        (
            right_x + right_width // 2 + gap // 2,
            top_height + gap,
            right_width - right_width // 2 - gap // 2,
            bottom_height,
            SUPPORT_SCENES[3],
        ),
    ]

    for x, y, width, height, scene_number in support_positions:
        tile = open_fitted_image(
            selected_images[scene_number],
            (width, height),
        )

        image.paste(tile, (x, y))

        draw = ImageDraw.Draw(image)

        draw.rectangle(
            (
                x,
                y,
                x + width - 1,
                y + height - 1,
            ),
            outline=gold,
            width=border,
        )

    draw = ImageDraw.Draw(image)

    draw.rectangle(
        (0, 0, hero_width - 1, HEIGHT - 1),
        outline=gold,
        width=border,
    )

    draw.rectangle(
        (hero_width, 0, hero_width + gap - 1, HEIGHT - 1),
        fill=gold,
    )

    return image


# ============================================================
# TOP BRANDING
# ============================================================

def add_top_branding(image, genre):
    overlay = Image.new(
        "RGBA",
        (WIDTH, HEIGHT),
        (0, 0, 0, 0),
    )

    draw = ImageDraw.Draw(overlay)

    # Dark translucent top branding panel.
    draw.rounded_rectangle(
        (24, 20, WIDTH - 24, 137),
        radius=22,
        fill=(4, 7, 15, 205),
        outline=(225, 181, 94, 220),
        width=2,
    )

    tamil_font = load_font(43, bold=True)
    tagline_font = load_font(22, bold=False)

    # Channel name.
    draw.text(
        (55, 35),
        CHANNEL_NAME,
        font=tamil_font,
        fill=(255, 220, 145, 255),
        stroke_width=2,
        stroke_fill=(35, 20, 8, 255),
    )

    # Tagline.
    draw.text(
        (60, 91),
        CHANNEL_TAGLINE,
        font=tagline_font,
        fill=(235, 235, 235, 255),
    )

    # Genre pill.
    if genre:
        genre_font = load_font(20, bold=True)

        bbox = draw.textbbox(
            (0, 0),
            genre,
            font=genre_font,
        )

        genre_width = bbox[2] - bbox[0]

        pill_width = min(
            genre_width + 34,
            280,
        )

        pill_x = 470

        draw.rounded_rectangle(
            (
                pill_x,
                58,
                pill_x + pill_width,
                105,
            ),
            radius=18,
            fill=(128, 77, 24, 225),
            outline=(255, 218, 151, 255),
            width=1,
        )

        draw.text(
            (pill_x + 16, 68),
            genre,
            font=genre_font,
            fill=(255, 244, 218, 255),
        )

    # YouTube logo.
    logo_x = WIDTH - 265
    logo_y = 52

    draw.rounded_rectangle(
        (
            logo_x,
            logo_y,
            logo_x + 61,
            logo_y + 43,
        ),
        radius=11,
        fill=(235, 30, 45, 255),
    )

    draw.polygon(
        [
            (logo_x + 25, logo_y + 10),
            (logo_x + 25, logo_y + 33),
            (logo_x + 44, logo_y + 21),
        ],
        fill=(255, 255, 255, 255),
    )

    youtube_font = load_english_font(27, bold=True)

    draw.text(
        (logo_x + 71, logo_y + 5),
        "YouTube",
        font=youtube_font,
        fill=(255, 255, 255, 255),
    )

    # 4K ULTRA HD badge.
    badge_x = WIDTH - 220
    badge_y = 102

    draw.rounded_rectangle(
        (
            badge_x,
            badge_y,
            badge_x + 165,
            badge_y + 27,
        ),
        radius=10,
        fill=(126, 82, 23, 245),
        outline=(255, 221, 145, 255),
        width=1,
    )

    badge_font = load_english_font(15, bold=True)

    draw.text(
        (badge_x + 15, badge_y + 5),
        "4K ULTRA HD",
        font=badge_font,
        fill=(255, 239, 190, 255),
    )

    return Image.alpha_composite(
        image.convert("RGBA"),
        overlay,
    )


# ============================================================
# STORY TITLE OVERLAY
# ============================================================

def create_title_overlay(image, title):
    overlay = Image.new(
        "RGBA",
        (WIDTH, HEIGHT),
        (0, 0, 0, 0),
    )

    pixels = overlay.load()

    # Bottom dark gradient.
    for y in range(455, HEIGHT):
        alpha = int(
            225 * ((y - 455) / (HEIGHT - 455))
        )

        for x in range(WIDTH):
            pixels[x, y] = (
                0,
                0,
                0,
                alpha,
            )

    image = Image.alpha_composite(
        image.convert("RGBA"),
        overlay,
    )

    draw = ImageDraw.Draw(image)

    # Decorative gold line.
    draw.rounded_rectangle(
        (390, 552, 890, 557),
        radius=3,
        fill=(235, 190, 105, 245),
    )

    # Fit Tamil title to the thumbnail.
    font_size = 82

    while font_size >= 38:
        font = load_font(
            font_size,
            bold=True,
        )

        bbox = draw.textbbox(
            (0, 0),
            title,
            font=font,
            stroke_width=4,
        )

        text_width = bbox[2] - bbox[0]

        if text_width <= WIDTH - 100:
            break

        font_size -= 4

    if font_size < 38:
        raise RuntimeError(
            "Story title is too long for the thumbnail."
        )

    bbox = draw.textbbox(
        (0, 0),
        title,
        font=font,
        stroke_width=4,
    )

    text_width = bbox[2] - bbox[0]

    x = (WIDTH - text_width) // 2
    y = 574

    # Deep shadow.
    draw.text(
        (x + 5, y + 6),
        title,
        font=font,
        fill=(0, 0, 0, 255),
        stroke_width=8,
        stroke_fill=(0, 0, 0, 255),
    )

    # Metallic gold Tamil title.
    draw.text(
        (x, y),
        title,
        font=font,
        fill=(255, 221, 155, 255),
        stroke_width=4,
        stroke_fill=(35, 17, 7, 255),
    )

    return image.convert("RGB")


# ============================================================
# MAIN
# ============================================================

def main():
    log("MAAYATHIRAI CINEMATIC THUMBNAIL")
    log("================================")

    if not STORY_FILE.is_file():
        raise FileNotFoundError(
            f"Story file missing: {STORY_FILE}"
        )

    if not MANIFEST_FILE.is_file():
        raise FileNotFoundError(
            f"Image manifest missing: {MANIFEST_FILE}"
        )

    story = json.loads(
        STORY_FILE.read_text(encoding="utf-8")
    )

    if len(story.get("scenes", [])) != EXPECTED_SCENES:
        raise RuntimeError(
            f"Expected exactly {EXPECTED_SCENES} story scenes."
        )

    manifest = json.loads(
        MANIFEST_FILE.read_text(encoding="utf-8")
    )

    title = str(
        story.get("title", "")
    ).strip()

    if not title:
        raise RuntimeError(
            "Story title is missing."
        )

    genre = str(
        story.get("genre", "")
    ).strip()

    fingerprint, selected_images = (
        load_current_story_images(
            story,
            manifest,
        )
    )

    OUTPUT_DIR.mkdir(
        parents=True,
        exist_ok=True,
    )

    log("Channel: " + CHANNEL_NAME)
    log("Story: " + title)
    log("Genre: " + (genre or "Not provided"))
    log("Story fingerprint: " + fingerprint)
    log("Selected hero scene: " + str(HERO_SCENE))
    log("Supporting scenes: " + str(SUPPORT_SCENES))

    # Build five-image cinematic collage.
    image = create_cinematic_collage(
        selected_images
    )

    # Add channel branding and YouTube identity.
    image = add_top_branding(
        image,
        genre,
    )

    # Add current story title.
    image = create_title_overlay(
        image,
        title,
    )

    # Save final thumbnail.
    image.save(
        OUTPUT_FILE,
        "JPEG",
        quality=94,
        optimize=True,
    )

    # Final output validation.
    with Image.open(OUTPUT_FILE) as result:
        if result.size != (WIDTH, HEIGHT):
            raise RuntimeError(
                "Thumbnail dimensions are incorrect."
            )

        if result.format != "JPEG":
            raise RuntimeError(
                "Thumbnail format is incorrect."
            )

        result.verify()

    if OUTPUT_FILE.stat().st_size < 10000:
        raise RuntimeError(
            "Thumbnail file is unexpectedly small."
        )

    log("--------------------------------")
    log("DAILY THUMBNAIL CREATED")
    log("Output: " + str(OUTPUT_FILE))
    log("Dimensions: 1280x720")
    log("Collage images: 5")
    log("Story fingerprint validation: PASSED")
    log("Image validation: PASSED")
    log("================================")


if __name__ == "__main__":
    main()
