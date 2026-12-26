
import os
import json
import time
import re
import sys
import shutil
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

# New short-episode format
TOTAL_SCENES = 12

# Target total narration: 240–336 Tamil words.
# Actual video duration must still be verified after rendering.
MIN_TOTAL_NARRATION_WORDS = 240
MAX_TOTAL_NARRATION_WORDS = 336

MIN_SCENE_NARRATION_WORDS = 18
MAX_SCENE_NARRATION_WORDS = 30

MAX_MODELS_TO_TRY = 5
MAX_GENERATION_ATTEMPTS = 2
MAX_REPAIR_ATTEMPTS = 2

REQUEST_TIMEOUT = 180

PREFERRED_MODELS = [
    "gemini-3.8-flash",
    "gemini-3.5-flash-lite",
]

EXCLUDED_MODEL_TERMS = [
    "image",
    "embedding",
    "embed",
    "audio",
    "tts",
    "veo",
    "imagen",
]

HEADERS = {
    "Content-Type": "application/json"
}


# ============================================================
# CUSTOM ERRORS
# ============================================================

class DailyQuotaError(Exception):
    pass


class ModelUnavailableError(Exception):
    pass


class TemporaryAPIError(Exception):
    pass


class GeminiAPIError(Exception):
    pass


# ============================================================
# ERROR CLASSIFICATION
# ============================================================

def is_daily_quota_error(status_code, error_text):

    text = error_text.lower()

    if status_code != 429:
        return False

    daily_indicators = [
        "perday",
        "per day",
        "per-day",
        "daily limit",
        "daily quota",
        "requests per day",
        "tokens per day",
        "limit: 0",
    ]

    if any(item in text for item in daily_indicators):
        return True

    match = re.search(
        r"retry in\s+(\d+)\s*(h|hr|hours)",
        text
    )

    if match:
        return True

    return False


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

    if not response.ok:
        raise RuntimeError(
            f"Gemini model discovery failed: "
            f"HTTP {response.status_code}: {response.text[:1000]}"
        )

    models = response.json().get("models", [])

    available = []

    for model in models:

        methods = model.get("supportedGenerationMethods", [])

        name = model.get("name", "").replace("models/", "")

        if not name:
            continue

        if "generateContent" not in methods:
            continue

        if "flash" not in name.lower():
            continue

        if any(
            term in name.lower()
            for term in EXCLUDED_MODEL_TERMS
        ):
            continue

        available.append(name)

    available = list(dict.fromkeys(available))

    print("Usable Flash models discovered:", len(available))

    ordered = []

    for preferred in PREFERRED_MODELS:

        if preferred in available and preferred not in ordered:
            ordered.append(preferred)

    for model in sorted(available):

        if model not in ordered:
            ordered.append(model)

    if not ordered:
        raise RuntimeError(
            "No suitable Gemini Flash text-generation models found."
        )

    selected = ordered[:MAX_MODELS_TO_TRY]

    print("\nModels selected:")

    for model in selected:
        print(" -", model)

    return selected


# ============================================================
# STORY PROMPT
# ============================================================

def build_story_prompt():

    return """
You are a professional Tamil fantasy and mystery movie writer.

Create a completely original Tamil fantasy mystery movie
designed for a short cinematic episode.

STORY REQUIREMENTS:

1. Language: Tamil.
2. Genre: Fantasy Mystery.
3. Total scenes: EXACTLY 12.
4. Complete story with a strong beginning, suspense,
   investigation, twist, climax and satisfying ending.
5. Use Indian locations, architecture, culture and atmosphere.
6. Create 2 to 4 original main characters.
7. Maintain consistent character appearances.
8. Do not copy existing movies, books or stories.
9. All 12 scenes must form one logically connected story.
10. Do not leave the story unfinished or end with an artificial cliffhanger.

CHARACTER REQUIREMENTS:

For each character provide:
- name
- appearance

Write character appearance in English.
Include age, clothing, hairstyle and distinguishing features.

SCENE REQUIREMENTS:

Create EXACTLY 12 scenes.

Every scene MUST contain these six fields:

- scene_number
- scene_title
- narration_tamil
- visual_prompt_english
- image_search_query
- sound_design

Tamil narration:
- Natural spoken Tamil.
- Target approximately 22 to 26 Tamil words per scene.
- Keep narration concise and engaging.
- Total narration target: approximately 260 to 320 Tamil words.
- Suitable for a short 2 to 3 minute cinematic episode.
- Do not write English narration.
- NEVER omit narration_tamil.
- Every scene must have its own complete narration.
- Avoid unnecessary repetition and lengthy descriptions.
- Move the story forward in every scene.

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

FINAL CHECK:

- Exactly 12 scene objects.
- Scene numbers 1 through 12 in order.
- Every scene has all six required fields.
- narration_tamil must never be empty or missing.
- Target 22 to 26 Tamil words per narration.
- Total narration target approximately 260 to 320 Tamil words.
- image_search_query must contain 2 to 4 English words.
- Valid JSON syntax.
- Keep the response compact enough for the output limit.
"""


