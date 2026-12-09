
import os
import json
import time
import re
import sys
from pathlib import Path

import requests


# ============================================================
# CONFIGURATION
# ============================================================

API_KEY = os.getenv("GEMINI_API_KEY")

BASE_URL = "https://generativelanguage.googleapis.com/v1beta/models"

OUTPUT_DIR = Path("output/story")
STORY_JSON = OUTPUT_DIR / "story.json"
STORY_TEXT = OUTPUT_DIR / "story_tamil.txt"

TOTAL_SCENES = 20

MAX_ATTEMPTS = 3
REQUEST_TIMEOUT = 180

PREFERRED_MODELS = [
    "gemini-3.8-flash",
    "gemini-3.5-flash-lite",
]

HEADERS = {
    "Content-Type": "application/json"
}


# ============================================================
# MODEL DISCOVERY
# ============================================================

def discover_model():

    print("Discovering available Gemini models...")

    if not API_KEY:
        raise RuntimeError(
            "GEMINI_API_KEY secret is missing."
        )

    response = requests.get(
        BASE_URL,
        headers={
            "x-goog-api-key": API_KEY
        },
        timeout=30
    )

    response.raise_for_status()

    models = response.json().get("models", [])

    available = []

    for model in models:

        methods = model.get(
            "supportedGenerationMethods", []
        )

        name = model.get("name", "").replace(
            "models/", ""
        )

        if "generateContent" in methods:
            available.append(name)

    print("Available generation models:", len(available))

    # Try preferred models first.
    for preferred in PREFERRED_MODELS:

        if preferred in available:

            print("Selected Gemini model:", preferred)

            return preferred

    # Fall back to an available Flash model.
    for model in available:

        if "flash" in model.lower():

            print("Selected fallback model:", model)

            return model

    raise RuntimeError(
        "No available Gemini Flash model supports generateContent."
    )


# ============================================================
# STORY PROMPT
# ============================================================

def build_story_prompt():

    return """
You are a professional Tamil fantasy and mystery movie writer.

Create a completely original Tamil fantasy mystery movie.

The story must be suitable for a YouTube audience.

STORY REQUIREMENTS:

1. Language: Tamil.
2. Genre: Fantasy Mystery.
3. Total scenes: EXACTLY 20.
4. The story must have a strong beginning, suspense,
   investigation, twists, climax and satisfying ending.
5. Use Indian locations, architecture, culture and atmosphere.
6. Use original characters with consistent appearances.
7. Do not copy existing movies, books or stories.
8. Keep the story logically connected from scene 1 to scene 20.

CHARACTER REQUIREMENTS:

Create 2 to 4 main characters.

For each character provide:
- name
- appearance

Character appearance must be written in English.
Keep clothing, age, hairstyle and other visual details consistent.

SCENE REQUIREMENTS:

Create EXACTLY 20 scenes.

Each scene must contain:

- scene_number
- scene_title
- narration_tamil
- visual_prompt_english
- image_search_query
- sound_design

Tamil narration:
- Write natural spoken Tamil.
- Target 50 to 60 Tamil words per scene.
- Avoid unnecessary repetition.
- Make the narration suitable for voice-over.
- Do not write English narration.

English visual prompt:
- Describe the scene visually.
- Include environment, lighting, camera angle and atmosphere.
- Use cinematic realistic photography language.
- Avoid references to existing movie characters.
- Keep the main characters visually consistent.

Image search query:
- Use only 2 to 4 concrete searchable nouns.
- Use English words.
- Focus on actual objects, locations or subjects visible in the scene.
- Do not use camera directions, emotions or generic words.
- Examples:
  "ancient stone temple"
  "brass astronomical instrument"
  "misty mountain forest"
  "ancient copper inscription"

Sound design:
- Describe suitable background ambience and sound effects.
- Write in English.
- Do not include copyrighted songs or existing movie music.

OUTPUT FORMAT:

Return ONLY valid JSON.

Do not include Markdown.
Do not include explanations before or after JSON.
Do not use comments.
Do not add trailing commas.

Use this exact structure:

{
  "title": "Tamil movie title",
  "genre": "Fantasy Mystery",
  "language": "Tamil",
  "description": "Short English description",
  "characters": [
    {
      "name": "Character name",
      "appearance": "Detailed English appearance"
    }
  ],
  "scenes": [
    {
      "scene_number": 1,
      "scene_title": "Tamil scene title",
      "narration_tamil": "Tamil narration",
      "visual_prompt_english": "English visual prompt",
      "image_search_query": "ancient stone temple",
      "sound_design": "English sound description"
    }
  ]
}

IMPORTANT:
- Return exactly 20 scene objects.
- Scene numbers must run from 1 to 20.
- Every scene must have all five required fields.
- Keep JSON syntax valid.
- Make the response compact enough to fit within the output limit.
"""


