
import asyncio
import os
import edge_tts

TEXT = """
வணக்கம் நண்பர்களே!

இன்று நாம் ஒரு சுவாரஸ்யமான மர்மக் கதையைப் பார்க்கப் போகிறோம்.

ஒரு சிறிய கிராமத்தின் நடுவில், நூற்றாண்டுகள் பழமையான ஒரு கோவில் இருந்தது.
அந்தக் கோவிலில் ஒவ்வொரு இரவும் ஒரு மர்மமான மணி ஒலி கேட்டுக்கொண்டே இருந்தது.

அந்த மர்மத்தின் பின்னால் என்ன இருக்கிறது?
வாருங்கள், இந்தக் கதையைத் தெரிந்துகொள்வோம்.
"""

VOICE = "ta-IN-PallaviNeural"
OUTPUT = "output/tamil_voice_test.mp3"

async def main():
    os.makedirs("output", exist_ok=True)

    communicate = edge_tts.Communicate(
        TEXT,
        VOICE,
        rate="+0%",
        pitch="+0Hz"
    )

    await communicate.save(OUTPUT)

    if not os.path.exists(OUTPUT) or os.path.getsize(OUTPUT) < 1000:
        raise RuntimeError("Voice generation failed")

    print("Tamil voice generated successfully")
    print("Voice:", VOICE)
    print("File:", OUTPUT)
    print("Size:", os.path.getsize(OUTPUT), "bytes")

asyncio.run(main())
