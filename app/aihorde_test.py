
import os
import time
import base64
from io import BytesIO
from pathlib import Path

import requests
from PIL import Image, UnidentifiedImageError


# ============================================================
# CONFIGURATION
# ============================================================

API = "https://aihorde.net/api/v2"

MODEL_API = (
    "https://models.aihorde.net/api/"
    "model_references/v2/image_generation"
)

API_KEY = os.environ.get("AI_HORDE_API_KEY")

if not API_KEY:
    raise RuntimeError("AI_HORDE_API_KEY GitHub secret is missing")

HEADERS = {
    "apikey": API_KEY,
    "Client-Agent": "TamilTrendYouTube:1.0:GitHub"
}

OUTPUT_DIR = Path("output/aihorde_test")
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

OUTPUT_IMAGE = OUTPUT_DIR / "cinematic_test.png"

GENERATION_TIMEOUT = 480
POLL_INTERVAL = 5


# ============================================================
# IMAGE PROMPTS
# ============================================================

POSITIVE_PROMPT = (
    "Photorealistic cinematic movie still of a magnificent ancient "
    "South Indian Dravidian stone temple in a misty mountain forest "
    "at sunrise. Intricate granite carvings, enormous traditional "
    "temple pillars, ancient architecture, golden sunlight passing "
    "through trees, atmospheric mountain fog, realistic natural "
    "textures, dramatic cinematic lighting, volumetric light rays, "
    "professional film cinematography, wide establishing shot, "
    "35mm lens, realistic photography, high detail, natural colors."
)

NEGATIVE_PROMPT = (
    "nsfw, nude, naked, sexual content, erotic, pornography, "
    "gore, blood, blurry, low quality, cartoon, anime, painting, "
    "illustration, distorted architecture, text, watermark."
)


# ============================================================
# HTTP HELPER
# ============================================================

def get_json(url, headers=None, params=None, timeout=45):

    response = requests.get(
        url,
        headers=headers,
        params=params,
        timeout=timeout
    )

    response.raise_for_status()

    return response.json()


# ============================================================
# GET VERIFIED SFW MODELS
# ============================================================

def get_available_model():

    print("Checking active AI Horde image workers...")

    active_models = get_json(
        f"{API}/status/models",
        headers=HEADERS,
        params={"type": "image"},
        timeout=45
    )

    print("Loading official model safety metadata...")

    catalogue = get_json(
        MODEL_API,
        timeout=45
    )

    if not isinstance(active_models, list):
        raise RuntimeError("Unexpected active-model response")

    if not isinstance(catalogue, dict):
        raise RuntimeError("Unexpected model catalogue response")

    candidates = []

    for worker_model in active_models:

        name = worker_model.get("name", "")
        worker_count = worker_model.get("count", 0)

        if not name or worker_count <= 0:
            continue

        metadata = catalogue.get(name)

        # Never select a model without official metadata.
        if not isinstance(metadata, dict):
            print("Skipping unverified model:", name)
            continue

        # Only accept models explicitly marked SFW.
        if metadata.get("nsfw") is not False:
            print("Skipping NSFW/unverified model:", name)
            continue

        if "nsfw" in name.lower():
            print("Skipping NSFW-named model:", name)
            continue

        baseline = str(metadata.get("baseline", ""))

        candidates.append({
            "name": name,
            "workers": worker_count,
            "baseline": baseline
        })

    if not candidates:
        raise RuntimeError(
            "No active models with verified SFW metadata. "
            "Please try again later."
        )

    # Prefer SDXL models for detailed cinematic scenes.
    sdxl_candidates = [
        item for item in candidates
        if "xl" in item["baseline"].lower()
        or "xl" in item["name"].lower()
    ]

    selected_pool = (
        sdxl_candidates if sdxl_candidates else candidates
    )

    selected = max(
        selected_pool,
        key=lambda item: item["workers"]
    )

    print("------------------------------------------")
    print("Selected model:", selected["name"])
    print("Model baseline:", selected["baseline"])
    print("Available workers:", selected["workers"])
    print("Verified SFW metadata: YES")
    print("------------------------------------------")

    return selected["name"]


# ============================================================
# SUBMIT GENERATION REQUEST
# ============================================================

