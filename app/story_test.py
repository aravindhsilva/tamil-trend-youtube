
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
MAX_REPAIR_ATTEMPTS = 2
REQUEST_TIMEOUT = 180
MAX_MODELS_TO_TRY = 5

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

def discover_models():

    print("Discovering available Gemini models...")

    if not API_KEY:
        raise RuntimeError("GEMINI_API_KEY secret is missing.")

    response = requests.get(
        BASE_URL,
        headers={"x-goog-api-key": API_KEY},
        timeout=30
    )

    response.raise_for_status()

    models = response.json().get("models", [])

    available = []

    for model in models:

        methods = model.get("supportedGenerationMethods", [])
        name = model.get("name", "").replace("models/", "")

        if "generateContent" in methods:
            available.append(name)

    print("Available generation models:", len(available))

    flash_models = [
        model for model in available
        if "flash" in model.lower()
    ]

    ordered = []

    # Preferred models first, but only if actually available.
    for preferred in PREFERRED_MODELS:

        if preferred in flash_models and preferred not in ordered:
            ordered.append(preferred)

    # Add remaining available Flash models.
    for model in sorted(flash_models):

        if model not in ordered:
            ordered.append(model)

    if not ordered:
        raise RuntimeError(
            "No available Gemini Flash model supports generateContent."
        )

    selected = ordered[:MAX_MODELS_TO_TRY]

    print("Models selected for generation:")
    for model in selected:
        print(" -", model)

    return selected


# ============================================================
# STORY PROMPT
# ============================================================

def build_story_prompt():

    return """
You are a professional Tamil fantasy and mystery movie writer.

Create a completely original Tamil fantasy mystery movie.

STORY REQUIREMENTS:

1. Language: Tamil.
2. Genre: Fantasy Mystery.
3. Total scenes: EXACTLY 20.
4. Strong beginning, suspense, investigation, twists,
   climax and satisfying ending.
5. Use Indian locations, architecture, culture and atmosphere.
6. Create 2 to 4 original main characters.
7. Maintain consistent character appearances.
8. Do not copy existing movies, books or stories.
9. Keep all 20 scenes logically connected.

CHARACTER REQUIREMENTS:

For each character provide:
- name
- appearance

Write character appearance in English.
Include age, clothing, hairstyle and distinguishing features.

SCENE REQUIREMENTS:

Create EXACTLY 20 scenes.

Every scene MUST contain these six fields:

- scene_number
- scene_title
- narration_tamil
- visual_prompt_english
- image_search_query
- sound_design

Tamil narration:
- Natural spoken Tamil.
- Target 50 to 60 Tamil words per scene.
- Suitable for voice-over.
- Do not write English narration.
- NEVER omit narration_tamil.
- Every scene must have its own complete narration.

English visual prompt:
- Describe the actual scene visually.
- Include environment, lighting, camera angle and atmosphere.
- Use cinematic realistic photography language.
- Avoid existing movie characters.
- Maintain character visual consistency.

Image search query:
- MUST contain exactly 2 to 4 English words.
- Use concrete searchable objects, places or subjects.
- No camera directions, emotions or generic descriptions.
- Examples:
  "ancient stone temple"
  "brass astronomical instrument"
  "misty mountain forest"
  "ancient copper inscription"

Sound design:
- Describe suitable background ambience and sound effects.
- Write in English.
- Do not include copyrighted songs or movie music.

OUTPUT FORMAT:

Return ONLY valid JSON.
No Markdown.
No explanations.
No comments.
No trailing commas.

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

FINAL CHECK BEFORE RESPONDING:

- Exactly 20 scene objects.
- Scene numbers 1 through 20 in order.
- Every scene has all six required fields.
- narration_tamil must never be empty or missing.
- image_search_query must contain 2 to 4 English words.
- Valid JSON syntax.
- Keep the response compact enough for the output limit.
"""


# ============================================================
# JSON EXTRACTION
# ============================================================

def extract_json(text):

    if not text:
        raise ValueError("Gemini returned an empty response.")

    text = text.strip()

    text = re.sub(
        r"^```(?:json)?\s*",
        "",
        text,
        flags=re.IGNORECASE
    )

    text = re.sub(r"\s*```$", "", text).strip()

    try:
        return json.loads(text)

    except json.JSONDecodeError:
        pass

    start = text.find("{")
    end = text.rfind("}")

    if start == -1 or end == -1 or end <= start:
        raise ValueError("No complete JSON object found.")

    json_text = text[start:end + 1]

    json_text = re.sub(
        r",\s*([}\]])",
        r"\1",
        json_text
    )

    return json.loads(json_text)


# ============================================================
# GEMINI API REQUEST WITH RETRIES
# ============================================================

