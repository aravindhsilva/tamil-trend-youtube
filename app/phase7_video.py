
import asyncio
import glob
import os
import subprocess
from pathlib import Path

import edge_tts
from PIL import Image, ImageDraw, ImageFilter

WIDTH, HEIGHT = 1280, 720
FPS = 12
VOICE = "ta-IN-PallaviNeural"

OUTPUT = Path("output/phase7")
FRAMES = OUTPUT / "frames"
AUDIO = OUTPUT / "audio"

SCENES = [
    {
        "text": "மேற்கு தொடர்ச்சி மலைகளின் அடிவாரத்தில், அழகான ஒரு சிறிய கிராமம் இருந்தது. அந்தக் கிராமத்தில் மக்கள் அமைதியாக வாழ்ந்து வந்தார்கள்.",
        "kind": "village",
    },
    {
        "text": "ஆனால் அந்தக் கிராமத்தின் எல்லையில், நூற்றாண்டுகள் பழமையான ஒரு கோவில் இருந்தது. இரவு நேரத்தில் அந்தக் கோவிலுக்குள் மர்மமான ஒளி தோன்றியது.",
        "kind": "temple",
    },
    {
        "text": "ஒரு இரவு, அந்த ஒளியைக் கண்ட இளம் பயணி ஒருவன் அதன் ரகசியத்தை அறிய முடிவு செய்தான். பயத்தையும் மீறி கோவிலை நோக்கி நடந்தான்.",
        "kind": "traveler",
    },
    {
        "text": "கோவிலின் கதவைத் திறந்தவுடன், உள்ளே ஒரு நீல நிற ஒளி பரவியது. சுவர்களில் பழமையான எழுத்துகளும் வினோதமான சின்னங்களும் காணப்பட்டன.",
        "kind": "door",
    },
    {
        "text": "அந்த அறையின் நடுவில் ஒரு பழமையான பெட்டி இருந்தது. அதைத் திறக்க அவன் கையை நீட்டியபோது, பின்னால் ஒரு குரல் கேட்டது. அந்தக் குரல் யாருடையது?",
        "kind": "chamber",
    },
]


def run(command):
    subprocess.run(command, check=True)