def submit_generation(model_name):

    payload = {
        "prompt": POSITIVE_PROMPT + "###" + NEGATIVE_PROMPT,

        "params": {
            "width": 768,
            "height": 512,
            "steps": 25,
            "n": 1,
            "cfg_scale": 7,
            "sampler_name": "k_euler",
            "karras": True
        },

        "models": [model_name],

        # This is a safe-for-work request.
        "nsfw": False,

        # Keep the safety filter enabled.
        "censor_nsfw": True,

        "r2": True,
        "shared": False
    }

    print("Submitting SFW image-generation request...")

    response = requests.post(
        f"{API}/generate/async",
        headers=HEADERS,
        json=payload,
        timeout=60
    )

    response.raise_for_status()

    result = response.json()

    request_id = result.get("id")

    if not request_id:
        raise RuntimeError(
            f"AI Horde did not return a request ID: {result}"
        )

    print("Request ID:", request_id)

    return request_id


# ============================================================
# WAIT FOR GENERATION
# ============================================================

def wait_for_generation(request_id):

    print("Waiting for image generation...")

    deadline = time.time() + GENERATION_TIMEOUT

    while time.time() < deadline:

        time.sleep(POLL_INTERVAL)

        status = get_json(
            f"{API}/generate/check/{request_id}",
            headers=HEADERS,
            timeout=30
        )

        print(
            "Queue position:", status.get("queue_position", "?"),
            "| Wait time:", status.get("wait_time", "?"),
            "| Finished:", status.get("finished", 0)
        )

        if status.get("faulted"):
            raise RuntimeError(
                "AI Horde reported a generation failure"
            )

        if status.get("done"):
            print("Generation completed.")
            return

    raise TimeoutError(
        "Image generation did not finish within 8 minutes"
    )


# ============================================================
# DOWNLOAD AND VALIDATE IMAGE
# ============================================================

def download_image(request_id):

    print("Retrieving generated image...")

    result = get_json(
        f"{API}/generate/status/{request_id}",
        headers=HEADERS,
        timeout=60
    )

    generations = result.get("generations", [])

    if not generations:
        raise RuntimeError("AI Horde returned no images")

    generation = generations[0]

    if generation.get("censored") is True:
        raise RuntimeError(
            "AI Horde marked the result as censored. "
            "Rejecting the placeholder."
        )

    image_value = generation.get("img")

    if not image_value:
        raise RuntimeError("Generated image data is missing")

    # Some responses contain an image URL.
    if image_value.startswith(("http://", "https://")):

        response = requests.get(
            image_value,
            timeout=120
        )

        response.raise_for_status()

        image_bytes = response.content

    else:

        # Other responses contain Base64 image data.
        if image_value.startswith("data:"):
            image_value = image_value.split(",", 1)[1]

        try:
            image_bytes = base64.b64decode(
                image_value,
                validate=True
            )
        except Exception as exc:
            raise RuntimeError(
                "Could not decode AI Horde image data"
            ) from exc

    if len(image_bytes) < 10000:
        raise RuntimeError("Image response is unexpectedly small")

    # Validate the real image format, then convert to PNG.
    try:

        with Image.open(BytesIO(image_bytes)) as image:

            print("Original format:", image.format)
            print("Original dimensions:", image.size)

            image.verify()

        with Image.open(BytesIO(image_bytes)) as image:

            image = image.convert("RGB")

            image.save(
                OUTPUT_IMAGE,
                format="PNG"
            )

    except (UnidentifiedImageError, OSError, ValueError) as exc:

        raise RuntimeError(
            "AI Horde returned data that is not a valid image"
        ) from exc

    print("------------------------------------------")
    print("IMAGE GENERATION SUCCESS")
    print("Saved:", OUTPUT_IMAGE)
    print("Image size:", OUTPUT_IMAGE.stat().st_size, "bytes")
    print("------------------------------------------")


# ============================================================
# MAIN
# ============================================================

def main():

    print("=" * 55)
    print("TAMIL YOUTUBE - SFW CINEMATIC IMAGE TEST")
    print("=" * 55)

    model_name = get_available_model()

    request_id = submit_generation(model_name)

    wait_for_generation(request_id)

    download_image(request_id)

    print("TEST COMPLETED SUCCESSFULLY")


if __name__ == "__main__":
    main()
