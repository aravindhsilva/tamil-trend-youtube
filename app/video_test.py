
import asyncio
import os
import subprocess
from PIL import Image, ImageDraw, ImageFont
import edge_tts

OUTPUT_DIR = "output"
os.makedirs(OUTPUT_DIR, exist_ok=True)

VOICE = "ta-IN-PallaviNeural"

SCRIPT = """
ஒரு பழமையான கிராமத்தில் மர்மமான கோவில் ஒன்று இருந்தது.
ஒவ்வொரு இரவும் அந்தக் கோவிலிலிருந்து மணி ஒலி கேட்டது.
அந்த மர்மத்தின் பின்னால் என்ன இருக்கிறது என்பதை அறிய
ஒரு இளைஞன் துணிச்சலுடன் கோவிலுக்குள் சென்றான்.
அங்கே அவன் கண்ட காட்சி அவனுடைய வாழ்க்கையையே மாற்றியது.
"""

SCENES = [
    "THE MYSTERIOUS VILLAGE",
    "THE ANCIENT TEMPLE",
    "THE SECRET AT NIGHT",
    "A MYSTERY REVEALED"
]

def create_scene(index, title):
    width, height = 1280, 720
    image = Image.new("RGB", (width, height))
    pixels = image.load()

    # Cinematic dark blue gradient
    for y in range(height):
        for x in range(width):
            shade = int(12 + 28 * (1 - y / height))
            pixels[x, y] = (shade // 2, shade, shade + 25)

    draw = ImageDraw.Draw(image)

    # Atmospheric light and horizon
    draw.ellipse((750, 100, 1150, 500), fill=(35, 45, 68))
    draw.rectangle((0, 530, width, height), fill=(12, 16, 25))

    # Temple silhouette
    draw.rectangle((470, 360, 810, 540), fill=(8, 11, 18))
    draw.polygon(
        [(450, 360), (640, 170), (830, 360)],
        fill=(8, 11, 18)
    )

    for level in range(4):
        y = 335 - level * 38
        draw.rectangle(
            (540 + level * 18, y, 740 - level * 18, y + 24),
            fill=(8, 11, 18)
        )

    try:
        font = ImageFont.truetype(
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
            44
        )
    except OSError:
        font = ImageFont.load_default()

    draw.text(
        (80, 590),
        f"SCENE {index + 1}",
        fill=(220, 190, 130),
        font=font
    )
    draw.text(
        (80, 640),
        title,
        fill=(255, 255, 255),
        font=font
    )

    image.save(f"{OUTPUT_DIR}/scene_{index + 1}.jpg", quality=90)


async def create_voice():
    communicator = edge_tts.Communicate(
        SCRIPT,
        VOICE,
        rate="+0%",
        pitch="+0Hz"
    )
    await communicator.save(f"{OUTPUT_DIR}/narration.mp3")


def render_video():
    for index, title in enumerate(SCENES):
        create_scene(index, title)

    asyncio.run(create_voice())

    # Create slideshow sequence
    with open(f"{OUTPUT_DIR}/scenes.txt", "w") as file:
        for index in range(len(SCENES)):
            file.write(
                f"file 'scene_{index + 1}.jpg'\n"
                "duration 5\n"
            )
        file.write("file 'scene_4.jpg'\n")

    subprocess.run([
        "ffmpeg", "-y",
        "-f", "concat",
        "-safe", "0",
        "-i", f"{OUTPUT_DIR}/scenes.txt",
        "-i", f"{OUTPUT_DIR}/narration.mp3",
        "-vf", "scale=1280:720,format=yuv420p",
        "-c:v", "libx264",
        "-preset", "veryfast",
        "-crf", "24",
        "-c:a", "aac",
        "-b:a", "128k",
        "-shortest",
        f"{OUTPUT_DIR}/tamil_video_test.mp4"
    ], check=True)

    print("VIDEO RENDER SUCCESSFUL")
    print("File: output/tamil_video_test.mp4")


if __name__ == "__main__":
    render_video()
