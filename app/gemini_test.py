
import os
import sys
import time
from google import genai
from google.genai import errors

api_key = os.getenv("GEMINI_API_KEY")

if not api_key:
    raise RuntimeError("GEMINI_API_KEY is missing")

client = genai.Client(api_key=api_key)

# Try the lower-cost model first, then use the other model as fallback.
models = [
    "gemini-3.5-flash-lite",
    "gemini-3.8-flash",
]

prompt = """
நீங்கள் ஒரு திறமையான தமிழ் YouTube கதை எழுத்தாளர்.

தமிழில் ஒரு சுவாரஸ்யமான, முற்றிலும் புதிய கதையை எழுதுங்கள்.

தலைப்பு: ஒரு மர்மமான பழமையான கோவில்

விதிமுறைகள்:
- இயல்பான பேச்சுத் தமிழ் பயன்படுத்தவும்.
- பார்வையாளர்களை ஈர்க்கும் அறிமுகம் வேண்டும்.
- தெளிவான ஆரம்பம், நடுப்பகுதி, முடிவு வேண்டும்.
- உண்மையான சம்பவம் என்று பொய்யாகக் கூறக்கூடாது.
- சுமார் 150 தமிழ் வார்த்தைகள் எழுதவும்.
- கதைக்கு பொருத்தமான தலைப்பும் கொடுக்கவும்.
"""

for model in models:
    print(f"\nTrying model: {model}")

    for attempt in range(1, 4):
        try:
            response = client.models.generate_content(
                model=model,
                contents=prompt
            )

            output = response.text or ""

            if not any("\u0B80" <= c <= "\u0BFF" for c in output):
                raise RuntimeError("No valid Tamil text returned")

            print("\n========== GENERATED TAMIL SCRIPT ==========\n")
            print(output)
            print("\n========== GEMINI TEST SUCCESSFUL ==========")
            sys.exit(0)

        except errors.APIError as exc:
            print(f"API error: HTTP {exc.code}")

            if exc.code not in (429, 500, 502, 503, 504):
                raise

            if attempt < 3:
                delay = 5 * (2 ** (attempt - 1))
                print(f"Retrying in {delay} seconds...")
                time.sleep(delay)

        except RuntimeError:
            raise

    print(f"Model {model} unavailable after retries.")

raise RuntimeError("All configured Gemini models failed.")
