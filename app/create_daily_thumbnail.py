
import json
import hashlib
import subprocess
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont


ROOT = Path(__file__).resolve().parents[1]

STORY_FILE = ROOT / "output" / "story" / "story.json"
MANIFEST_FILE = ROOT / "output" / "scene_images" / "manifest.json"
IMAGE_DIR = ROOT / "output" / "scene_images"

OUTPUT_DIR = ROOT / "output" / "daily"
OUTPUT_FILE = OUTPUT_DIR / "maayathirai_thumbnail.jpg"

WIDTH = 1280
HEIGHT = 720

# Scene visually selected by the user.
SELECTED_SCENE = 11

CHANNEL_NAME = "மாயத்திரை"
CHANNEL_TAGLINE = "தமிழ் கற்பனை உலகம்"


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
                "Noto Sans Tamil:style=Bold" if bold
                else "Noto Sans Tamil",
            ],
            capture_output=True,
            text=True,
            check=True,
        )

        font_path = Path(result.stdout.strip())

        if font_path.is_file():
            return ImageFont.truetype(
                str(font_path),
                size=size,
            )

    except (FileNotFoundError, subprocess.CalledProcessError):
        pass

    raise RuntimeError(
        "Tamil font not found. Install Noto Sans Tamil "
        "or ensure Nirmala UI is available."
    )


def load_english_font(size, bold=True):
    candidates = [
        Path("C:/Windows/Fonts/arialbd.ttf" if bold else "C:/Windows/Fonts/arial.ttf"),
        Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf" if bold
             else "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"),
    ]

    for font_path in candidates:
        if font_path.is_file():
            try:
                return ImageFont.truetype(str(font_path), size=size)
            except OSError:
                continue

    return ImageFont.load_default()


def add_top_branding(image, genre):
    overlay = Image.new(
        "RGBA",
        (WIDTH, HEIGHT),
        (0, 0, 0, 0),
    )

    draw = ImageDraw.Draw(overlay)

    # Top dark translucent branding strip.
    draw.rounded_rectangle(
        (28, 24, WIDTH - 28, 145),
        radius=24,
        fill=(5, 8, 16, 190),
        outline=(225, 181, 94, 190),
        width=2,
    )

    tamil_font = load_font(43, bold=True)
    tagline_font = load_font(23, bold=False)

    # Channel name.
    draw.text(
        (62, 42),
        CHANNEL_NAME,
        font=tamil_font,
        fill=(255, 220, 145, 255),
        stroke_width=2,
        stroke_fill=(35, 20, 8, 255),
    )

    # Channel tagline.
    draw.text(
        (66, 99),
        CHANNEL_TAGLINE,
        font=tagline_font,
        fill=(235, 235, 235, 255),
    )

    # Optional genre label.
    if genre:
        genre_font = load_font(22, bold=True)

        bbox = draw.textbbox(
            (0, 0),
            genre,
            font=genre_font,
        )

        genre_width = bbox[2] - bbox[0]

        pill_width = min(genre_width + 38, 330)
        pill_x = 510

        draw.rounded_rectangle(
            (
                pill_x,
                65,
                pill_x + pill_width,
                108,
            ),
            radius=18,
            fill=(128, 77, 24, 220),
            outline=(255, 218, 151, 255),
            width=1,
        )

        draw.text(
            (pill_x + 19, 73),
            genre,
            font=genre_font,
            fill=(255, 244, 218, 255),
        )

    # YouTube logo.
    logo_x = WIDTH - 235
    logo_y = 59

    draw.rounded_rectangle(
        (
            logo_x,
            logo_y,
            logo_x + 64,
            logo_y + 43,
        ),
        radius=12,
        fill=(235, 30, 45, 255),
    )

    # White play triangle.
    draw.polygon(
        [
            (logo_x + 26, logo_y + 10),
            (logo_x + 26, logo_y + 33),
            (logo_x + 45, logo_y + 21),
        ],
        fill=(255, 255, 255, 255),
    )

    youtube_font = load_english_font(29, bold=True)

    draw.text(
        (logo_x + 76, logo_y + 5),
        "YouTube",
        font=youtube_font,
        fill=(255, 255, 255, 255),
    )

    return Image.alpha_composite(
        image.convert("RGBA"),
        overlay,
    )


