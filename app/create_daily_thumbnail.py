import json
from pathlib import Path

from PIL import Image, ImageOps


ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / "output" / "scene_images" / "manifest.json"
IMAGE_DIR = ROOT / "output" / "scene_images"
OUTPUT_DIR = ROOT / "output" / "daily"
OUTPUT_FILE = OUTPUT_DIR / "maayathirai_thumbnail.jpg"


def main():
    if not MANIFEST.is_file():
        raise FileNotFoundError(f"Manifest missing: {MANIFEST}")

    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))

    scene = next(
        (item for item in manifest if item.get("scene_number") == 1),
        None,
    )

    if not scene:
        raise RuntimeError("Scene 1 missing from image manifest")

    image_name = scene.get("image_file")
    if not image_name:
        raise RuntimeError("Scene 1 image filename missing")

    source = IMAGE_DIR / image_name

    if not source.is_file():
        raise FileNotFoundError(f"Scene 1 image missing: {source}")

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    with Image.open(source) as image:
        image = ImageOps.fit(
            image.convert("RGB"),
            (1280, 720),
            method=Image.Resampling.LANCZOS,
        )
        image.save(
            OUTPUT_FILE,
            "JPEG",
            quality=92,
            optimize=True,
        )

    with Image.open(OUTPUT_FILE) as result:
        if result.size != (1280, 720):
            raise RuntimeError("Thumbnail dimensions are incorrect")

    print("DAILY THUMBNAIL CREATED")
    print("Source:", image_name)
    print("Output:", OUTPUT_FILE)
    print("Dimensions: 1280x720")


if __name__ == "__main__":
    main()