# ============================================================
# JSON EXTRACTION
# ============================================================

def extract_json(response_text):

    if not response_text:
        raise ValueError("Gemini returned an empty response.")

    text = response_text.strip()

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
# GEMINI API REQUEST
# ============================================================

def call_gemini(model, prompt, max_tokens=16384):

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

    print(f"Sending request to Gemini model: {model}")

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

    except requests.exceptions.Timeout as error:

        raise TemporaryAPIError(
            f"Gemini request timed out: {error}"
        )

    except requests.exceptions.RequestException as error:

        raise TemporaryAPIError(
            f"Network error while contacting Gemini: {error}"
        )

    if response.status_code == 404:

        raise ModelUnavailableError(
            f"Model endpoint returned 404: {response.text[:1000]}"
        )

    if response.status_code == 429:

        error_text = response.text[:2000]

        print("Gemini returned HTTP 429.")
        print(error_text)

        if is_daily_quota_error(429, error_text):

            raise DailyQuotaError(
                "Gemini daily free-tier quota appears exhausted. "
                "Wait for the quota reset before running again."
            )

        raise TemporaryAPIError(
            "Gemini rate limit reached: " + error_text
        )

    if response.status_code in (500, 502, 503, 504):

        raise TemporaryAPIError(
            f"Gemini temporary server error "
            f"{response.status_code}: {response.text[:1000]}"
        )

    if not response.ok:

        raise GeminiAPIError(
            f"Gemini API error {response.status_code}: "
            f"{response.text[:1500]}"
        )

    result = response.json()

    candidates = result.get("candidates", [])

    if not candidates:

        feedback = result.get("promptFeedback", {})

        raise GeminiAPIError(
            "Gemini returned no candidates. "
            f"Prompt feedback: {feedback}"
        )

    candidate = candidates[0]

    finish_reason = candidate.get(
        "finishReason",
        "UNKNOWN"
    )

    print("Gemini finish reason:", finish_reason)

    if finish_reason == "MAX_TOKENS":

        raise GeminiAPIError(
            "Gemini response reached the output-token limit. "
            "The generated JSON may be incomplete."
        )

    if finish_reason not in ("STOP", "UNKNOWN"):

        raise GeminiAPIError(
            f"Gemini generation did not complete normally: "
            f"{finish_reason}"
        )

    parts = (
        candidate.get("content", {})
        .get("parts", [])
    )

    generated_text = "".join(
        part.get("text", "")
        for part in parts
        if isinstance(part, dict) and "text" in part
    )

    if not generated_text.strip():

        raise GeminiAPIError(
            "Gemini returned an empty text response."
        )

    return generated_text


# ============================================================
# GENERATION WITH LIMITED RETRIES
# ============================================================

def request_with_retries(model, prompt, max_tokens=16384):

    last_error = None

    for attempt in range(1, MAX_GENERATION_ATTEMPTS + 1):

        print(
            f"Generation attempt {attempt}/"
            f"{MAX_GENERATION_ATTEMPTS}"
        )

        try:

            return call_gemini(
                model,
                prompt,
                max_tokens=max_tokens
            )

        except DailyQuotaError:
            raise

        except ModelUnavailableError:
            raise

        except TemporaryAPIError as error:

            last_error = error

            print("Temporary error:", error)

            if attempt < MAX_GENERATION_ATTEMPTS:

                wait_time = 20 * attempt

                print(
                    f"Waiting {wait_time} seconds before retry..."
                )

                time.sleep(wait_time)

        except GeminiAPIError:
            raise

    raise TemporaryAPIError(
        f"Temporary Gemini errors persisted: {last_error}"
    )


# ============================================================
# IMAGE QUERY NORMALIZATION
# ============================================================

def normalize_image_query(scene, index):

    query = scene.get("image_search_query", "")

    if not isinstance(query, str):
        query = ""

    words = re.findall(
        r"[A-Za-z0-9]+",
        query.lower()
    )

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
            "ancient", "wide", "close", "shot",
            "a", "an", "of", "in", "on"
        }

        words = [
            word for word in visual_words
            if word not in stop_words and len(word) > 2
        ]

    if len(words) < 2:
        words = ["ancient", "mystery"]

    words = words[:4]

    normalized = " ".join(words)

    if normalized != query.strip():

        print(
            f"Scene {index}: normalized image query "
            f"'{query}' -> '{normalized}'"
        )

    scene["image_search_query"] = normalized


