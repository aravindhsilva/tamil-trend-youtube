
import os
import re
import io
import json
import time
import base64
from pathlib import Path

import requests
from PIL import Image, UnidentifiedImageError

API = "https://aihorde.net/api/v2"
MODEL_API = "https://models.aihorde.net/api/model_references/v2/image_generation"

API_KEY = os.getenv("AI_HORDE_API_KEY")

HEADERS = {
    "apikey": API_KEY or "",
    "Client-Agent": "TamilTrendYouTube:1.0:GitHub"
}

STORY_FILE = Path("output/story/story.json")
OUTPUT_DIR = Path("output/scene_images")
MANIFEST_FILE = OUTPUT_DIR / "manifest.json"
MISSING_FILE = OUTPUT_DIR / "missing_scenes.json"

WIDTH = 768
HEIGHT = 512
OUTPUT_WIDTH = 1280
OUTPUT_HEIGHT = 720

STEPS = 25
POLL_INTERVAL = 5

# Increased from 12 to 25 minutes
GENERATION_TIMEOUT = 1500

MAX_ATTEMPTS = 2

NEGATIVE_PROMPT = (
    "nsfw, nude, sexual content, gore, blood, cartoon, anime, "
    "painting, illustration, blurry, low quality, distorted face, "
    "extra fingers, extra limbs, text, watermark, logo"
)


def log(message):
    print(message, flush=True)


def get_json(url, headers=None, timeout=45):
    response = requests.get(
        url,
        headers=headers,
        timeout=timeout
    )
    response.raise_for_status()
    return response.json()


def load_story():
    if not STORY_FILE.exists():
        raise FileNotFoundError(
            f"Story file missing: {STORY_FILE}"
        )

    with open(STORY_FILE, encoding="utf-8") as f:
        story = json.load(f)

    scenes = story.get("scenes", [])

    if not scenes:
        raise RuntimeError("No scenes found in story.json")

    return story, scenes


def choose_model():
    log("Checking active AI Horde workers...")

    active = get_json(
        f"{API}/status/models?type=image",
        HEADERS
    )

    log("Loading official model safety metadata...")

    catalogue = get_json(MODEL_API)

    candidates = []

    for item in active:
        name = item.get("name", "")
        workers = item.get("count", 0)

        if not name or workers <= 0:
            continue

        metadata = catalogue.get(name)

        if not isinstance(metadata, dict):
            continue

        if metadata.get("nsfw") is not False:
            log(f"Skipping NSFW/unverified model: {name}")
            continue

        if "nsfw" in name.lower():
            log(f"Skipping NSFW model name: {name}")
            continue

        baseline = str(metadata.get("baseline", ""))

        candidates.append({
            "name": name,
            "workers": workers,
            "baseline": baseline
        })

    if not candidates:
        raise RuntimeError(
            "No active verified SFW AI Horde model available."
        )

    preferred = [
        item for item in candidates
        if "xl" in item["name"].lower()
        or "xl" in item["baseline"].lower()
    ]

    pool = preferred or candidates

    selected = max(
        pool,
        key=lambda item: item["workers"]
    )

    log(f"Selected model: {selected['name']}")
    log(f"Model baseline: {selected['baseline']}")
    log(f"Available workers: {selected['workers']}")

    return selected["name"]


def build_character_context(story):
    characters = story.get("characters", [])

    descriptions = []

    for character in characters:
        if not isinstance(character, dict):
            continue

        name = str(character.get("name", "")).strip()

        appearance = str(
            character.get("appearance", "")
        ).strip()

        if name and appearance:
            descriptions.append(
                f"{name}: {appearance}"
            )

    return " ".join(descriptions)


def build_prompt(scene, story, character_context):
    visual = str(
        scene.get("visual_prompt_english", "")
    ).strip()

    if not visual:
        visual = str(
            scene.get("image_search_query", "")
        ).strip()

    if not visual:
        visual = str(
            scene.get("scene_title", "Ancient Indian fantasy scene")
        )

    title = str(
        story.get("title", "Tamil fantasy movie")
    )

    return (
        "Photorealistic cinematic live-action fantasy movie still. "
        "Realistic South Indian environment, realistic human anatomy, "
        "natural skin texture, detailed costumes and architecture. "
        "Professional Indian feature-film cinematography. "
        "Wide cinematic composition, realistic lighting, "
        "atmospheric depth, volumetric light, natural shadows, "
        "high detail, realistic camera lens, film-quality image. "
        "No cartoon, no anime, no painting, no illustration. "
        f"Movie title: {title}. "
        f"Scene description: {visual}. "
        f"Recurring character descriptions: {character_context}. "
        "Maintain the described character appearance consistently. "
        "Use the same costume and physical characteristics wherever "
        "the same character appears. "
        "Create a visually coherent cinematic scene."
    )


