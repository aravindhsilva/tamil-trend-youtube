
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

BASE_URL = (
    "https://generativelanguage.googleapis.com/v1beta/models"
)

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

        methods = model.get(
            "supportedGenerationMethods", []
        )

        name = model.get(
            "name", ""
        ).replace("models/", "")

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
# Generate original Tamil fantasy/mystery story
# --------------------------------------------------

def generate_story(model):

    prompt = """
You are a professional Tamil fantasy and mystery movie
scriptwriter and visual production planner.

Create a completely original Tamil fantasy/mystery story
for a YouTube movie of approximately 5 to 10 minutes.

STORY REQUIREMENTS:

1. Create exactly 20 scenes.
2. Write narration in natural spoken Tamil.
3. Each scene should contain approximately 50 to 60 Tamil words.
4. Target approximately 1000 to 1200 Tamil words overall.
5. Every scene must advance the story.
6. Include a beginning, mystery, suspense, climax and ending.
7. Maintain consistent character names and appearances.
8. Do not copy existing movies, stories or copyrighted characters.
9. Avoid unnecessary repetition and filler.

VISUAL PROMPT REQUIREMENTS:

10. Write visual_prompt_english in English.
11. Describe cinematic realistic 3D environments and characters.
12. Include camera angle, composition, lighting and atmosphere.
13. Maintain character appearance consistency.

IMPORTANT: IMAGE SEARCH KEYWORDS

14. Every scene MUST include an additional field named
    image_search_query.

15. This field is intended for searching real photographs
    on Wikimedia Commons.

16. It MUST contain only 2 to 4 concrete, searchable visual
    subjects.

17. Use simple English nouns and specific subject phrases.

18. Do NOT include:
    - Camera angles
    - Camera movements
    - Lighting descriptions
    - Emotions
    - Actions
    - Character names
    - Words such as cinematic, mysterious, magical,
      dramatic, beautiful or realistic.

19. Prefer real-world objects and locations.

20. Examples of GOOD image_search_query values:

    "Kolli Hills evergreen forest"
    "ancient stone temple"
    "carved wooden puzzle"
    "abandoned research laboratory"
    "amber gemstone"
    "traditional village houses"
    "terracotta roof tiles"
    "waterfall mountain landscape"
    "ancient stone doorway"
    "carved bronze statue"

21. Examples of BAD image_search_query values:

    "girl looking mysterious"
    "magical glowing object"
    "cinematic dramatic lighting"
    "character running through forest"
    "beautiful fantasy atmosphere"

22. Each scene must have a search query that matches
    its actual visual subject.

23. Do not reuse the same generic query for every scene.

SOUND DESIGN:

24. sound_design must describe suitable background music
    and sound effects in English.

RETURN VALID JSON ONLY.
Do not use Markdown code fences.

Use exactly this structure:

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
      "image_search_query": "ancient stone temple",
      "sound_design": "Background music and sound effects"
    }
  ]
}

Return exactly 20 scenes.
Make the story engaging, original and suitable for Tamil audiences.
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

            if response.status_code in (
                429, 500, 502, 503, 504
            ):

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
                    + json.dumps(
                        result,
                        ensure_ascii=False
                    )[:2000]
                )

            candidate = candidates[0]

            finish_reason = candidate.get(
                "finishReason", ""
            )

            if finish_reason == "MAX_TOKENS":

                raise RuntimeError(
                    "Gemini stopped because the output "
                    "token limit was reached."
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

    raise RuntimeError(
        "Story generation failed after retries."
    )


# --------------------------------------------------
# Validate story and image-search keywords
# --------------------------------------------------

def validate_story(story):

    if not isinstance(story, dict):
        raise RuntimeError(
            "Story response is not a JSON object."
        )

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
            "image_search_query",
            "sound_design"
        ]

        for field in required_scene_fields:

            if not scene.get(field):
                raise RuntimeError(
                    f"Scene {index} is missing field: {field}"
                )

        query = scene["image_search_query"]

        if not isinstance(query, str):
            raise RuntimeError(
                f"Scene {index}: image_search_query "
                "must be a string."
            )

        words = query.strip().split()

        if not 2 <= len(words) <= 4:
            raise RuntimeError(
                f"Scene {index}: image_search_query "
                f"must contain 2 to 4 words. Got: {query}"
            )

        if not re.fullmatch(
            r"[A-Za-z0-9\s-]+",
            query.strip()
        ):
            raise RuntimeError(
                f"Scene {index}: image_search_query "
                f"contains invalid characters: {query}"
            )

        print(
            f"Scene {index:02d} search subjects: {query}"
        )

    print(
        "Story validation successful: "
        "20 scenes and 20 image-search queries found."
    )


# --------------------------------------------------
# Save JSON and Tamil narration
# --------------------------------------------------

def save_story(story):

    json_path = OUTPUT_DIR / "story.json"
    tamil_path = OUTPUT_DIR / "story_tamil.txt"

    with open(
        json_path,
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
        tamil_path,
        "w",
        encoding="utf-8"
    ) as file:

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
        raise RuntimeError(
            "Output files were not created."
        )

    if json_path.stat().st_size == 0:
        raise RuntimeError("story.json is empty.")

    if tamil_path.stat().st_size == 0:
        raise RuntimeError("story_tamil.txt is empty.")

    print("Story files created successfully:")
    print(json_path)
    print(tamil_path)

    print(
        f"JSON size: {json_path.stat().st_size} bytes"
    )

    print(
        f"Tamil text size: {tamil_path.stat().st_size} bytes"
    )


# --------------------------------------------------
# Main execution
# --------------------------------------------------

def main():

    print("Starting Tamil story generation...")

    primary_model = discover_model()

    models_to_try = list(dict.fromkeys([
        primary_model,
        "gemini-3.5-flash-lite",
        "gemini-3.8-flash"
    ]))

    story = None

    for model in models_to_try:

        print(
            f"Trying story generation with: {model}"
        )

        try:

            story = generate_story(model)

            print(
                f"Story generated successfully using {model}"
            )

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

    print(
        "PHASE 8 COMPLETED SUCCESSFULLY."
    )


if __name__ == "__main__":
    main()
