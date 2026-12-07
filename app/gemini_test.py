
import os
import sys
from google import genai

api_key = os.getenv("GEMINI_API_KEY")
model = os.getenv("GEMINI_MODEL", "gemini-3.8-flash")

if not api_key:
    raise RuntimeError("GEMINI_API_KEY is missing")

client = genai.Client(api_key=api_key)

prompt = """
நீங்கள் ஒரு திறமையான தமிழ் YouTube கதை எழுத்தாளர்.

தமிழில் ஒரு சுவாரஸ்யமான, முற்றிலும் புதிய கதை எழுதுங்கள்.

தலைப்பு: ஒரு மர்மமான பழமையான கோவில்

விதிமுறைகள்:
- இயல்பான பேச்சுத் தமிழ் பயன்படுத்தவும்.
- தொடக்கத்தில் பார்வையாளர்களை ஈர்க்கும் அறிமுகம் இருக்க வேண்டும்.
- கதைக்கு தெளிவான ஆரம்பம், நடுப்பகுதி, முடிவு இருக்க வேண்டும்.
- உண்மையான சம்பவம் என்று பொய்யாகக் கூறக்கூடாது.
- சுமார் 150 தமிழ் வார்த்தைகள் எழுதவும்.
- கதைக்கு பொருத்தமான தலைப்பும் கொடுக்கவும்.
"""

print("Connecting to Gemini...")
print("Selected model:", model)

response = client.models.generate_content(
    model=model,
    contents=prompt
)

output = response.text

if not output or not any("\u0B80" <= c <= "\u0BFF" for c in output):
    raise RuntimeError("Gemini did not return valid Tamil text")

print("\n========== GEMINI TAMIL SCRIPT ==========\n")
print(output)
print("\n========== TEST SUCCESSFUL ==========")