# ============================================================
# NARRATION WORD COUNT
# ============================================================

def count_narration_words(story):

    total_words = 0

    for scene in story["scenes"]:

        narration = scene.get("narration_tamil", "")

        if isinstance(narration, str):
            total_words += len(narration.split())

    return total_words


# ============================================================
# REPAIR MISSING TAMIL NARRATION
# ============================================================

def repair_missing_narration(story, model):

    for index, scene in enumerate(story["scenes"], start=1):

        narration = scene.get("narration_tamil", "")

        if isinstance(narration, str) and narration.strip():
            continue

        print(f"Repairing Tamil narration for scene {index}...")

        repair_prompt = f"""
You are a professional Tamil movie narrator.

Return ONLY valid JSON with this field:

{{
  "narration_tamil": "Tamil narration"
}}

Requirements:
- Write natural spoken Tamil.
- Target approximately 22 to 26 Tamil words.
- Keep the narration concise.
- Suitable for a short cinematic voice-over.
- Continue the story logically.
- Do not write English narration.
- Do not include headings or explanations.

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

                response_text = request_with_retries(
                    model,
                    repair_prompt,
                    max_tokens=2048
                )

                repair_data = extract_json(response_text)

                narration = repair_data.get(
                    "narration_tamil",
                    ""
                )

                if not isinstance(narration, str) or not narration.strip():

                    raise ValueError(
                        "Gemini did not return Tamil narration."
                    )

                scene["narration_tamil"] = narration.strip()

                print(
                    f"Scene {index}: narration repaired successfully."
                )

                repaired = True
                break

            except DailyQuotaError:
                raise

            except ModelUnavailableError:
                raise

            except TemporaryAPIError:
                raise

            except Exception as error:

                print(
                    f"Scene {index}, repair attempt {attempt} failed:",
                    str(error)
                )

                if attempt < MAX_REPAIR_ATTEMPTS:
                    time.sleep(10)

        if not repaired:

            raise ValueError(
                f"Unable to repair narration for scene {index}."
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

    for field in ("title", "genre", "language", "description"):

        if not isinstance(story[field], str) or not story[field].strip():
            raise ValueError(
                f"Top-level field '{field}' must contain text."
            )

    if not isinstance(story["characters"], list):
        raise ValueError("Characters must be a JSON array.")

    if not 2 <= len(story["characters"]) <= 4:
        raise ValueError("Expected between 2 and 4 characters.")

    for index, character in enumerate(story["characters"], start=1):

        if not isinstance(character, dict):
            raise ValueError(f"Character {index} is invalid.")

        for field in ("name", "appearance"):

            if not isinstance(character.get(field), str):
                raise ValueError(
                    f"Character {index} is missing valid {field}."
                )

            if not character[field].strip():
                raise ValueError(
                    f"Character {index}: {field} is empty."
                )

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

        if not all(
            re.fullmatch(r"[A-Za-z0-9]+", word)
            for word in query_words
        ):
            raise ValueError(
                f"Scene {index}: image query must use English words."
            )

        narration_words = len(
            scene["narration_tamil"].split()
        )

        if not (
            MIN_SCENE_NARRATION_WORDS
            <= narration_words
            <= MAX_SCENE_NARRATION_WORDS
        ):
            raise ValueError(
                f"Scene {index}: narration has {narration_words} "
                f"words. Expected "
                f"{MIN_SCENE_NARRATION_WORDS} to "
                f"{MAX_SCENE_NARRATION_WORDS}."
            )

    total_narration_words = count_narration_words(story)

    if not (
        MIN_TOTAL_NARRATION_WORDS
        <= total_narration_words
        <= MAX_TOTAL_NARRATION_WORDS
    ):
        raise ValueError(
            f"Total narration has {total_narration_words} words. "
            f"Expected {MIN_TOTAL_NARRATION_WORDS} to "
            f"{MAX_TOTAL_NARRATION_WORDS}."
        )

    print("\nStory validation successful.")
    print("Total scenes:", len(story["scenes"]))
    print("Total characters:", len(story["characters"]))
    print("Total narration words:", total_narration_words)


# ============================================================
# GENERATE STORY
# ============================================================

def generate_story(model):

    print(f"\nGenerating Tamil story using {model}...")

    prompt = build_story_prompt()

    last_error = None

    for attempt in range(1, MAX_GENERATION_ATTEMPTS + 1):

        print(
            f"\nStory generation attempt {attempt}/"
            f"{MAX_GENERATION_ATTEMPTS}"
        )

        try:

            generated_text = request_with_retries(
                model,
                prompt,
                max_tokens=16384
            )

            story = extract_json(generated_text)

            if not isinstance(story, dict):
                raise ValueError(
                    "Gemini response is not a JSON object."
                )

            if not isinstance(story.get("scenes"), list):
                raise ValueError(
                    "Gemini response does not contain a scenes array."
                )

            repair_missing_narration(story, model)

            for index, scene in enumerate(
                story["scenes"],
                start=1
            ):

                if isinstance(scene, dict):
                    normalize_image_query(scene, index)

            validate_story(story)

            return story

        except DailyQuotaError:
            raise

        except ModelUnavailableError:
            raise

        except TemporaryAPIError:
            raise

        except Exception as error:

            last_error = error

            print("Story validation/generation failed:", error)

            if attempt < MAX_GENERATION_ATTEMPTS:

                wait_time = 15 * attempt

                print(
                    f"Retrying story generation in {wait_time} seconds..."
                )

                time.sleep(wait_time)

    raise RuntimeError(
        f"Story generation failed with {model}: {last_error}"
    )


# ============================================================
# BACKUP EXISTING STORY FILES
# ============================================================

def backup_existing_story():

    existing_files = [
        STORY_JSON,
        STORY_TEXT,
    ]

    files_to_backup = [
        path for path in existing_files
        if path.exists()
    ]

    if not files_to_backup:
        print("\nNo existing story files found. Backup not required.")
        return None

    timestamp = time.strftime("%Y%m%d_%H%M%S")

    backup_dir = OUTPUT_DIR / "backups" / timestamp

    backup_dir.mkdir(
        parents=True,
        exist_ok=True
    )

    print("\nBacking up existing story files...")

    for source in files_to_backup:

        destination = backup_dir / source.name

        shutil.copy2(
            source,
            destination
        )

        print("Backup created:", destination)

    print("Existing story backup completed.")

    return backup_dir


# ============================================================
# SAVE STORY
# ============================================================

def save_story(story):

    OUTPUT_DIR.mkdir(
        parents=True,
        exist_ok=True
    )

    # Preserve the existing story before replacing either file.
    backup_dir = backup_existing_story()

    # Write to temporary files first so incomplete writes do not
    # directly overwrite the current story files.
    temporary_json = OUTPUT_DIR / "story.json.tmp"
    temporary_text = OUTPUT_DIR / "story_tamil.txt.tmp"

    try:

        with open(
            temporary_json,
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
            temporary_text,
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

        # Replace the existing files only after both temporary
        # files have been written successfully.
        os.replace(
            temporary_json,
            STORY_JSON
        )

        os.replace(
            temporary_text,
            STORY_TEXT
        )

    finally:

        # Remove any leftover temporary files after an error.
        for temporary_file in (
            temporary_json,
            temporary_text
        ):

            if temporary_file.exists():
                temporary_file.unlink()

    print("\nStory files saved successfully.")
    print("JSON:", STORY_JSON)
    print("Tamil narration:", STORY_TEXT)

    if backup_dir:
        print("Previous story backup:", backup_dir)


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
    print("Narration words:", count_narration_words(story))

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
    print("Target scene count:", TOTAL_SCENES)
    print(
        "Target narration words:",
        f"{MIN_TOTAL_NARRATION_WORDS}-"
        f"{MAX_TOTAL_NARRATION_WORDS}"
    )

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

        except DailyQuotaError as error:

            print("\nDAILY QUOTA EXHAUSTED.")
            print(error)
            print(
                "Stopping now. No more models will be called."
            )

            raise

        except ModelUnavailableError as error:

            message = str(error)

            errors.append(f"{model}: {message}")

            print("\nModel unavailable. Skipping it.")
            print(message)

        except TemporaryAPIError as error:

            message = str(error)

            errors.append(f"{model}: {message}")

            print("\nTemporary error. Moving to the next model.")
            print(message)

        except Exception as error:

            message = str(error)

            errors.append(f"{model}: {message}")

            print("\nModel failed.")
            print(message)

        if model != models_to_try[-1]:
            time.sleep(3)

    if story is None:

        print("\nAll selected models failed.")

        for error in errors:
            print("\n", error)

        raise RuntimeError(
            "No Gemini model successfully generated the story."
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
