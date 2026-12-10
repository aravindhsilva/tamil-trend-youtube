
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
STEPS = 25
POLL_INTERVAL = 5
GENERATION_TIMEOUT = 720
MAX_ATTEMPTS = 2

NEGATIVE_PROMPT = (
    "nsfw, nude, sexual content, gore, blood, cartoon, anime, "
    "painting, illustration, blurry, low quality, distorted face, "
    "extra fingers, extra limbs, text, watermark, logo"
)


def log(message):
    print(message, flush=True)


def get_json(url, headers=None, timeout=45):
    response = requests.get(url, headers=headers, timeout=timeout)
    response.raise_for_status()
    return response.json()


def load_story():
    if not STORY_FILE.exists():
        raise FileNotFoundError(f"Story file missing: {STORY_FILE}")

    with open(STORY_FILE, encoding="utf-8") as f:
        story = json.load(f)

    scenes = story.get("scenes", [])
    if not scenes:
        raise RuntimeError("No scenes found in story.json")

    return story, scenes


def choose_model():
    log("Checking active AI Horde image workers...")

    active = get_json(
        f"{API}/status/models?type=image",
        headers=HEADERS
    )

    catalogue = get_json(MODEL_API)

    candidates = []

    for item in active:
        name = item.get("name", "")
        workers = item.get("count", 0)
        metadata = catalogue.get(name)

        if not name or workers <= 0:
            continue

        if not isinstance(metadata, dict):
            continue

        if metadata.get("nsfw") is not False:
            continue

        if "nsfw" in name.lower():
            continue

        baseline = str(metadata.get("baseline", ""))

        candidates.append({
            "name": name,
            "workers": workers,
            "baseline": baseline
        })

    if not candidates:
        raise RuntimeError("No active verified SFW AI Horde model found.")

    sdxl = [
        x for x in candidates
        if "xl" in x["baseline"].lower()
        or "xl" in x["name"].lower()
    ]

    pool = sdxl or candidates
    selected = max(pool, key=lambda x: x["workers"])

    log(f"Selected model: {selected['name']}")
    log(f"Model baseline: {selected['baseline']}")
    log(f"Available workers: {selected['workers']}")

    return selected["name"]


def build_prompt(scene, story):
    visual = str(scene.get("visual_prompt_english", "")).strip()

    if not visual:
        visual = str(scene.get("image_search_query", "ancient Indian temple"))

    character_lines = []

    for character in story.get("characters", []):
        name = str(character.get("name", "")).strip()
        appearance = str(character.get("appearance", "")).strip()

        if name and appearance:
            character_lines.append(f"{name}: {appearance}")

    character_context = " ".join(character_lines)

    prompt = (
        "Photorealistic cinematic live-action fantasy movie still. "
        "Professional Indian feature-film cinematography. "
        "Realistic human anatomy, natural skin texture, realistic "
        "fabric and stone textures, physically accurate lighting. "
        "Wide 16:9 cinematic composition. "
        "No illustration, no cartoon, no painting. "
        f"Story title: {story.get('title', 'Tamil fantasy movie')}. "
        f"Scene: {visual}. "
        f"Character appearance continuity: {character_context}. "
        "Keep recurring characters visually consistent with their "
        "descriptions. Dramatic but natural lighting, atmospheric "
        "depth, detailed environment, film-quality composition."
    )

    return prompt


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
        raise RuntimeError("AI Horde did not return a request ID.")

    log(f"Request ID: {request_id}")
    return request_id


def wait_for_generation(request_id):
    deadline = time.time() + GENERATION_TIMEOUT

    while time.time() < deadline:
        time.sleep(POLL_INTERVAL)

        status = get_json(
            f"{API}/generate/check/{request_id}",
            headers=HEADERS,
            timeout=30
        )

        log(
            f"Queue: {status.get('queue_position', '?')} | "
            f"Wait: {status.get('wait_time', '?')} sec | "
            f"Finished: {status.get('finished', 0)}"
        )

        if status.get("faulted"):
            raise RuntimeError("AI Horde generation failed.")

        if status.get("done"):
            return

    raise TimeoutError("AI Horde generation exceeded 12 minutes.")