# ============================================================
# JSON EXTRACTION
# ============================================================

def extract_json(text):

    if not text:
        raise ValueError("Gemini returned an empty response.")

    text = text.strip()

    # Remove Markdown code fences.
    text = re.sub(
        r"^```(?:json)?\s*",
        "",
        text,
        flags=re.IGNORECASE
    )

    text = re.sub(
        r"\s*```$",
        "",
        text
    )

    text = text.strip()

    # First attempt: parse complete response.
    try:
        return json.loads(text)

    except json.JSONDecodeError:
        pass

    # Find the JSON object in the response.
    start = text.find("{")
    end = text.rfind("}")

    if start == -1 or end == -1 or end <= start:
        raise ValueError(
            "No complete JSON object found in Gemini response."
        )

    json_text = text[start:end + 1]

    # Remove trailing commas before } or ].
    json_text = re.sub(
        r",\s*([}\]])",
        r"\1",
        json_text
    )

    return json.loads(json_text)


# ============================================================
# VALIDATE STORY
# ============================================================

def validate_story(story):

    required_top_fields = [
        "title",
        "genre",
        "language",
        "description",
        "characters",
        "scenes"
    ]

    for field in required_top_fields:

        if field not in story:
            raise ValueError(
                f"Missing top-level field: {field}"
            )

    if not isinstance(story["scenes"], list):

        raise ValueError(
            "Scenes must be a JSON array."
        )

    if len(story["scenes"]) != TOTAL_SCENES:

        raise ValueError(
            f"Expected {TOTAL_SCENES} scenes, "
            f"received {len(story['scenes'])}."
        )

    if not isinstance(story["characters"], list):

        raise ValueError(
            "Characters must be a JSON array."
        )

    required_scene_fields = [
        "scene_number",
        "scene_title",
        "narration_tamil",
        "visual_prompt_english",
        "image_search_query",
        "sound_design"
    ]

    for index, scene in enumerate(story["scenes"], start=1):

        if not isinstance(scene, dict):

            raise ValueError(
                f"Scene {index} is not a JSON object."
            )

        for field in required_scene_fields:

            if field not in scene:

                raise ValueError(
                    f"Scene {index} is missing field: {field}"
                )

            if not isinstance(scene[field], str) and field != "scene_number":

                raise ValueError(
                    f"Scene {index}: {field} must be text."
                )

            if field != "scene_number" and not str(scene[field]).strip():

                raise ValueError(
                    f"Scene {index}: {field} is empty."
                )

        if scene["scene_number"] != index:

            raise ValueError(
                f"Incorrect scene number at position {index}."
            )

        query = scene["image_search_query"].strip()

        query_words = query.split()

        if not 2 <= len(query_words) <= 4:

            raise ValueError(
                f"Scene {index}: image_search_query "
                "must contain 2 to 4 words."
            )

    print("Story validation successful.")
    print("Total scenes:", len(story["scenes"]))
    print("Total characters:", len(story["characters"]))


# ============================================================
# GENERATE STORY
# ============================================================