def call_gemini(model, prompt, max_tokens=16384, attempts=3):

    url = f"{BASE_URL}/{model}:generateContent"

    payload = {
        "contents": [
            {
                "parts": [
                    {"text": prompt}
                ]
            }
        ],
        "generationConfig": {
            "temperature": 0.7,
            "maxOutputTokens": max_tokens,
            "responseMimeType": "application/json"
        }
    }

    last_error = None

    for attempt in range(1, attempts + 1):

        print(
            f"Gemini request using {model}: "
            f"attempt {attempt}/{attempts}"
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

            if response.status_code in (429, 500, 502, 503, 504):

                print(
                    f"Temporary Gemini API error: "
                    f"{response.status_code}"
                )

                print(response.text[:800])

                raise requests.exceptions.HTTPError(
                    f"Temporary API error: {response.status_code}"
                )

            response.raise_for_status()

            result = response.json()

            candidates = result.get("candidates", [])

            if not candidates:
                raise ValueError("Gemini returned no candidates.")

            candidate = candidates[0]

            finish_reason = candidate.get(
                "finishReason",
                "UNKNOWN"
            )

            print("Gemini finish reason:", finish_reason)

            if finish_reason == "MAX_TOKENS":
                raise ValueError(
                    "Gemini response reached the output-token limit."
                )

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
                raise ValueError("Gemini returned empty text.")

            return generated_text

        except Exception as error:

            last_error = error

            print("Gemini request failed:", str(error))

            if attempt < attempts:

                wait_time = 15 * attempt

                print(
                    f"Waiting {wait_time} seconds before retry..."
                )

                time.sleep(wait_time)

    raise RuntimeError(
        f"Gemini request failed after {attempts} attempts: "
        f"{last_error}"
    )


# ============================================================
# IMAGE QUERY NORMALIZATION
# ============================================================

def normalize_image_query(scene, index):

    query = scene.get("image_search_query", "")

    if not isinstance(query, str):
        query = ""

    # Keep only simple English search words.
    words = re.findall(r"[A-Za-z0-9]+", query.lower())

    if len(words) < 2:

        visual = scene.get("visual_prompt_english", "")

        visual_words = re.findall(
            r"[A-Za-z0-9]+",
            str(visual).lower()
        )

        stop_words = {
            "the", "and", "with", "from", "into",
            "this", "that", "scene", "cinematic",
            "camera", "lighting", "beautiful",
            "dark", "bright", "mysterious",
            "ancient", "wide", "close", "shot"
        }

        useful = [
            word for word in visual_words
            if word not in stop_words and len(word) > 2
        ]

        words = useful[:4]

    if len(words) < 2:
        words = ["ancient", "mystery"]

    # Always enforce 2 to 4 words.
    words = words[:4]

    normalized = " ".join(words)

    if normalized != query.strip():

        print(
            f"Scene {index}: normalized image query "
            f"'{query}' -> '{normalized}'"
        )

    scene["image_search_query"] = normalized


# ============================================================
# REPAIR MISSING TAMIL NARRATION
# ============================================================

def repair_missing_narration(story, model):

    missing_scenes = []

    for index, scene in enumerate(story["scenes"], start=1):

        narration = scene.get("narration_tamil", "")

        if not isinstance(narration, str) or not narration.strip():
            missing_scenes.append((index, scene))

    if not missing_scenes:
        return

    print(
        f"Missing Tamil narration in {len(missing_scenes)} scene(s)."
    )

    for index, scene in missing_scenes:

        print(f"Repairing Tamil narration for scene {index}...")

        repair_prompt = f"""
You are a professional Tamil movie narrator.

Generate ONLY a valid JSON object with one field:

{{
  "narration_tamil": "Tamil narration"
}}

Write natural spoken Tamil narration for this scene.

Requirements:
- Target 50 to 60 Tamil words.
- Make it suitable for cinematic voice-over.
- Continue the story logically.
- Do not write English narration.
- Do not include scene headings or explanations.

Movie title: {story.get("title", "")}

Scene number: {index}

Scene title:
{scene.get("scene_title", "")}

Visual description:
{scene.get("visual_prompt_english", "")}

Sound design:
{scene.get("sound_design", "")}

Story description:
{story.get("description", "")}
"""

        repaired = False

        for attempt in range(1, MAX_REPAIR_ATTEMPTS + 1):

            try:

                response_text = call_gemini(
                    model,
                    repair_prompt,
                    max_tokens=2048,
                    attempts=1
                )

                repair_data = extract_json(response_text)

                narration = repair_data.get(
                    "narration_tamil",
                    ""
                )

                if isinstance(narration, str) and narration.strip():

                    scene["narration_tamil"] = narration.strip()

                    print(
                        f"Scene {index}: narration repaired successfully."
                    )

                    repaired = True
                    break

                raise ValueError(
                    "Gemini did not return valid Tamil narration."
                )

            except Exception as error:

                print(
                    f"Scene {index} repair attempt {attempt} failed:",
                    str(error)
                )

                if attempt < MAX_REPAIR_ATTEMPTS:
                    time.sleep(10)

        if not repaired:

            raise ValueError(
                f"Unable to repair Tamil narration for scene {index}."
            )


# ============================================================
# VALIDATE STORY
# ============================================================

def validate_story(story):

    if not isinstance(story, dict):
        raise ValueError("Story must be a JSON object.")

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

    if not isinstance(story["characters"], list):
        raise ValueError("Characters must be a JSON array.")

    if not isinstance(story["scenes"], list):
        raise ValueError("Scenes must be a JSON array.")

    if len(story["scenes"]) != TOTAL_SCENES:

        raise ValueError(
            f"Expected {TOTAL_SCENES} scenes, "
            f"received {len(story['scenes'])}."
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
            raise ValueError(f"Scene {index} is not a JSON object.")

        for field in required_scene_fields:

            if field not in scene:
                raise ValueError(
                    f"Scene {index} is missing field: {field}"
                )

            if field == "scene_number":
                continue

            if not isinstance(scene[field], str):
                raise ValueError(
                    f"Scene {index}: {field} must be text."
                )

            if not scene[field].strip():
                raise ValueError(
                    f"Scene {index}: {field} is empty."
                )

        if scene["scene_number"] != index:
            raise ValueError(
                f"Incorrect scene number at position {index}."
            )

        query_words = scene["image_search_query"].split()

        if not 2 <= len(query_words) <= 4:
            raise ValueError(
                f"Scene {index}: invalid image search query."
            )

    print("Story validation successful.")
    print("Total scenes:", len(story["scenes"]))
    print("Total characters:", len(story["characters"]))


# ============================================================
# GENERATE STORY
# ============================================================

def generate_story(model):

    print(f"\nGenerating Tamil story using {model}...")

    prompt = build_story_prompt()

    last_error = None

    for attempt in range(1, MAX_ATTEMPTS + 1):

        print(
            f"Story generation attempt {attempt}/{MAX_ATTEMPTS}"
        )

        try:

            generated_text = call_gemini(
                model,
                prompt,
                max_tokens=16384,
                attempts=1
            )

            story = extract_json(generated_text)

            if not isinstance(story, dict):
                raise ValueError("Gemini response is not a JSON object.")

            # Repair missing Tamil narration before final validation.
            repair_missing_narration(story, model)

            # Normalize search queries instead of rejecting the story.
            if isinstance(story.get("scenes"), list):

                for index, scene in enumerate(
                    story["scenes"],
                    start=1
                ):

                    if isinstance(scene, dict):
                        normalize_image_query(scene, index)

            validate_story(story)

            return story

        except Exception as error:

            last_error = error

            print("Generation attempt failed:", str(error))

            if attempt < MAX_ATTEMPTS:

                wait_time = 15 * attempt

                print(
                    f"Retrying story generation in {wait_time} seconds..."
                )

                time.sleep(wait_time)

    raise RuntimeError(
        f"Story generation failed with {model}: {last_error}"
    )


# ============================================================
# SAVE STORY
# ============================================================

def save_story(story):

    OUTPUT_DIR.mkdir(
        parents=True,
        exist_ok=True
    )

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

    with open(
        STORY_TEXT,
        "w",
        encoding="utf-8"
    ) as file:

        file.write(story["title"] + "\n\n")
        file.write(story["description"] + "\n\n")

        for scene in story["scenes"]:

            file.write(
                f"SCENE {scene['scene_number']}: "
                f"{scene['scene_title']}\n\n"
            )

            file.write(
                scene["narration_tamil"] + "\n\n"
            )

            file.write("-" * 60 + "\n\n")

    print("\nStory files saved successfully.")
    print("JSON:", STORY_JSON)
    print("Tamil narration:", STORY_TEXT)


# ============================================================
# DISPLAY SUMMARY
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

    models_to_try = discover_models()

    story = None
    errors = []

    for model in models_to_try:

        print(
            f"\n======================================\n"
            f"Trying Gemini model: {model}\n"
            f"======================================"
        )

        try:

            story = generate_story(model)
            break

        except Exception as error:

            message = str(error)

            errors.append(f"{model}: {message}")

            print(f"\nModel failed: {model}")
            print("Reason:", message)

            # Brief pause before switching models.
            time.sleep(5)

    if story is None:

        print("\nAll selected Gemini models failed.")

        for error in errors:
            print(error)

        raise RuntimeError(
            "All selected Gemini models failed. "
            "Review the errors above."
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
