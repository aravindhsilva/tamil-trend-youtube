import asyncio, edge_tts
from pathlib import Path

async def _save(text, path):
    voices = ["ta-IN-PallaviNeural", "ta-IN-ValluvarNeural"]
    last = None
    for voice in voices:
        try:
            communicate = edge_tts.Communicate(text, voice, rate="+0%", volume="+0%")
            await communicate.save(str(path))
            if Path(path).exists() and Path(path).stat().st_size > 1000:
                return voice
        except Exception as exc:
            last = exc
    raise RuntimeError(f"Tamil TTS failed: {last}")

def make_voice(text, path):
    return asyncio.run(_save(text, path))
