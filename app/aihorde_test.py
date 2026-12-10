
import os
import time
import requests
from pathlib import Path

API = "https://aihorde.net/api/v2"
API_KEY = os.environ.get("AI_HORDE_API_KEY")

if not API_KEY:
    raise RuntimeError("AI_HORDE_API_KEY secret is missing")

HEADERS = {
    "apikey": API_KEY,
    "Client-Agent": "TamilTrendYouTube:1.0:GitHub"
}

OUTPUT = Path("output/aihorde_test")
OUTPUT.mkdir(parents=True, exist_ok=True)

PROMPT = (
    "Photorealistic cinematic movie still, ancient South Indian stone temple "
    "in a misty mountain forest at sunrise, intricate Dravidian architecture, "
    "weathered stone carvings, atmospheric fog, warm golden volumetric light, "
    "realistic natural textures, professional cinematography, "
    "wide establishing shot, 35mm film, high dynamic range, extremely detailed"
)

def get_available_model():
    response = requests.get(
        f"{API}/status/models",
        params={"type": "image"},
        timeout=30
    )
    response.raise_for_status()

    models = response.json()

    active = [
        item for item in models
        if item.get("count", 0) > 0
    ]

    if not active:
        raise RuntimeError("No active image-generation workers found")

    # Prefer an XL model when one has active workers.
    xl_models = [
        item for item in active
        if "xl" in item.get("name", "").lower()
    ]

    selected = sorted(
        xl_models or active,
        key=lambda item: item.get("count", 0),
        reverse=True
    )[0]

    print("Selected model:", selected["name"])
    print("Available workers:", selected.get("count", 0))

    return selected["name"]


def main():
    model = get_available_model()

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
        "models": [model],
        "nsfw": False,
        "censor_nsfw": True,
        "r2": True,
        "shared": False
    }

    print("Submitting one image-generation request...")

    response = requests.post(
        f"{API}/generate/async",
        headers=HEADERS,
        json=payload,
        timeout=60
    )
    response.raise_for_status()

    request_id = response.json()["id"]
    print("Request ID:", request_id)

    deadline = time.time() + 480

    while time.time() < deadline:
        time.sleep(5)

        status_response = requests.get(
            f"{API}/generate/check/{request_id}",
            headers=HEADERS,
            timeout=30
        )
        status_response.raise_for_status()

        status = status_response.json()

        print(
            "Waiting:", status.get("wait_time", "?"),
            "| Queue:", status.get("queue_position", "?"),
            "| Finished:", status.get("finished", 0)
        )

        if status.get("faulted"):
            raise RuntimeError("AI Horde reported a generation failure")

        if status.get("done"):
            break
    else:
        raise TimeoutError(
            "Image generation did not finish within 8 minutes"
        )

    result_response = requests.get(
        f"{API}/generate/status/{request_id}",
        headers=HEADERS,
        timeout=60
    )
    result_response.raise_for_status()

    result = result_response.json()
    generations = result.get("generations", [])

    if not generations:
        raise RuntimeError("No generated image was returned")

    image_value = generations[0].get("img")

    if not image_value:
        raise RuntimeError("Generation response contains no image")

    image_path = OUTPUT / "cinematic_test.png"

    if image_value.startswith("http://") or image_value.startswith("https://"):
        image_response = requests.get(image_value, timeout=120)
        image_response.raise_for_status()
        image_path.write_bytes(image_response.content)
    else:
        import base64

        if "," in image_value and image_value.startswith("data:"):
            image_value = image_value.split(",", 1)[1]

        image_path.write_bytes(base64.b64decode(image_value))

    if image_path.stat().st_size < 10000:
        raise RuntimeError("Downloaded image is unexpectedly small")

    print("IMAGE GENERATION SUCCESS")
    print("Saved:", image_path)
    print("Size:", image_path.stat().st_size, "bytes")


if __name__ == "__main__":
    main()