def submit_generation(model_name, prompt):
    payload = {
        "prompt": prompt + "###" + NEGATIVE_PROMPT,
        "params": {
            "width": WIDTH,
            "height": HEIGHT,
            "steps": STEPS,
            "n": 1,
            "cfg_scale": 7,
            "sampler_name": "k_euler",
            "karras": True
        },
        "models": [model_name],
        "nsfw": False,
        "censor_nsfw": True,
        "r2": True,
        "shared": False
    }

    response = requests.post(
        f"{API}/generate/async",
        headers=HEADERS,
        json=payload,
        timeout=60
    )

    response.raise_for_status()

    request_id = response.json().get("id")

    if not request_id:
        raise RuntimeError(
            "AI Horde did not return a generation request ID."
        )

    log(f"Request ID: {request_id}")

    return request_id


def wait_for_generation(request_id):
    deadline = time.time() + GENERATION_TIMEOUT

    log(
        f"Waiting up to {GENERATION_TIMEOUT // 60} minutes "
        "for AI Horde generation..."
    )

    while time.time() < deadline:
        time.sleep(POLL_INTERVAL)

        status = get_json(
            f"{API}/generate/check/{request_id}",
            HEADERS,
            timeout=30
        )

        log(
            f"Queue position: {status.get('queue_position', '?')} | "
            f"Wait time: {status.get('wait_time', '?')} sec | "
            f"Finished: {status.get('finished', 0)}"
        )

        if status.get("faulted"):
            raise RuntimeError(
                "AI Horde reported a generation failure."
            )

        if status.get("done"):
            return

    raise TimeoutError(
        "AI Horde generation exceeded 25 minutes."
    )


def download_image(request_id, output_path):
    result = get_json(
        f"{API}/generate/status/{request_id}",
        HEADERS,
        timeout=60
    )

    generations = result.get("generations", [])

    if not generations:
        raise RuntimeError(
            "No generated image returned by AI Horde."
        )

    generation = generations[0]

    if generation.get("censored") is True:
        raise RuntimeError(
            "AI Horde censored the generated image."
        )

    image_value = generation.get("img")

    if not image_value:
        raise RuntimeError(
            "Generated image data is missing."
        )

    if image_value.startswith(("http://", "https://")):
        response = requests.get(
            image_value,
            timeout=120
        )
        response.raise_for_status()
        image_bytes = response.content

    else:
        if image_value.startswith("data:"):
            image_value = image_value.split(",", 1)[1]

        image_bytes = base64.b64decode(image_value)

    if len(image_bytes) < 10000:
        raise RuntimeError(
            "Generated image is unexpectedly small."
        )

    try:
        with Image.open(io.BytesIO(image_bytes)) as image:
            image.load()
            image = image.convert("RGB")

            target_ratio = 16 / 9
            source_ratio = image.width / image.height

            if source_ratio > target_ratio:
                new_width = int(
                    image.height * target_ratio
                )

                left = (image.width - new_width) // 2

                image = image.crop((
                    left,
                    0,
                    left + new_width,
                    image.height
                ))

            else:
                new_height = int(
                    image.width / target_ratio
                )

                top = (image.height - new_height) // 2

                image = image.crop((
                    0,
                    top,
                    image.width,
                    top + new_height
                ))

            image = image.resize(
                (OUTPUT_WIDTH, OUTPUT_HEIGHT),
                Image.Resampling.LANCZOS
            )

            image.save(
                output_path,
                "JPEG",
                quality=92,
                optimize=True
            )

    except (
        UnidentifiedImageError,
        OSError,
        ValueError
    ) as exc:
        raise RuntimeError(
            "Generated image failed validation."
        ) from exc

    log(f"Image saved: {output_path}")


def safe_filename(value):
    value = re.sub(
        r"[^a-zA-Z0-9_-]+",
        "_",
        str(value)
    )

    return value.strip("_")[:55] or "scene"