def generate_story(model):

    url = f"{BASE_URL}/{model}:generateContent"

    prompt = build_story_prompt()

    payload = {
        "contents": [
            {
                "parts": [
                    {
                        "text": prompt
                    }
                ]
            }
        ],
        "generationConfig": {
            "temperature": 0.7,
            "maxOutputTokens": 16384,
            "responseMimeType": "application/json"
        }
    }

    for attempt in range(1, MAX_ATTEMPTS + 1):

        print(
            f"Generating Tamil story using {model}. "
            f"Attempt {attempt}/{MAX_ATTEMPTS}"
        )

        try:

            response = requests.post(
                url,
                headers={
                    **HEADERS,
                    "x-goog-api-key": API_KEY
                },
                json=payload,
                timeout=REQUEST_TIMEOUT
            )

            if response.status_code != 200:

                print(
                    "Gemini API error:",
                    response.status_code,
                    response.text[:1500]
                )

                response.raise_for_status()

            result = response.json()

            candidates = result.get("candidates", [])

            if not candidates:

                raise ValueError(
                    "Gemini returned no candidates."
                )

            candidate = candidates[0]

            finish_reason = candidate.get(
                "finishReason",
                "UNKNOWN"
            )

            print("Gemini finish reason:", finish_reason)

            parts = (
                candidate.get("content", {})
                .get("parts", [])
            )

            generated_text = "".join(
                part.get("text", "")
                for part in parts
                if "text" in part
            )

            if not generated_text.strip():

                raise ValueError(
                    "Gemini returned no text."
                )

            # Do not accept a truncated response.
            if finish_reason == "MAX_TOKENS":

                raise ValueError(
                    "Gemini response reached the output-token limit. "
                    "The JSON response may be incomplete."
                )

            story = extract_json(generated_text)

            validate_story(story)

            return story

        except Exception as error:

            print("Generation attempt failed:", str(error))

            if attempt < MAX_ATTEMPTS:

                wait_time = attempt * 10

                print(
                    f"Retrying in {wait_time} seconds..."
                )

                time.sleep(wait_time)

            else:

                raise


# ============================================================
# SAVE STORY
# ============================================================

def save_story(story):

    OUTPUT_DIR.mkdir(
        parents=True,
        exist_ok=True
    )

    # Save structured JSON.
    with open(
        STORY_JSON,
        "w",
        encoding="utf-8"
    ) as file:

        json.dump(
            story,
            file,
            ensure_ascii=False,
            indent=2
        )

    # Save Tamil narration separately.
    with open(
        STORY_TEXT,
        "w",
        encoding="utf-8"
    ) as file:

        file.write(story["title"] + "\n\n")

        file.write(
            story["description"] + "\n\n"
        )

        for scene in story["scenes"]:

            file.write(
                f"SCENE {scene['scene_number']}: "
                f"{scene['scene_title']}\n\n"
            )

            file.write(
                scene["narration_tamil"] + "\n\n"
            )

            file.write(
                "-" * 60 + "\n\n"
            )

    print("\nStory files saved successfully.")

    print("JSON:", STORY_JSON)
    print("Tamil narration:", STORY_TEXT)


# ============================================================
# DISPLAY STORY SUMMARY
# ============================================================

def display_summary(story):

    print("\n======================================")
    print("TAMIL STORY GENERATION SUCCESSFUL")
    print("======================================")

    print("Title:", story["title"])
    print("Genre:", story["genre"])
    print("Language:", story["language"])

    print("Characters:", len(story["characters"]))
    print("Scenes:", len(story["scenes"]))

    print("\nIMAGE SEARCH QUERIES")

    for scene in story["scenes"]:

        print(
            f"Scene {scene['scene_number']}: "
            f"{scene['image_search_query']}"
        )

    print("\n======================================")


# ============================================================
# MAIN
# ============================================================

def main():

    print("Starting Tamil story generation...")

    if not API_KEY:

        raise RuntimeError(
            "GEMINI_API_KEY environment variable is missing. "
            "Check GitHub repository secrets."
        )

    # Discover available models.
    discovered_model = discover_model()

    models_to_try = [discovered_model]

    # Add preferred fallback models.
    for model in PREFERRED_MODELS:

        if model not in models_to_try:

            models_to_try.append(model)

    story = None

    errors = []

    for model in models_to_try:

        print(
            f"\nTrying story generation with: {model}"
        )

        try:

            story = generate_story(model)

            break

        except Exception as error:

            message = str(error)

            errors.append(
                f"{model}: {message}"
            )

            print(
                f"Model failed: {model}"
            )

            print(
                "Reason:", message
            )

    if story is None:

        print("\nAll Gemini models failed.")

        for error in errors:

            print(error)

        raise RuntimeError(
            "All Gemini models failed. "
            "Check the errors above."
        )

    save_story(story)

    display_summary(story)


# ============================================================
# ENTRY POINT
# ============================================================

if __name__ == "__main__":

    try:

        main()

    except Exception as error:

        print("\nFATAL ERROR:")
        print(str(error))

        sys.exit(1)
