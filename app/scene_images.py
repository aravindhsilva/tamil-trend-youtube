
import os
import re
import io
import json
import time
import base64
import hashlib
from pathlib import Path

import requests
from PIL import Image, UnidentifiedImageError


# ---------------------------------------------------------------------
# Providers
# ---------------------------------------------------------------------
AI_HORDE_API = "https://aihorde.net/api/v2"
AI_HORDE_MODEL_API = (
    "https://models.aihorde.net/api/model_references/v2/image_generation"
)
CLOUDFLARE_MODEL = "@cf/black-forest-labs/flux-1-schnell"

AI_HORDE_API_KEY = os.getenv("AI_HORDE_API_KEY", "").strip()
CLOUDFLARE_ACCOUNT_ID = os.getenv("CLOUDFLARE_ACCOUNT_ID", "").strip()
CLOUDFLARE_API_TOKEN = os.getenv("CLOUDFLARE_API_TOKEN", "").strip()

AI_HORDE_HEADERS = {
    "apikey": AI_HORDE_API_KEY,
    "Client-Agent": "MaayathiraiTamil:1.0:GitHub",
}

# Do not force regeneration of any scenes.
FORCE_REGENERATE_SCENES = set()
PROMPT_VERSION = 2

# 0 = all scenes; 1 = first scene only; 2 = first two scenes.
MAX_SCENES = max(0, int(os.getenv("MAX_SCENES", "0")))

# AI Horde maximum wait.
AI_HORDE_MAX_WAIT_SECONDS = 120
AI_HORDE_POLL_INTERVAL = 5
AI_HORDE_REQUEST_TIMEOUT = 60

# Story and production image output locations.
STORY_FILE = Path("output/story/story.json")
OUTPUT_DIR = Path("output/scene_images")
MANIFEST_FILE = OUTPUT_DIR / "manifest.json"
MISSING_FILE = OUTPUT_DIR / "missing_scenes.json"

# Image dimensions.
WIDTH = 768
HEIGHT = 512
OUTPUT_WIDTH = 1280
OUTPUT_HEIGHT = 720
AI_HORDE_STEPS = 25

NEGATIVE_PROMPT = (
    "nsfw, nude, sexual content, gore, blood, cartoon, anime, "
    "painting, illustration, blurry, low quality, distorted face, "
    "extra fingers, extra limbs, text, watermark, logo"
)


class ProviderError(RuntimeError):
    """Raised when a provider cannot produce a usable image."""


def log(message):
    print(message, flush=True)


def get_json(url, headers=None, timeout=45):
    response = requests.get(url, headers=headers, timeout=timeout)
    response.raise_for_status()
    return response.json()


# ---------------------------------------------------------------------
# Story loading and fingerprint
# ---------------------------------------------------------------------
def load_story():
    if not STORY_FILE.exists():
        raise FileNotFoundError(f"Story file missing: {STORY_FILE}")

    with open(STORY_FILE, encoding="utf-8") as f:
        story = json.load(f)

    scenes = story.get("scenes", [])

    if not scenes:
        raise RuntimeError("No scenes found in story.json")

    return story, scenes


def calculate_story_fingerprint(story):
    story_content = json.dumps(
        story,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )

    return hashlib.sha256(
        story_content.encode("utf-8")
    ).hexdigest()


# ---------------------------------------------------------------------
# AI Horde model selection
# ---------------------------------------------------------------------
def choose_ai_horde_model():
    log("Checking active AI Horde workers...")

    active = get_json(
        f"{AI_HORDE_API}/status/models?type=image",
        AI_HORDE_HEADERS,
    )

    log("Loading official AI Horde model safety metadata...")
    catalogue = get_json(AI_HORDE_MODEL_API)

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
            "baseline": baseline,
        })

    if not candidates:
        raise ProviderError(
            "No active verified SFW AI Horde model available."
        )

    preferred = [
        item for item in candidates
        if "xl" in item["name"].lower()
        or "xl" in item["baseline"].lower()
    ]

    pool = preferred or candidates
    selected = max(pool, key=lambda item: item["workers"])

    log(f"Selected AI Horde model: {selected['name']}")
    log(f"Model baseline: {selected['baseline']}")
    log(f"Available workers: {selected['workers']}")

    return selected["name"]


