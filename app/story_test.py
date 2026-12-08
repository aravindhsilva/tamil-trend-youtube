
import json
import os
import re
import time
from pathlib import Path

import requests

API_KEY = os.environ.get("GEMINI_API_KEY")
OUTPUT_DIR = Path("output/story")
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

if not API_KEY:
    raise RuntimeError("GEMINI_API_KEY GitHub secret is missing.")

HEADERS = {
    "x-goog-api-key": API_KEY,
    "Content-Type": "application/json",
}

def discover_model():
    url = "https://generativelanguage.googleapis.com/v1beta/models"
    response = requests.get(url, headers=HEADERS, timeout=30)
    response.raise_for_status()

    models = response.json().get("models", [])
    available = []

    for model in models:
        methods = model.get("supportedGenerationMethods", [])
        name = model.get("name", "")
        if "generateContent" in methods and "flash" in name.lower():
            available.append(name.replace("models/", ""))

    if not available:
        raise RuntimeError(
            "No accessible Flash model supports generateContent. "
            "Check your Gemini API key and model access."
        )

    # Prefer these if the API key currently has access.
    preferences = [
        "gemini-2.5-flash",
        "gemini-2.0-flash",
    ]

    for preferred in preferences:
        if preferred in available:
            print(f"Selected Gemini model: {preferred}")
            return preferred

    selected = sorted(available)[-1]
    print(f"Selected available Flash model: {selected}")
    return selected


def generate_story(model):
    prompt = """
நீங்கள் ஒரு அனுபவமிக்க தமிழ் Fantasy மற்றும் Mystery திரைப்படக் கதை எழுத்தாளர்.

ஒரு முற்றிலும் புதிய, அசல் தமிழ் மர்ம-கற்பனை கதையை உருவாக்கவும்.

கதையின் தேவைகள்:
- 5 முதல் 10 நிமிட வீடியோவிற்கு ஏற்ற கதை.
- சுமார் 700 முதல் 950 தமிழ் சொற்கள்.
- 20 தனித்தனி காட்சிகள்.
- ஒவ்வொரு காட்சியிலும் சுமார் 30 முதல் 50 தமிழ் சொற்கள்.
- வலுவான தொடக்கம், மர்மம், பதற்றம், எதிர்பாராத திருப்பம்,
  உச்சக்கட்டம் மற்றும் நிறைவான முடிவு.
- கதாபாத்திரங்களின் பெயர்கள் மற்றும் தோற்ற விவரங்கள்
  எல்லா காட்சிகளிலும் ஒரே மாதிரியாக இருக்க வேண்டும்.
- ஒவ்வொரு காட்சிக்கும் தனித்துவமான visual_description வேண்டும்.
- visual_description ஆங்கிலத்தில் இருக்க வேண்டும்.
- narration முழுவதும் இயல்பான பேச்சுத் தமிழில் இருக்க வேண்டும்.
- ஏற்கனவே உள்ள திரைப்படம், புத்தகம் அல்லது கதையை நகலெடுக்க வேண்டாம்.
- உண்மையான நபர்கள் அல்லது உண்மையான சம்பவங்கள் பற்றிய
  தவறான தகவல்களை உருவாக்க வேண்டாம்.

JSON வடிவில் மட்டும் பதிலளிக்கவும். Markdown வேண்டாம்.

இந்த வடிவத்தைப் பின்பற்றவும்:
{
  "title": "தமிழ் தலைப்பு",
  "genre": "Fantasy Mystery",
  "characters": [
    {
      "name": "பெயர்",
      "appearance": "English visual description"
    }
  ],
  "scenes": [
    {
      "scene_number": 1,
      "narration_tamil": "தமிழ் கதை உரை",
      "visual_description": "English visual description",
      "mood": "mysterious"
    }
  ]
}

சரியாக 20 காட்சிகள் உருவாக்கவும்.
ஒவ்வொரு காட்சியும் கதையை முன்னோக்கி நகர்த்த வேண்டும்.
"""

    url = (
        "https://generativelanguage.googleapis.com/v1beta/"
        f"models/{model}:generateContent"
    )

    payload = {
        "contents": [
            {
                "role": "user",
                "parts": [{"text": prompt}],
            }
        ],
        "generationConfig": {
            "temperature": 0.9,
            "maxOutputTokens": 8192,
            "responseMimeType": "application/json",
        },
    }

    for attempt in range(3):
        response = requests.post(
            url,
            headers=HEADERS,
            json=payload,
            timeout=180,
        )

        if response.status_code in (429, 500, 502, 503, 504):
            if attempt < 2:
                wait = 10 * (attempt + 1)
                print(f"Gemini temporarily unavailable. Retrying in {wait}s...")
                time.sleep(wait)
                continue

        response.raise_for_status()
        data = response.json()

        try:
            text = data["candidates"][0]["content"]["parts"][0]["text"]
        except (KeyError, IndexError, TypeError):
            raise RuntimeError(
                "Gemini returned no usable story text: "
                + json.dumps(data, ensure_ascii=False)[:2000]
            )

        text = text.strip()
        text = re.sub(r"^```(?:json)?\s*", "", text)
        text = re.sub(r"\s*```$", "", text)

        try:
            story = json.loads(text)
        except json.JSONDecodeError as error:
            raise RuntimeError(
                f"Gemini response was not valid JSON: {error}\n"
                f"Response start: {text[:1500]}"
            )

        return story

    raise RuntimeError("Gemini story generation failed after retries.")


def save_story(story):
    scenes = story.get("scenes", [])

    if len(scenes) != 20:
        raise RuntimeError(
            f"Expected 20 scenes, but Gemini returned {len(scenes)}."
        )

    for index, scene in enumerate(scenes, 1):
        if not scene.get("narration_tamil"):
            raise RuntimeError(f"Scene {index} has no Tamil narration.")
        if not scene.get("visual_description"):
            raise RuntimeError(f"Scene {index} has no visual description.")

    json_path = OUTPUT_DIR / "story.json"
    text_path = OUTPUT_DIR / "story_tamil.txt"

    json_path.write_text(
        json.dumps(story, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    full_text = "\n\n".join(
        scene["narration_tamil"] for scene in scenes
    )

    text_path.write_text(
        f"{story.get('title', 'Tamil Mystery Story')}\n\n{full_text}",
        encoding="utf-8",
    )

    print(f"Story title: {story.get('title', 'Untitled')}")
    print(f"Scenes generated: {len(scenes)}")
    print(f"Approximate Tamil word count: {len(full_text.split())}")
    print(f"JSON saved: {json_path}")
    print(f"Tamil script saved: {text_path}")


if __name__ == "__main__":
    model = discover_model()
    story = generate_story(model)
    save_story(story)
    print("PHASE 8 STORY TEST COMPLETED")
