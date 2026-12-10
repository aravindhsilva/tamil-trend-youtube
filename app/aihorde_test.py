
import os
import time
import base64
from pathlib import Path

import requests


# ==================================================
# CONFIGURATION
# ==================================================

API = "https://aihorde.net/api/v2"

API_KEY = os.environ.get("AI_HORDE_API_KEY")

if not API_KEY:
    raise RuntimeError(
        "AI_HORDE_API_KEY secret is missing from GitHub Actions"
    )

HEADERS = {
    "apikey": API_KEY,
    "Client-Agent": "TamilTrendYouTube:1.0:GitHub"
}

OUTPUT_DIR = Path("output/aihorde_test")
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

OUTPUT_IMAGE = OUTPUT_DIR / "cinematic_test.png"

TIMEOUT_SECONDS = 480
POLL_INTERVAL = 5


# ==================================================
# PHOTOREALISTIC IMAGE PROMPT
# ==================================================

PROMPT = (
    "Photorealistic cinematic movie still of an ancient South Indian "
    "Dravidian stone temple standing in a misty mountain forest at sunrise. "
    "Magnificent traditional temple architecture, intricate stone carvings, "
    "weathered granite pillars, ancient temple entrance, atmospheric fog, "
    "golden sunlight streaming through trees, realistic natural textures, "
    "dramatic cinematic lighting, volumetric light rays, detailed environment, "
    "professional film cinematography, realistic photography, "
    "wide establishing shot, 35mm lens, high dynamic range, "
    "ultra detailed, natural colors, masterpiece"
)


# ==================================================
# SELECT AVAILABLE IMAGE MODEL
# ==================================================

def get_available_model():

    print("Checking AI Horde image models...")

    response = requests.get(
        f"{API}/status/models",
        params={"type": "image"},
        timeout=30
    )

    response.raise_for_status()

    models = response.json()

    active_models = [
        model for model in models
        if model.get("count", 0) > 0
    ]

    if not active_models:
        raise RuntimeError(
            "No active AI Horde image-generation workers available"
        )

    # Prefer XL models when active workers are available.
    xl_models = [
        model for model in active_models
        if "xl" in model.get("name", "").lower()
    ]

    candidates = xl_models if xl_models else active_models

    selected = max(
        candidates,
        key=lambda model: model.get("count", 0)
    )

    print("Selected model:", selected["name"])
    print("Available workers:", selected.get("count", 0))

    return selected["name"]


# ==================================================
# SUBMIT IMAGE GENERATION
# ==================================================

def submit_generation(model_name):

    payload = {
        "prompt": PROMPT,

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

        # Keep NSFW generation disabled.
        "nsfw": False,

        # Do not request a censorship placeholder.
        "censor_nsfw": False,

        "r2": True,
        "shared": False
    }

    print("Submitting image-generation request...")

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

    print("Generation request ID:", request_id)

    return request_id


# ==================================================
# WAIT FOR IMAGE GENERATION
# ==================================================

def wait_for_generation(request_id):

    print("Waiting for image generation...")

    deadline = time.time() + TIMEOUT_SECONDS

    while time.time() < deadline:

        time.sleep(POLL_INTERVAL)

        response = requests.get(
            f"{API}/generate/check/{request_id}",
            headers=HEADERS,
            timeout=30
        )

        response.raise_for_status()

        status = response.json()

        print(
            "Queue position:",
            status.get("queue_position", "?"),
            "| Wait time:",
            status.get("wait_time", "?"),
            "| Finished:",
            status.get("finished", 0)
        )

        if status.get("faulted"):
            raise RuntimeError(
                "AI Horde reported a generation failure"
            )

        if status.get("done"):
            print("Image generation completed.")
            return

    raise TimeoutError(
        "Image generation exceeded the 8-minute waiting limit"
    )


# ==================================================
# DOWNLOAD GENERATED IMAGE
# ==================================================

def download_image(request_id):

    print("Retrieving generated image...")

    response = requests.get(
        f"{API}/generate/status/{request_id}",
        headers=HEADERS,
        timeout=60
    )

    response.raise_for_status()

    result = response.json()

    generations = result.get("generations", [])

    if not generations:
        raise RuntimeError(
            "AI Horde returned no generated images"
        )

    image_value = generations[0].get("img")

    if not image_value:
        raise RuntimeError(
            "Generated image data is missing"
        )

    # Handle URL-based image responses.
    if image_value.startswith(("http://", "https://")):

        image_response = requests.get(
            image_value,
            timeout=120
        )

        image_response.raise_for_status()

        image_bytes = image_response.content

    else:

        # Handle Base64 image responses.
        if image_value.startswith("data:"):

            image_value = image_value.split(",", 1)[1]

        image_bytes = base64.b64decode(image_value)

    if not image_bytes.startswith(b"\x89PNG\r\n\x1a\n"):
        raise RuntimeError(
            "Returned file is not a valid PNG image. "
            "The worker may have returned a censorship placeholder "
            "or an unexpected response."
        )

    if len(image_bytes) < 10000:
        raise RuntimeError(
            "Generated image is unexpectedly small"
        )

    OUTPUT_IMAGE.write_bytes(image_bytes)

    print("Image downloaded successfully.")
    print("Image path:", OUTPUT_IMAGE)
    print("Image size:", len(image_bytes), "bytes")


# ==================================================
# MAIN
# ==================================================

def main():

    print("=" * 55)
    print("TAMIL YOUTUBE - AI HORDE IMAGE TEST")
    print("=" * 55)

    model_name = get_available_model()

    request_id = submit_generation(model_name)

    wait_for_generation(request_id)

    download_image(request_id)

    print("=" * 55)
    print("IMAGE GENERATION SUCCESS")
    print("=" * 55)


if __name__ == "__main__":
    main()