# ---------------------------------------------------------------------
# Character continuity
# ---------------------------------------------------------------------
def build_character_context(story):
    """Return stable character descriptions keyed by character name."""
    characters = story.get("characters", [])
    descriptions = {}

    for character in characters:
        if not isinstance(character, dict):
            continue

        name = str(character.get("name", "")).strip()
        appearance = str(character.get("appearance", "")).strip()

        if name and appearance:
            descriptions[name.lower()] = f"{name}: {appearance}"

    return descriptions


# ---------------------------------------------------------------------
# Cinematic prompt construction
# ---------------------------------------------------------------------
def build_prompt(scene, story, character_context):
    visual = str(
        scene.get("visual_prompt_english")
        or scene.get("visual_prompt")
        or scene.get("image_prompt")
        or scene.get("description")
        or ""
    ).strip()

    visual_lower = visual.lower()

    scene_characters = [
        description
        for name, description in character_context.items()
        if re.search(rf"\b{re.escape(name)}\b", visual_lower)
    ]

    character_instruction = (
        "Character continuity: " + " ".join(scene_characters)
        if scene_characters
        else "No unnecessary prominent characters."
    )

    title = str(story.get("title", "Tamil fantasy movie"))

    prompt = (
        "Photorealistic live-action South Indian fantasy feature film still, "
        "not CGI, not a 3D render, not an illustration. Real human actors with "
        "natural skin texture, believable anatomy, practical detailed costumes, "
        "authentic historical South Indian architecture where appropriate. "
        "Professional big-budget Indian cinema cinematography, anamorphic lens, "
        "cinematic 16:9 wide composition, physically realistic lighting, "
        "atmospheric depth, subtle volumetric light, natural shadows, "
        "high dynamic range, sharp subject detail and filmic colour grading. "
        "Keep the visual event described below as the main subject; do not "
        "replace it with a generic fantasy portrait. "
        f"Movie: {title}. Scene: {visual}. "
        f"{character_instruction} "
        "Preserve established character appearance, facial identity, age, "
        "hairstyle, costume and body proportions whenever characters appear. "
        "No cartoon, anime, painting, illustration, plastic skin, text, "
        "watermark or logo. Create one coherent live-action cinematic frame."
    )

    # Cloudflare FLUX.1 Schnell prompt length safety margin.
    if len(prompt) > 2000:
        prompt = prompt[:1999].rsplit(" ", 1)[0].rstrip() + "."

    return prompt


# ---------------------------------------------------------------------
# Image validation and output formatting
# ---------------------------------------------------------------------
def save_image_bytes(image_bytes, output_path):
    if not image_bytes or len(image_bytes) < 10000:
        raise ProviderError(
            "Generated image is missing or unexpectedly small."
        )

    try:
        with Image.open(io.BytesIO(image_bytes)) as source:
            source.load()
            image = source.convert("RGB")

        target_ratio = 16 / 9
        source_ratio = image.width / image.height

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
            (OUTPUT_WIDTH, OUTPUT_HEIGHT),
            Image.Resampling.LANCZOS,
        )

        image.save(
            output_path,
            "JPEG",
            quality=92,
            optimize=True,
        )

    except (
        UnidentifiedImageError,
        OSError,
        ValueError,
    ) as exc:
        raise ProviderError(
            "Generated image failed image validation."
        ) from exc

    log(f"Image saved: {output_path}")


def is_valid_image(image_path):
    if not image_path.exists():
        return False

    try:
        with Image.open(image_path) as image:
            image.verify()

        with Image.open(image_path) as image:
            return image.size == (
                OUTPUT_WIDTH,
                OUTPUT_HEIGHT,
            )

    except (
        OSError,
        UnidentifiedImageError,
        ValueError,
    ):
        return False