def download_image(request_id, output_path):
    result = get_json(
        f"{API}/generate/status/{request_id}",
        headers=HEADERS,
        timeout=60
    )

    generations = result.get("generations", [])

    if not generations:
        raise RuntimeError("No generated image returned.")

    generation = generations[0]

    if generation.get("censored") is True:
        raise RuntimeError("AI Horde censored this image.")

    image_value = generation.get("img")

    if not image_value:
        raise RuntimeError("Image data missing.")

    if image_value.startswith(("http://", "https://")):
        response = requests.get(image_value, timeout=120)
        response.raise_for_status()
        image_bytes = response.content
    else:
        if image_value.startswith("data:"):
            image_value = image_value.split(",", 1)[1]

        image_bytes = base64.b64decode(image_value)

    if len(image_bytes) < 10000:
        raise RuntimeError("Image data is unexpectedly small.")

    try:
        with Image.open(io.BytesIO(image_bytes)) as image:
            image.load()
            image = image.convert("RGB")

            # Crop to 16:9 without stretching.
            target_ratio = 16 / 9
            source_ratio = image.width / image.height

            if source_ratio > target_ratio:
                new_width = int(image.height * target_ratio)
                left = (image.width - new_width) // 2
                image = image.crop(
                    (left, 0, left + new_width, image.height)
                )
            else:
                new_height = int(image.width / target_ratio)
                top = (image.height - new_height) // 2
                image = image.crop(
                    (0, top, image.width, top + new_height)
                )

            image = image.resize(
                (1280, 720),
                Image.Resampling.LANCZOS
            )

            image.save(output_path, "JPEG", quality=92, optimize=True)

    except (UnidentifiedImageError, OSError, ValueError) as exc:
        raise RuntimeError("Generated image could not be validated.") from exc

    log(f"Saved image: {output_path}")


def safe_filename(value):
    value = re.sub(r"[^a-zA-Z0-9_-]+", "_", str(value))
    return value.strip("_")[:55] or "scene"


def load_existing_manifest():
    if not MANIFEST_FILE.exists():
        return []

    try:
        with open(MANIFEST_FILE, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, json.JSONDecodeError):
        return []


def save_reports(manifest, missing):
    with open(MANIFEST_FILE, "w", encoding="utf-8") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=2)

    with open(MISSING_FILE, "w", encoding="utf-8") as f:
        json.dump(missing, f, ensure_ascii=False, indent=2)


def main():
    if not API_KEY:
        raise RuntimeError("AI_HORDE_API_KEY secret is missing.")

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    story, scenes = load_story()

    log("=" * 60)
    log("TAMIL CINEMATIC AI HORDE SCENE GENERATION")
    log("=" * 60)
    log(f"Story: {story.get('title', 'Untitled')}")
    log(f"Total scenes: {len(scenes)}")

    model_name = choose_model()

    manifest = load_existing_manifest()
    completed = {
        int(item["scene_number"]): item
        for item in manifest
        if "scene_number" in item
    }

    missing = []

    for index, scene in enumerate(scenes, start=1):
        number = int(scene.get("scene_number", index))
        title = str(scene.get("scene_title", f"Scene {number}"))

        filename = (
            f"scene_{number:02d}_{safe_filename(title)}.jpg"
        )
        output_path = OUTPUT_DIR / filename

        log("-" * 60)
        log(f"Processing scene {number}/{len(scenes)}: {title}")

        existing = completed.get(number)

        if existing and output_path.exists():
            try:
                with Image.open(output_path) as image:
                    image.verify()
                log("Existing valid image found. Skipping generation.")
                continue
            except Exception:
                log("Existing image invalid. Regenerating.")

        prompt = build_prompt(scene, story)
        success = False
        last_error = None

        for attempt in range(1, MAX_ATTEMPTS + 1):
            try:
                log(f"Generation attempt {attempt}/{MAX_ATTEMPTS}")

                request_id = submit_generation(model_name, prompt)
                wait_for_generation(request_id)
                download_image(request_id, output_path)

                success = True
                break

            except Exception as exc:
                last_error = str(exc)
                log(f"Generation attempt failed: {last_error}")

                if attempt < MAX_ATTEMPTS:
                    time.sleep(10)

        if success:
            completed[number] = {
                "scene_number": number,
                "scene_title": title,
                "image_file": filename,
                "image_source": "ai_horde",
                "model": model_name,
                "width": 1280,
                "height": 720
            }
        else:
            missing.append({
                "scene_number": number,
                "scene_title": title,
                "reason": last_error
            })

        manifest = [
            completed[key] for key in sorted(completed)
        ]
        save_reports(manifest, missing)

    manifest = [completed[key] for key in sorted(completed)]
    save_reports(manifest, missing)

    log("=" * 60)
    log("IMAGE GENERATION SUMMARY")
    log(f"Scenes: {len(scenes)}")
    log(f"Images completed: {len(manifest)}")
    log(f"Images missing: {len(missing)}")
    log(f"Manifest: {MANIFEST_FILE}")
    log("=" * 60)

    if missing or len(manifest) != len(scenes):
        raise RuntimeError(
            f"Only {len(manifest)} of {len(scenes)} scene images completed. "
            "Completed images are saved and can be reused on rerun."
        )

    log("SUCCESS: All scene images generated.")


if __name__ == "__main__":
    main()
