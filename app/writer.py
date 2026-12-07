import json, os, re
from google import genai
from google.genai import types

def generate_episode(topic):
    client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])
    model = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")
    prompt = f'''
You are a Tamil documentary showrunner. Create an original, useful, engaging Tamil-language
video episode based on this trending topic. Do not copy articles or invent facts.
Topic: {topic["title"]}
Trend traffic: {topic.get("traffic")}
Trend page: {topic.get("trend_url")}
Available news links (treat as leads, not verified facts): {topic.get("news_urls", [])}

Return ONLY valid JSON with this exact structure:
{{
 "title": "Tamil title, max 85 characters",
 "description": "Tamil description, 2-4 paragraphs. Include source links and a disclosure line.",
 "tags": ["Tamil tags"],
 "source_urls": ["URLs used as factual sources"],
 "scenes": [
  {{
   "heading": "short Tamil scene heading",
   "narration": "Tamil spoken narration for this scene, 90-140 words",
   "image_query": "English Wikimedia Commons image search phrase"
  }}
 ]
}}
Requirements:
- 8 to 10 scenes, total narration about {os.getenv("TARGET_WORDS","850")} Tamil words,
  suitable for a 5-10 minute narrated video.
- Strong opening hook, clear progression, meaningful conclusion.
- Distinguish confirmed facts from uncertainty. Do not state rumors as facts.
- No fabricated quotes, statistics, names, dates, medical/legal/financial advice.
- No defamatory claims or graphic sensationalism.
- Do not imitate a living creator's style or reproduce copyrighted text.
- Each scene narration must be original and coherent when read aloud.
- For current events, avoid asserting details not supported by the supplied sources.
- Return Tamil script in Tamil script, not transliteration.
'''
    response = client.models.generate_content(
        model=model,
        contents=prompt,
        config=types.GenerateContentConfig(
            response_mime_type="application/json",
            temperature=0.7
        )
    )
    data = json.loads(response.text)
    scenes = data.get("scenes", [])
    if not (6 <= len(scenes) <= 12):
        raise ValueError(f"Expected 6-12 scenes; got {len(scenes)}")
    for scene in scenes:
        if not scene.get("narration") or not scene.get("image_query"):
            raise ValueError("A scene is missing narration or image_query")
    return data