# ---------------------------------------------------------------------
# AI Horde provider
# ---------------------------------------------------------------------
def submit_ai_horde_generation(model_name, prompt):
    payload = {
        "prompt": prompt + "###" + NEGATIVE_PROMPT,
        "params": {
            "width": WIDTH,
            "height": HEIGHT,
            "steps": AI_HORDE_STEPS,
            "n": 1,
            "cfg_scale": 7,
            "sampler_name": "k_euler",
            "karras": True,
        },
        "models": [model_name],
        "nsfw": False,
        "censor_nsfw": True,
        "r2": True,
        "shared": False,
    }

    response = requests.post(
        f"{AI_HORDE_API}/generate/async",
        headers=AI_HORDE_HEADERS,
        json=payload,
        timeout=AI_HORDE_REQUEST_TIMEOUT,
    )

    response.raise_for_status()

    request_id = response.json().get("id")

    if not request_id:
        raise ProviderError(
            "AI Horde did not return a generation request ID."
        )

    log(f"AI Horde request ID: {request_id}")

    return request_id


def wait_for_ai_horde(request_id):
    deadline = (
        time.monotonic() + AI_HORDE_MAX_WAIT_SECONDS
    )

    log(
        "AI Horde maximum wait: "
        f"{AI_HORDE_MAX_WAIT_SECONDS} seconds."
    )

    while time.monotonic() < deadline:
        status = get_json(
            f"{AI_HORDE_API}/generate/check/{request_id}",
            AI_HORDE_HEADERS,
            timeout=30,
        )

        queue_position = status.get("queue_position", "?")
        wait_time = status.get("wait_time")
        finished = status.get("finished", 0)

        log(
            f"AI Horde queue position: {queue_position} | "
            f"Estimated wait: "
            f"{wait_time if wait_time is not None else '?'} sec | "
            f"Finished: {finished}"
        )

        if status.get("faulted"):
            raise ProviderError(
                "AI Horde reported a generation failure."
            )

        try:
            estimated_wait = float(wait_time)
        except (TypeError, ValueError):
            estimated_wait = None

        if (
            estimated_wait is not None
            and estimated_wait > AI_HORDE_MAX_WAIT_SECONDS
        ):
            raise TimeoutError(
                f"AI Horde estimated wait ({estimated_wait:.0f}s) "
                "exceeds the 120-second limit."
            )

        if status.get("done"):
            return

        remaining = deadline - time.monotonic()

        if remaining <= 0:
            break

        time.sleep(
            min(AI_HORDE_POLL_INTERVAL, remaining)
        )

    raise TimeoutError(
        "AI Horde did not finish within 120 seconds."
    )


def download_ai_horde_image(request_id, output_path):
    result = get_json(
        f"{AI_HORDE_API}/generate/status/{request_id}",
        AI_HORDE_HEADERS,
        timeout=60,
    )

    generations = result.get("generations", [])

    if not generations:
        raise ProviderError(
            "AI Horde returned no generated image."
        )

    generation = generations[0]

    if generation.get("censored") is True:
        raise ProviderError(
            "AI Horde censored the generated image."
        )

    image_value = generation.get("img")

    if not image_value:
        raise ProviderError(
            "AI Horde image data is missing."
        )

    if image_value.startswith(("http://", "https://")):
        response = requests.get(
            image_value,
            timeout=120,
        )
        response.raise_for_status()
        image_bytes = response.content

    else:
        if image_value.startswith("data:"):
            image_value = image_value.split(",", 1)[1]

        image_bytes = base64.b64decode(image_value)

    save_image_bytes(image_bytes, output_path)


# ---------------------------------------------------------------------
# Cloudflare FLUX.1 Schnell fallback
# ---------------------------------------------------------------------
def cloudflare_is_configured():
    return bool(
        CLOUDFLARE_ACCOUNT_ID
        and CLOUDFLARE_API_TOKEN
    )


