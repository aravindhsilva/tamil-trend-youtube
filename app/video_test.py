
import asyncio
import glob
import os
import subprocess

import edge_tts
from PIL import Image

WIDTH, HEIGHT = 1280, 720
FPS = 24
VOICE = "ta-IN-PallaviNeural"

SCENES = [
    "ஒரு காலத்தில், மலைகளுக்கு நடுவே அழகான ஒரு பழமையான கிராமம் இருந்தது.",
    "அந்தக் கிராமத்தின் அருகே யாரும் செல்லத் துணியாத ஒரு மர்மமான கோவில் இருந்தது.",
    "ஒவ்வொரு இரவும் அந்தக் கோவிலிலிருந்து விசித்திரமான ஒளி தோன்றியது.",
    "ஒரு நாள், அந்த ரகசியத்தை அறிய இளம் வீரன் ஒருவன் பயணத்தைத் தொடங்கினான்.",
    "அந்தக் கோவிலுக்குள் அவன் கண்டது, அவனுடைய வாழ்க்கையையே மாற்றியது."
]

def run(command):
    subprocess.run(command, check=True)

def audio_duration(path):
    result = subprocess.check_output([
        "ffprobe", "-v", "error",
        "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1",
        path
    ], text=True)
    return float(result.strip())

async def create_voice(text, path):
    communicate = edge_tts.Communicate(text, VOICE, rate="+0%")
    await communicate.save(path)

def make_frame(image, zoom, frame_number, scene_number):
    image = image.convert("RGB")
    scale = max(WIDTH / image.width, HEIGHT / image.height) * zoom
    resized = image.resize(
        (int(image.width * scale), int(image.height * scale)),
        Image.Resampling.LANCZOS
    )

    max_x = max(0, resized.width - WIDTH)
    max_y = max(0, resized.height - HEIGHT)

    # Gentle horizontal camera movement
    progress = (frame_number % 240) / 239
    left = int(max_x * progress)
    top = max_y // 2

    frame = resized.crop((left, top, left + WIDTH, top + HEIGHT))
    return frame

def main():
    os.makedirs("output", exist_ok=True)
    os.makedirs("output/frames", exist_ok=True)

    assets = sorted(glob.glob("output/assets/*.jpg"))
    if not assets:
        raise RuntimeError("No visual assets found. Run the visual test first.")

    # Use five backgrounds, repeating if fewer are available.
    selected_assets = [assets[i % len(assets)] for i in range(len(SCENES))]

    narration = " ".join(SCENES)
    audio_path = "output/tamil_narration.mp3"

    print("Generating Tamil narration...")
    asyncio.run(create_voice(narration, audio_path))

    total_duration = audio_duration(audio_path)
    weights = [len(scene) for scene in SCENES]
    total_weight = sum(weights)
    scene_durations = [
        total_duration * weight / total_weight for weight in weights
    ]

    print(f"Narration duration: {total_duration:.1f} seconds")

    # Create scene subtitles with approximate scene timing.
    subtitle_path = "output/tamil_subtitles.srt"
    elapsed = 0.0

    def timestamp(seconds):
        ms = int(round(seconds * 1000))
        hours, ms = divmod(ms, 3600000)
        minutes, ms = divmod(ms, 60000)
        seconds, ms = divmod(ms, 1000)
        return f"{hours:02}:{minutes:02}:{seconds:02},{ms:03}"

    with open(subtitle_path, "w", encoding="utf-8") as srt:
        for index, (scene, duration) in enumerate(zip(SCENES, scene_durations), 1):
            start = elapsed
            end = elapsed + duration
            srt.write(
                f"{index}\n{timestamp(start)} --> {timestamp(end)}\n"
                f"{scene}\n\n"
            )
            elapsed = end

    # Render a 24-fps image sequence with gentle zoom/pan.
    frame_number = 0

    for scene_index, (asset, duration) in enumerate(
        zip(selected_assets, scene_durations), 1
    ):
        image = Image.open(asset)
        scene_frames = max(1, round(duration * FPS))

        for local_frame in range(scene_frames):
            progress = local_frame / max(1, scene_frames - 1)
            zoom = 1.0 + 0.07 * progress
            frame = make_frame(image, zoom, local_frame, scene_index)

            frame.save(
                f"output/frames/frame_{frame_number:06d}.jpg",
                quality=88
            )
            frame_number += 1

        print(f"Rendered scene {scene_index}/{len(SCENES)}")

    print("Combining scenes and Tamil narration...")

    run([
        "ffmpeg", "-y",
        "-framerate", str(FPS),
        "-i", "output/frames/frame_%06d.jpg",
        "-i", audio_path,
        "-c:v", "libx264",
        "-preset", "ultrafast",
        "-crf", "23",
        "-pix_fmt", "yuv420p",
        "-c:a", "aac",
        "-b:a", "128k",
        "-shortest",
        "-movflags", "+faststart",
        "output/phase6_tamil_video.mp4"
    ])

    print("PHASE 6 VIDEO TEST COMPLETED")
    print("Video: output/phase6_tamil_video.mp4")
    print("Subtitles: output/tamil_subtitles.srt")

if __name__ == "__main__":
    main()