def make_background(kind):
    palettes = {
        "village": ((12, 28, 48), (180, 105, 62)),
        "temple": ((5, 10, 30), (52, 42, 75)),
        "traveler": ((8, 20, 38), (90, 55, 55)),
        "door": ((4, 18, 48), (20, 95, 115)),
        "chamber": ((15, 10, 30), (100, 65, 40)),
    }

    top, bottom = palettes[kind]
    image = Image.new("RGB", (WIDTH, HEIGHT))
    pixels = image.load()

    for y in range(HEIGHT):
        t = y / HEIGHT
        color = tuple(
            int(top[i] * (1 - t) + bottom[i] * t)
            for i in range(3)
        )
        for x in range(WIDTH):
            pixels[x, y] = color

    glow = Image.new("RGBA", (WIDTH, HEIGHT), (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow)

    if kind == "village":
        gd.ellipse((850, 180, 1120, 450), fill=(255, 180, 90, 150))
    elif kind == "temple":
        gd.ellipse((500, 260, 780, 540), fill=(130, 90, 255, 100))
    elif kind == "traveler":
        gd.ellipse((760, 280, 1050, 570), fill=(255, 150, 75, 100))
    elif kind == "door":
        gd.rectangle((470, 180, 810, 670), fill=(40, 190, 255, 110))
    else:
        gd.ellipse((470, 350, 820, 700), fill=(255, 165, 65, 110))

    glow = glow.filter(ImageFilter.GaussianBlur(70))
    image = Image.alpha_composite(image.convert("RGBA"), glow)
    draw = ImageDraw.Draw(image, "RGBA")

    # Stars and distant lights
    import random
    random.seed(kind)
    for _ in range(90):
        x = random.randint(0, WIDTH - 1)
        y = random.randint(20, 450)
        r = random.choice([1, 2, 3])
        draw.ellipse((x-r, y-r, x+r, y+r), fill=(255, 240, 205, 170))

    # Distant mountain silhouettes
    draw.polygon(
        [(0, 500), (180, 340), (360, 510), (590, 330),
         (800, 510), (1040, 360), (1280, 500), (1280, 720), (0, 720)],
        fill=(13, 20, 34, 255)
    )

    if kind == "village":
        for x in [100, 330, 950, 1100]:
            draw.polygon(
                [(x, 540), (x+65, 470), (x+130, 540)],
                fill=(24, 22, 25, 255)
            )
            draw.rectangle((x+12, 540, x+118, 650),
                           fill=(20, 18, 23, 255))
            draw.rectangle((x+48, 575, x+78, 630),
                           fill=(255, 170, 75, 180))

    elif kind == "temple":
        cx = 640
        draw.rectangle((cx-180, 480, cx+180, 720),
                       fill=(9, 12, 23, 255))
        draw.polygon(
            [(cx-150, 490), (cx, 240), (cx+150, 490)],
            fill=(9, 12, 23, 255)
        )
        for level in range(5):
            y = 285 + level * 38
            w = 35 + level * 25
            draw.rectangle((cx-w, y, cx+w, y+13),
                           fill=(9, 12, 23, 255))

    elif kind == "traveler":
        # Small traveler silhouette on a path
        draw.polygon(
            [(0, 720), (430, 520), (850, 520), (1280, 720)],
            fill=(30, 25, 27, 255)
        )
        draw.ellipse((590, 435, 630, 475), fill=(5, 8, 15, 255))
        draw.polygon(
            [(590, 470), (630, 470), (650, 590),
             (570, 590)],
            fill=(5, 8, 15, 255)
        )
        draw.line((590, 500, 555, 565), fill=(5, 8, 15, 255), width=18)
        draw.line((630, 500, 665, 565), fill=(5, 8, 15, 255), width=18)

    elif kind == "door":
        draw.rectangle((470, 180, 810, 720),
                       fill=(8, 15, 28, 255), outline=(80, 160, 190, 255), width=12)
        draw.rectangle((515, 230, 765, 720),
                       fill=(20, 65, 90, 255), outline=(100, 200, 230, 255), width=5)
        draw.ellipse((710, 460, 735, 485), fill=(255, 210, 100, 255))

    elif kind == "chamber":
        draw.polygon(
            [(250, 720), (450, 330), (830, 330), (1030, 720)],
            fill=(23, 18, 28, 255)
        )
        draw.rectangle((540, 510, 740, 620),
                       fill=(85, 48, 25, 255),
                       outline=(220, 165, 75, 255), width=8)
        draw.polygon(
            [(540, 510), (640, 440), (740, 510)],
            fill=(125, 75, 32, 255)
        )

    return image.convert("RGB")


def camera_frame(image, progress):
    scale = 1.0 + 0.08 * progress
    new_w = int(WIDTH * scale)
    new_h = int(HEIGHT * scale)
    resized = image.resize((new_w, new_h), Image.Resampling.LANCZOS)

    max_x = new_w - WIDTH
    max_y = new_h - HEIGHT
    left = int(max_x * progress)
    top = int(max_y * (1 - progress))

    return resized.crop((left, top, left + WIDTH, top + HEIGHT))


async def create_voice(text, path):
    speaker = edge_tts.Communicate(text, VOICE, rate="+0%")
    await speaker.save(str(path))


def get_duration(path):
    result = subprocess.check_output([
        "ffprobe", "-v", "error",
        "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1",
        str(path)
    ], text=True)
    return float(result.strip())


def srt_time(seconds):
    milliseconds = int(seconds * 1000)
    hours, milliseconds = divmod(milliseconds, 3600000)
    minutes, milliseconds = divmod(milliseconds, 60000)
    seconds, milliseconds = divmod(milliseconds, 1000)
    return (
        f"{hours:02}:{minutes:02}:"
        f"{seconds:02},{milliseconds:03}"
    )


def main():
    FRAMES.mkdir(parents=True, exist_ok=True)
    AUDIO.mkdir(parents=True, exist_ok=True)

    backgrounds = []
    audio_files = []
    durations = []

    print("Creating original scene illustrations...")
    for index, scene in enumerate(SCENES, 1):
        backgrounds.append(make_background(scene["kind"]))

        audio_path = AUDIO / f"scene_{index:02}.mp3"
        print(f"Generating Tamil voice for scene {index}...")
        asyncio.run(create_voice(scene["text"], audio_path))

        audio_files.append(audio_path)
        durations.append(get_duration(audio_path))

    # Create SRT using the measured narration duration of each scene.
    elapsed = 0.0
    with open(OUTPUT / "tamil_subtitles.srt", "w", encoding="utf-8") as srt:
        for index, (scene, duration) in enumerate(zip(SCENES, durations), 1):
            srt.write(
                f"{index}\n"
                f"{srt_time(elapsed)} --> {srt_time(elapsed + duration)}\n"
                f"{scene['text']}\n\n"
            )
            elapsed += duration

    # Join the individual narration clips.
    audio_inputs = []
    for audio_file in audio_files:
        audio_inputs.extend(["-i", str(audio_file)])

    filter_parts = []
    for index in range(len(audio_files)):
        filter_parts.append(f"[{index}:a]")

    filter_complex = (
        "".join(filter_parts)
        + f"concat=n={len(audio_files)}:v=0:a=1[outa]"
    )

    run([
        "ffmpeg", "-y",
        *audio_inputs,
        "-filter_complex", filter_complex,
        "-map", "[outa]",
        "-c:a", "aac",
        "-b:a", "128k",
        str(OUTPUT / "tamil_narration.m4a")
    ])

    # Create moving frames, with a short visual crossfade between scenes.
    frame_number = 0
    fade_seconds = 0.5

    for scene_index, (image, duration) in enumerate(zip(backgrounds, durations)):
        frame_count = max(1, round(duration * FPS))
        next_image = backgrounds[(scene_index + 1) % len(backgrounds)]

        for frame_index in range(frame_count):
            progress = frame_index / max(1, frame_count - 1)
            frame = camera_frame(image, progress)

            remaining = (frame_count - frame_index) / FPS
            if scene_index < len(backgrounds) - 1 and remaining <= fade_seconds:
                next_progress = min(1.0, (fade_seconds - remaining) / fade_seconds)
                next_frame = camera_frame(next_image, next_progress)
                alpha = 1.0 - (remaining / fade_seconds)
                frame = Image.blend(frame, next_frame, alpha)

            frame.save(
                FRAMES / f"frame_{frame_number:06}.jpg",
                quality=88
            )
            frame_number += 1

        print(f"Scene {scene_index + 1} rendered.")

    print("Rendering final MP4...")
    run([
        "ffmpeg", "-y",
        "-framerate", str(FPS),
        "-i", str(FRAMES / "frame_%06d.jpg"),
        "-i", str(OUTPUT / "tamil_narration.m4a"),
        "-c:v", "libx264",
        "-preset", "ultrafast",
        "-crf", "25",
        "-pix_fmt", "yuv420p",
        "-c:a", "aac",
        "-b:a", "128k",
        "-shortest",
        "-movflags", "+faststart",
        str(OUTPUT / "phase7_cinematic_test.mp4")
    ])

    print("PHASE 7 COMPLETED")
    print(f"Video duration: {sum(durations):.1f} seconds")
    print("Video: output/phase7/phase7_cinematic_test.mp4")
    print("Subtitles: output/phase7/tamil_subtitles.srt")


if __name__ == "__main__":
    main()