def generate_with_cloudflare(prompt, output_path):
    if not cloudflare_is_configured():
        raise ProviderError(
            "Cloudflare credentials are missing. Set "
            "CLOUDFLARE_ACCOUNT_ID and CLOUDFLARE_API_TOKEN."
        )

    endpoint = (
        "https://api.cloudflare.com/client/v4/accounts/"
        f"{CLOUDFLARE_ACCOUNT_ID}/ai/run/{CLOUDFLARE_MODEL}"
    )

    payload = {"prompt": prompt}

    log("Starting Cloudflare FLUX.1 Schnell fallback...")

    response = requests.post(
        endpoint,
        headers={
            "Authorization": (
                f"Bearer {CLOUDFLARE_API_TOKEN}"
            ),
            "Content-Type": "application/json",
        },
        json=payload,
        timeout=(20, 180),
    )

    if not response.ok:
        raise ProviderError(
            f"Cloudflare HTTP {response.status_code}: "
            f"{response.text[:3000]}"
        )

    try:
        data = response.json()
    except ValueError as exc:
        raise ProviderError(
            "Cloudflare returned a non-JSON response."
        ) from exc

    if not data.get("success", False):
        raise ProviderError(
            "Cloudflare image generation failed: "
            + json.dumps(
                data.get("errors", data),
                ensure_ascii=False,
            )
        )

    image_value = (
        (data.get("result") or {}).get("image")
    )

    if not image_value:
        raise ProviderError(
            "Cloudflare response did not contain result.image."
        )

    if image_value.startswith("data:"):
        image_value = image_value.split(",", 1)[1]

    try:
        image_bytes = base64.b64decode(image_value)
    except Exception as exc:
        raise ProviderError(
            "Cloudflare returned invalid Base64 image data."
        ) from exc

    save_image_bytes(image_bytes, output_path)

    return CLOUDFLARE_MODEL


# ---------------------------------------------------------------------
# Manifest and reporting
# ---------------------------------------------------------------------
def safe_filename(value):
    value = re.sub(
        r"[^a-zA-Z0-9_-]+",
        "_",
        str(value),
    )

    return value.strip("_")[:55] or "scene"


def load_existing_manifest():
    if not MANIFEST_FILE.exists():
        return []

    try:
        with open(
            MANIFEST_FILE,
            encoding="utf-8",
        ) as f:
            data = json.load(f)

        return data if isinstance(data, list) else []

    except (OSError, json.JSONDecodeError):
        raise RuntimeError(
            "Existing manifest could not be read. "
            "Stopping to protect existing image records."
        )


def save_reports(manifest, missing):
    manifest_tmp = MANIFEST_FILE.with_suffix(".json.tmp")
    missing_tmp = MISSING_FILE.with_suffix(".json.tmp")

    with open(
        manifest_tmp,
        "w",
        encoding="utf-8",
    ) as f:
        json.dump(
            manifest,
            f,
            ensure_ascii=False,
            indent=2,
        )

    os.replace(
        manifest_tmp,
        MANIFEST_FILE,
    )

    with open(
        missing_tmp,
        "w",
        encoding="utf-8",
    ) as f:
        json.dump(
            missing,
            f,
            ensure_ascii=False,
            indent=2,
        )

    os.replace(
        missing_tmp,
        MISSING_FILE,
    )


def build_combined_manifest(
    old_manifest,
    completed,
    story_fingerprint,
):
    """
    Preserve records belonging to other stories.
    Replace only records belonging to the current story.
    """
    preserved = [
        item
        for item in old_manifest
        if isinstance(item, dict)
        and item.get("story_fingerprint") != story_fingerprint
    ]

    current = [
        completed[key]
        for key in sorted(completed)
    ]

    return preserved + current


