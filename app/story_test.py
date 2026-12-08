
import os
import json
import time
import re
from pathlib import Path

import requests


# --------------------------------------------------
# Configuration
# --------------------------------------------------

API_KEY = os.getenv("GEMINI_API_KEY")

if not API_KEY:
    raise RuntimeError(
        "GEMINI_API_KEY is missing. "
        "Check GitHub Actions > Secrets and variables."
    )

HEADERS = {
    "Content-Type": "application/json",
    "x-goog-api-key": API_KEY
}

BASE_URL = "https://generativelanguage.googleapis.com/v1beta/models"

PROJECT_ROOT = Path(__file__).resolve().parents[1]
OUTPUT_DIR = PROJECT_ROOT / "output" / "story"

OUTPUT_DIR.mkdir(parents=True, exist_ok=True)


# --------------------------------------------------
# Discover an available Gemini model
# --------------------------------------------------

def discover_model():
    response = requests.get(
        BASE_URL,
        headers=HEADERS,
        timeout=30
    )
    response.raise_for_status()

    models = response.json().get("models", [])

    available = []

    preferences = [
        "gemini-3.8-flash",
        "gemini-3.5-flash-lite"
    ]

    for model in models:
        methods = model.get("supportedGenerationMethods", [])
        name = model.get("name", "").replace("models/", "")

        if (
            "generateContent" in methods
            and name in preferences
        ):
            available.append(name)

    for preferred in preferences:
        if preferred in available:
            print(f"Selected Gemini model: {preferred}")
            return preferred

    raise RuntimeError(
        "No supported Gemini model found. "
        f"Available compatible models: {available}"
    )


# --------------------------------------------------
# Generate an original Tamil fantasy/mystery story
# --------------------------------------------------

def generate_story(model):

    prompt = """
You are a professional Tamil fantasy and mystery movie scriptwriter.

Create a completely original Tamil fantasy/mystery story suitable
for a YouTube video of approximately 5 to 10 minutes.

Requirements:

1. Create exactly 20 scenes.
2. Write all narration in natural spoken Tamil.
3. Each scene should have approximately 50 to 60 Tamil words
   of narration.
4. The complete Tamil narration must contain approximately
   1000 to 1200 words.
5. Each scene must contain meaningful dialogue or narration.
   Avoid unnecessary repetition and filler.
6. The complete story must have a beginning, mystery,
   suspense, climax and satisfying ending.
7. Keep character names and appearances consistent.
8. Do not copy existing movies, stories or copyrighted characters.
9. Visual prompts must be in English.
10. Visual prompts should describe cinematic realistic 3D scenes,
   camera angle, lighting, environment and character appearance.
11. Sound design should describe suitable background sounds
   and music in English.
12. Return valid JSON only. Do not use Markdown fences.

Use exactly this JSON structure:

{
  "title": "Tamil story title",
  "genre": "Fantasy Mystery",
  "language": "Tamil",
  "description": "Short English story description",
  "characters": [
    {
      "name": "Character name",
      "appearance": "Detailed consistent appearance in English"
    }
  ],
  "scenes": [
    {
      "scene_number": 1,
      "scene_title": "Scene title",
      "narration_tamil": "Tamil narration",
      "visual_prompt_english": "Detailed cinematic visual prompt",
      "sound_design": "Background music and sound effects"
    }
  ]
}

Return exactly 20 scenes.
Make the story engaging and original.
"""

    url = f"{BASE_URL}/{model}:generateContent"

    payload = {
        "contents": [
            {
                "role": "user",
                "parts": [
                    {"text": prompt}
                ]
            }
        ],
        "generationConfig": {
            "temperature": 0.8,
            "maxOutputTokens": 8192
        }
    }

    for attempt in range(1, 4):
        try:
            print(
                f"Generating Tamil story using {model}. "
                f"Attempt {attempt}/3"
            )

            response = requests.post(
                url,
                headers=HEADERS,
                json=payload,
                timeout=240
            )

            if response.status_code in (429, 500, 502, 503, 504):
                print(
                    f"Temporary Gemini error: "
                    f"HTTP {response.status_code}"
                )

                if attempt < 3:
                    time.sleep(attempt * 15)
                    continue

            response.raise_for_status()

            result = response.json()

            candidates = result.get("candidates", [])

            if not candidates:
                raise RuntimeError(
                    "Gemini returned no candidates: "
                    + json.dumps(result, ensure_ascii=False)[:2000]
                )

            candidate = candidates[0]

            finish_reason = candidate.get("finishReason", "")

            if finish_reason == "MAX_TOKENS":
                raise RuntimeError(
                    "Gemini stopped because the output token limit "
                    "was reached. Reduce the narration length or "
                    "generate fewer scenes per request."
                )

            parts = (
                candidate.get("content", {})
                .get("parts", [])
            )

            story_text = "".join(
                part.get("text", "")
                for part in parts
                if part.get("text")
            ).strip()

            if not story_text:
                raise RuntimeError(
                    "Gemini returned an empty story."
                )

            # Remove optional Markdown JSON fences.
            story_text = re.sub(
                r"^```(?:json)?\s*|\s*```$",
                "",
                story_text,
                flags=re.IGNORECASE
            ).strip()

            try:
                story = json.loads(story_text)
            except json.JSONDecodeError as error:
                raise RuntimeError(
                    "Gemini response was not valid JSON. "
                    f"Parsing error: {error}. "
                    f"Response preview: {story_text[:1500]}"
                )

            validate_story(story)

            return story

        except requests.exceptions.RequestException as error:
            if attempt == 3:
                raise RuntimeError(
                    f"Gemini API request failed: {error}"
                ) from error

            print(f"Request error: {error}")
            time.sleep(attempt * 15)

    raise RuntimeError("Story generation failed after retries.")