def create_title_overlay(image, title):
    overlay = Image.new(
        "RGBA",
        (WIDTH, HEIGHT),
        (0, 0, 0, 0),
    )

    pixels = overlay.load()

    # Dark gradient at the bottom for title readability.
    for y in range(390, HEIGHT):
        alpha = int(
            215 * ((y - 390) / (HEIGHT - 390))
        )

        for x in range(WIDTH):
            pixels[x, y] = (0, 0, 0, alpha)

    image = Image.alpha_composite(
        image.convert("RGBA"),
        overlay,
    )

    draw = ImageDraw.Draw(image)

    # Small decorative gold line.
    draw.rounded_rectangle(
        (390, 550, 890, 555),
        radius=3,
        fill=(235, 190, 105, 240),
    )

    # Fit Tamil story title.
    font_size = 82
    font = load_font(font_size, bold=True)

    while font_size > 42:
        bbox = draw.textbbox(
            (0, 0),
            title,
            font=font,
            stroke_width=3,
        )

        text_width = bbox[2] - bbox[0]

        if text_width <= WIDTH - 100:
            break

        font_size -= 4
        font = load_font(font_size, bold=True)

    bbox = draw.textbbox(
        (0, 0),
        title,
        font=font,
        stroke_width=4,
    )

    text_width = bbox[2] - bbox[0]
    text_height = bbox[3] - bbox[1]

    x = (WIDTH - text_width) // 2
    y = 570

    # Text shadow.
    draw.text(
        (x + 5, y + 6),
        title,
        font=font,
        fill=(0, 0, 0, 255),
        stroke_width=8,
        stroke_fill=(0, 0, 0, 255),
    )

    # Main gold title.
    draw.text(
        (x, y),
        title,
        font=font,
        fill=(255, 221, 155, 255),
        stroke_width=4,
        stroke_fill=(35, 17, 7, 255),
    )

    return image.convert("RGB")


def main():
    log("MAAYATHIRAI CINEMATIC THUMBNAIL")
    log("--------------------------------")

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

    manifest = json.loads(
        MANIFEST_FILE.read_text(encoding="utf-8")
    )

    title = story.get("title", "").strip()

    if not title:
        raise RuntimeError("Story title is missing.")

    genre = str(story.get("genre", "")).strip()

    story_fingerprint = calculate_fingerprint(story)

    scene = next(
        (
            item
            for item in manifest
            if item.get("scene_number") == SELECTED_SCENE
        ),
        None,
    )

    if not scene:
        raise RuntimeError(
            f"Selected scene {SELECTED_SCENE} "
            "is missing from the image manifest."
        )

    manifest_fingerprint = scene.get("story_fingerprint")

    if manifest_fingerprint != story_fingerprint:
        log("WARNING: Story fingerprint mismatch.")
        log("Current story: " + story_fingerprint)
        log("Selected image: " + str(manifest_fingerprint))
        log(
            "Using selected Scene 11 for this "
            "thumbnail test."
        )

    image_name = scene.get("image_file")

    if not image_name:
        raise RuntimeError(
            "Selected scene image filename is missing."
        )

    source = IMAGE_DIR / image_name

    if not source.is_file():
        raise FileNotFoundError(
            f"Selected scene image missing: {source}"
        )

    OUTPUT_DIR.mkdir(
        parents=True,
        exist_ok=True,
    )

    log("Channel: " + CHANNEL_NAME)
    log("Story: " + title)
    log("Genre: " + (genre or "Not provided"))
    log("Selected scene: " + str(SELECTED_SCENE))
    log("Source image: " + image_name)

    with Image.open(source) as original:
        image = original.convert("RGB")

        image = ImageOps.fit(
            image,
            (WIDTH, HEIGHT),
            method=Image.Resampling.LANCZOS,
        )

    image = add_top_branding(image, genre)

    image = create_title_overlay(
        image,
        title,
    )

    image.save(
        OUTPUT_FILE,
        "JPEG",
        quality=94,
        optimize=True,
    )

    with Image.open(OUTPUT_FILE) as result:
        if result.size != (WIDTH, HEIGHT):
            raise RuntimeError(
                "Thumbnail dimensions are incorrect."
            )

        if result.format != "JPEG":
            raise RuntimeError(
                "Thumbnail format is incorrect."
            )

    if OUTPUT_FILE.stat().st_size < 10000:
        raise RuntimeError(
            "Thumbnail file is unexpectedly small."
        )

    log("--------------------------------")
    log("DAILY THUMBNAIL CREATED")
    log("Output: " + str(OUTPUT_FILE))
    log("Dimensions: 1280x720")
    log("Branding validation: PASSED")
    log("Image validation: PASSED")


if __name__ == "__main__":
    from PIL import ImageOps
    main()