def load_existing_manifest():
    if not MANIFEST_FILE.exists():
        return []

    try:
        with open(MANIFEST_FILE, encoding="utf-8") as f:
            data = json.load(f)

        return data if isinstance(data, list) else []

    except (
        OSError,
        json.JSONDecodeError
    ):
        return []


def save_reports(manifest, missing):
    with open(
        MANIFEST_FILE,
        "w",
        encoding="utf-8"
    ) as f:
        json.dump(
            manifest,
            f,
            ensure_ascii=False,
            indent=2
        )

    with open(
        MISSING_FILE,
        "w",
        encoding="utf-8"
    ) as f:
        json.dump(
            missing,
            f,
            ensure_ascii=False,
            indent=2
        )


def is_valid_image(image_path):
    if not image_path.exists():
        return False

    try:
        with Image.open(image_path) as image:
            image.verify()

        with Image.open(image_path) as image:
            return image.size == (OUTPUT_WIDTH, OUTPUT_HEIGHT)

    except (
        OSError,
        UnidentifiedImageError,
        ValueError
    ):
        return False


def main():
    if not API_KEY:
        raise RuntimeError(
            "AI_HORDE_API_KEY GitHub secret is missing."
        )

    OUTPUT_DIR.mkdir(
        parents=True,
        exist_ok=True
    )

    story, scenes = load_story()

    log("=" * 60)
    log("TAMIL CINEMATIC SCENE IMAGE GENERATION")
    log("=" * 60)

    log(f"Story: {story.get('title', 'Untitled')}")
    log(f"Total scenes: {len(scenes)}")

    model_name = choose_model()

    character_context = build_character_context(story)

    manifest = load_existing_manifest()

    completed = {}

    for item in manifest:
        if not isinstance(item, dict):
            continue

        if "scene_number" not in item:
            continue

        completed[int(item["scene_number"])] = item

    missing = []

    for index, scene in enumerate(scenes, start=1):
        number = int(
            scene.get("scene_number", index)
        )

        title = str(
            scene.get("scene_title", f"Scene {number}")
        )

        filename = (
            f"scene_{number:02d}_"
            f"{safe_filename(title)}.jpg"
        )

        existing = completed.get(number)

        # Prefer the actual filename recorded in the manifest.
        if existing and existing.get("image_file"):
            existing_path = (
                OUTPUT_DIR / existing["image_file"]
            )
        else:
            existing_path = OUTPUT_DIR / filename

        log("-" * 60)
        log(
            f"Processing scene {number}/{len(scenes)}: {title}"
        )

        if existing and is_valid_image(existing_path):
            log(
                f"Valid existing image found. Skipping: "
                f"{existing_path.name}"
            )
            continue

        log("Image missing or invalid. Starting generation.")

        prompt = build_prompt(
            scene,
            story,
            character_context
        )

        success = False
        last_error = None

        for attempt in range(1, MAX_ATTEMPTS + 1):
            try:
                log(
                    f"Generation attempt {attempt}/{MAX_ATTEMPTS}"
                )

                request_id = submit_generation(
                    model_name,
                    prompt
                )

                wait_for_generation(request_id)

                download_image(
                    request_id,
                    OUTPUT_DIR / filename
                )

                success = True
                break

            except Exception as exc:
                last_error = str(exc)

                log(
                    f"Attempt failed: {last_error}"
                )

                if attempt < MAX_ATTEMPTS:
                    log("Waiting 10 seconds before retry...")
                    time.sleep(10)

        if success:
            completed[number] = {
                "scene_number": number,
                "scene_title": title,
                "image_file": filename,
                "image_source": "ai_horde",
                "model": model_name,
                "width": OUTPUT_WIDTH,
                "height": OUTPUT_HEIGHT
            }

        else:
            missing.append({
                "scene_number": number,
                "scene_title": title,
                "reason": last_error
            })

        manifest = [
            completed[key]
            for key in sorted(completed)
        ]

        save_reports(manifest, missing)

    manifest = [
        completed[key]
        for key in sorted(completed)
    ]

    save_reports(manifest, missing)

    log("=" * 60)
    log("GENERATION SUMMARY")
    log(f"Total scenes: {len(scenes)}")
    log(f"Completed images: {len(manifest)}")
    log(f"Missing images: {len(missing)}")
    log("=" * 60)

    if missing or len(manifest) != len(scenes):
        raise RuntimeError(
            "Not all scene images were generated. "
            "Completed images and manifest have been saved."
        )

    log("SUCCESS: All scene images generated.")


if __name__ == "__main__":
    main()