# --------------------------------------------------
# Validate the generated story
# --------------------------------------------------

def validate_story(story):

    if not isinstance(story, dict):
        raise RuntimeError("Story response is not a JSON object.")

    required_fields = [
        "title",
        "characters",
        "scenes"
    ]

    for field in required_fields:
        if not story.get(field):
            raise RuntimeError(
                f"Generated story is missing: {field}"
            )

    scenes = story["scenes"]

    if not isinstance(scenes, list) or len(scenes) != 20:
        raise RuntimeError(
            f"Expected exactly 20 scenes; received "
            f"{len(scenes) if isinstance(scenes, list) else 'invalid data'}."
        )

    for index, scene in enumerate(scenes, start=1):

        required_scene_fields = [
            "scene_number",
            "scene_title",
            "narration_tamil",
            "visual_prompt_english",
            "sound_design"
        ]

        for field in required_scene_fields:
            if not scene.get(field):
                raise RuntimeError(
                    f"Scene {index} is missing field: {field}"
                )

    print("Story validation successful: 20 scenes found.")


# --------------------------------------------------
# Save JSON and Tamil narration files
# --------------------------------------------------

def save_story(story):

    json_path = OUTPUT_DIR / "story.json"
    tamil_path = OUTPUT_DIR / "story_tamil.txt"

    with open(json_path, "w", encoding="utf-8") as file:
        json.dump(
            story,
            file,
            ensure_ascii=False,
            indent=2
        )

    with open(tamil_path, "w", encoding="utf-8") as file:

        file.write(story["title"] + "\n\n")

        for scene in story["scenes"]:
            file.write(
                f"காட்சி {scene['scene_number']}: "
                f"{scene['scene_title']}\n"
            )

            file.write(
                scene["narration_tamil"] + "\n\n"
            )

    if not json_path.exists() or not tamil_path.exists():
        raise RuntimeError("Output files were not created.")

    if json_path.stat().st_size == 0:
        raise RuntimeError("story.json is empty.")

    if tamil_path.stat().st_size == 0:
        raise RuntimeError("story_tamil.txt is empty.")

    print("Story files created successfully:")
    print(json_path)
    print(tamil_path)

    print(f"JSON size: {json_path.stat().st_size} bytes")
    print(f"Tamil text size: {tamil_path.stat().st_size} bytes")


# --------------------------------------------------
# Main execution
# --------------------------------------------------


def main():

    print("Starting Tamil story generation...")

    primary_model = discover_model()

    # Try the preferred model first, then the fallback.
    models_to_try = list(dict.fromkeys([
        primary_model,
        "gemini-3.5-flash-lite",
        "gemini-3.8-flash"
    ]))

    story = None

    for model in models_to_try:

        print(f"Trying story generation with: {model}")

        try:
            story = generate_story(model)
            print(f"Story generated successfully using {model}")
            break

        except Exception as error:
            print(f"Model failed: {model}")
            print(f"Reason: {error}")

    if story is None:
        raise RuntimeError(
            "All Gemini models failed. "
            "Please retry the workflow later."
        )

    save_story(story)

    print("PHASE 8 COMPLETED SUCCESSFULLY.")


if __name__ == "__main__":
    main()