# ---------------------------------------------------------------------
# Main generation
# ---------------------------------------------------------------------
def main():
    if not AI_HORDE_API_KEY and not cloudflare_is_configured():
        raise RuntimeError(
            "No image provider credentials found. Configure "
            "AI_HORDE_API_KEY or both Cloudflare environment variables."
        )

    if not cloudflare_is_configured():
        log(
            "WARNING: Cloudflare credentials not detected. "
            "AI Horde fallback will not be available."
        )

    OUTPUT_DIR.mkdir(
        parents=True,
        exist_ok=True,
    )

    story, scenes = load_story()
    story_fingerprint = calculate_story_fingerprint(story)

    # Unique filename suffix prevents collisions with images
    # generated for any other story in the shared directory.
    fingerprint_suffix = story_fingerprint[:12]

    scenes_to_process = (
        scenes[:MAX_SCENES]
        if MAX_SCENES > 0
        else scenes
    )

    if not scenes_to_process:
        raise RuntimeError(
            "No scenes selected for generation."
        )

    log("=" * 64)
    log("MAAYATHIRAI - STORY IMAGE GENERATION")
    log("=" * 64)
    log(f"Story: {story.get('title', 'Untitled')}")
    log(f"Total scenes: {len(scenes)}")
    log(f"Selected scenes: {len(scenes_to_process)}")
    log(
        f"Scene limit: "
        f"{MAX_SCENES if MAX_SCENES else 'ALL'}"
    )
    log(f"Story fingerprint: {story_fingerprint[:16]}")
    log(f"Output directory: {OUTPUT_DIR}")
    log(
        f"AI Horde maximum wait: "
        f"{AI_HORDE_MAX_WAIT_SECONDS} seconds"
    )
    log(
        "Cloudflare fallback configured: "
        f"{'Yes' if cloudflare_is_configured() else 'No'}"
    )

    model_name = None

    if AI_HORDE_API_KEY:
        try:
            model_name = choose_ai_horde_model()
        except Exception as exc:
            log(f"AI Horde preflight failed: {exc}")
            log(
                "Cloudflare will be used directly for scenes "
                "that need generation."
            )
    else:
        log(
            "AI Horde API key not detected. "
            "Cloudflare will be used directly."
        )

    character_context = build_character_context(story)
    old_manifest = load_existing_manifest()

    completed = {}

    for item in old_manifest:
        if not isinstance(item, dict):
            continue

        if "scene_number" not in item:
            continue

        if item.get("story_fingerprint") != story_fingerprint:
            continue

        try:
            completed[int(item["scene_number"])] = item
        except (TypeError, ValueError):
            continue

    missing = []

    for index, scene in enumerate(
        scenes_to_process,
        start=1,
    ):
        number = int(
            scene.get("scene_number", index)
        )

        title = str(
            scene.get("scene_title", f"Scene {number}")
        )

        # Include fingerprint in both filenames to prevent
        # overwriting images belonging to another story.
        filename = (
            f"scene_{number:02d}_"
            f"{safe_filename(title)}_"
            f"{fingerprint_suffix}.jpg"
        )

        regenerated_filename = (
            f"scene_{number:02d}_"
            f"{safe_filename(title)}"
            f"_v{PROMPT_VERSION}_"
            f"{fingerprint_suffix}.jpg"
        )

        existing = completed.get(number)

        if existing and existing.get("scene_title") != title:
            existing = None

        if existing and existing.get("image_file"):
            existing_path = (
                OUTPUT_DIR / existing["image_file"]
            )
        else:
            existing_path = OUTPUT_DIR / filename

        log("-" * 64)
        log(
            f"Processing scene {number}/{len(scenes)}: "
            f"{title}"
        )

        force_regenerate = (
            number in FORCE_REGENERATE_SCENES
            and (
                not existing
                or int(existing.get("prompt_version", 1))
                < PROMPT_VERSION
            )
        )

        if (
            existing
            and is_valid_image(existing_path)
            and not force_regenerate
        ):
            log(
                f"Valid matching image found. "
                f"Skipping: {existing_path.name}"
            )
            continue

        if force_regenerate:
            log(
                f"Scene {number} selected for prompt-v"
                f"{PROMPT_VERSION} regeneration. "
                "The original image will be preserved."
            )
            filename = regenerated_filename
        else:
            log(
                "Matching image missing or invalid. "
                "Starting generation."
            )

        prompt = build_prompt(
            scene,
            story,
            character_context,
        )

        success = False
        image_source = None
        model_used = None
        errors = []

        # Primary provider: AI Horde.
        if AI_HORDE_API_KEY and model_name:
            try:
                log("Trying AI Horde first...")

                request_id = submit_ai_horde_generation(
                    model_name,
                    prompt,
                )

                wait_for_ai_horde(request_id)

                download_ai_horde_image(
                    request_id,
                    OUTPUT_DIR / filename,
                )

                success = True
                image_source = "ai_horde"
                model_used = model_name

            except Exception as exc:
                errors.append(f"AI Horde: {exc}")
                log(f"AI Horde unavailable: {exc}")

        # Fallback provider: Cloudflare FLUX.1 Schnell.
        if (
            not success
            and cloudflare_is_configured()
        ):
            try:
                log(
                    "Switching to Cloudflare FLUX.1 Schnell..."
                )

                model_used = generate_with_cloudflare(
                    prompt,
                    OUTPUT_DIR / filename,
                )

                success = True
                image_source = "cloudflare"

            except Exception as exc:
                errors.append(f"Cloudflare: {exc}")
                log(
                    f"Cloudflare fallback failed: {exc}"
                )

        if success:
            completed[number] = {
                "scene_number": number,
                "scene_title": title,
                "story_fingerprint": story_fingerprint,
                "image_file": filename,
                "image_source": image_source,
                "model": model_used,
                "width": OUTPUT_WIDTH,
                "height": OUTPUT_HEIGHT,
                "prompt_version": PROMPT_VERSION,
            }

            log(
                f"SUCCESS: Scene {number} generated "
                f"using {image_source}."
            )

        else:
            if (
                not existing
                or not is_valid_image(existing_path)
            ):
                completed.pop(number, None)

            missing.append({
                "scene_number": number,
                "scene_title": title,
                "story_fingerprint": story_fingerprint,
                "reason": (
                    " | ".join(errors)
                    if errors
                    else "No provider available."
                ),
            })

            log(
                f"FAILED: Scene {number} "
                "could not be generated."
            )

        manifest = build_combined_manifest(
            old_manifest,
            completed,
            story_fingerprint,
        )

        save_reports(
            manifest,
            missing,
        )

    # Final manifest: retain all other story records.
    manifest = build_combined_manifest(
        old_manifest,
        completed,
        story_fingerprint,
    )

    save_reports(
        manifest,
        missing,
    )

    # Validate only the scenes selected for this run.
    selected_by_number = {
        int(scene.get("scene_number", index)):
        str(scene.get("scene_title", f"Scene {index}"))
        for index, scene in enumerate(
            scenes_to_process,
            start=1,
        )
    }

    completed_selected = set()

    for number, title in selected_by_number.items():
        item = completed.get(number)

        if not item or item.get("scene_title") != title:
            continue

        image_file = item.get("image_file")

        if not image_file:
            continue

        image_path = OUTPUT_DIR / image_file

        if is_valid_image(image_path):
            completed_selected.add(number)

    missing_count = (
        len(selected_by_number) - len(completed_selected)
    )

    log("=" * 64)
    log("GENERATION SUMMARY")
    log(f"Total story scenes: {len(scenes)}")
    log(f"Selected scenes: {len(selected_by_number)}")
    log(
        f"Completed selected images: "
        f"{len(completed_selected)}"
    )
    log(f"Missing selected images: {missing_count}")
    log("=" * 64)

    if missing_count:
        raise RuntimeError(
            "Some selected scene images were not generated. "
            "Completed images and manifest have been saved; "
            "rerun to resume."
        )

    if MAX_SCENES > 0 and len(scenes_to_process) < len(scenes):
        log(
            "SUCCESS: Selected test scenes generated. "
            "Remaining scenes have not been processed."
        )
    else:
        log("SUCCESS: All scene images generated.")


if __name__ == "__main__":
    main()
