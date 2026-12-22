
import math
import random
import subprocess
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter


WIDTH = 1280
HEIGHT = 720
FPS = 12


def log(message):
    print(message, flush=True)


def create_atmosphere(
    output_path,
    duration,
    fps=FPS,
    width=WIDTH,
    height=HEIGHT,
    seed=42,
):
    """Generate transparent animated fog, particles and light effects."""

    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    frames = max(1, math.ceil(duration * fps))
    rng = random.Random(seed)

    particles = []

    for _ in range(42):
        particles.append({
            "x": rng.uniform(0, width),
            "y": rng.uniform(0, height),
            "speed": rng.uniform(5, 22),
            "size": rng.uniform(1.0, 3.0),
            "phase": rng.uniform(0, math.tau),
            "alpha": rng.randint(35, 105),
        })

    fog_bands = []

    for _ in range(5):
        fog_bands.append({
            "y": height * (0.48 + len(fog_bands) * 0.10),
            "phase": rng.uniform(0, math.tau),
            "speed": rng.uniform(7, 16),
            "alpha": rng.randint(9, 18),
        })

    frame_dir = output_path.parent / (
        output_path.stem + "_frames"
    )

    frame_dir.mkdir(parents=True, exist_ok=True)

    # Remove old frames from previous runs.
    for old_frame in frame_dir.glob("frame_*.png"):
        old_frame.unlink()

    for frame_no in range(frames):
        t = frame_no / fps

        canvas = Image.new(
            "RGBA",
            (width, height),
            (0, 0, 0, 0),
        )

        # 1. Drifting atmospheric fog.
        fog = Image.new(
            "RGBA",
            (width, height),
            (0, 0, 0, 0),
        )

        fog_draw = ImageDraw.Draw(fog)

        for band in fog_bands:
            drift = t * band["speed"]
            wave = math.sin(
                t * 0.25 + band["phase"]
            ) * 24

            y = band["y"] + wave
            x = (drift * 12) % (width + 500) - 250

            fog_draw.ellipse(
                (
                    x - 250,
                    y - 85,
                    x + width * 0.48,
                    y + 85,
                ),
                fill=(170, 195, 205, band["alpha"]),
            )

        fog = fog.filter(
            ImageFilter.GaussianBlur(48)
        )

        canvas.alpha_composite(fog)

        # 2. Floating glowing particles.
        particle_layer = Image.new(
            "RGBA",
            (width, height),
            (0, 0, 0, 0),
        )

        particle_draw = ImageDraw.Draw(particle_layer)

        for particle in particles:
            x = (
                particle["x"]
                + math.sin(
                    t * 0.35 + particle["phase"]
                ) * 18
            ) % width

            y = (
                particle["y"]
                - t * particle["speed"]
            ) % height

            pulse = (
                0.65
                + 0.35 * math.sin(
                    t * 1.8 + particle["phase"]
                )
            )

            alpha = int(
                particle["alpha"] * pulse
            )

            radius = particle["size"]

            particle_draw.ellipse(
                (
                    x - radius,
                    y - radius,
                    x + radius,
                    y + radius,
                ),
                fill=(255, 211, 142, alpha),
            )

        glow = particle_layer.filter(
            ImageFilter.GaussianBlur(5)
        )

        canvas.alpha_composite(glow)
        canvas.alpha_composite(particle_layer)

        # 3. Subtle cinematic light bloom.
        light = Image.new(
            "RGBA",
            (width, height),
            (0, 0, 0, 0),
        )

        light_draw = ImageDraw.Draw(light)

        center_x = width * (
            0.72 + 0.025 * math.sin(t * 0.3)
        )

        center_y = height * 0.18

        light_draw.ellipse(
            (
                center_x - 180,
                center_y - 100,
                center_x + 180,
                center_y + 100,
            ),
            fill=(255, 208, 145, 12),
        )

        light = light.filter(
            ImageFilter.GaussianBlur(75)
        )

        canvas.alpha_composite(light)

        frame_path = frame_dir / (
            f"frame_{frame_no:05d}.png"
        )

        canvas.save(
            frame_path,
            optimize=True,
        )

        if frame_no % (fps * 5) == 0:
            log(
                f"Atmosphere frames: "
                f"{frame_no + 1}/{frames}"
            )

    log(f"Atmosphere complete: {frame_dir}")

    return frame_dir


def compose_atmosphere(
    base_video,
    output_video,
    duration,
    fps=FPS,
    seed=42,
):
    """Overlay animated atmosphere and preserve original audio."""

    base_video = Path(base_video)
    output_video = Path(output_video)

    if not base_video.exists():
        raise FileNotFoundError(
            f"Base video not found: {base_video}"
        )

    output_video.parent.mkdir(
        parents=True,
        exist_ok=True,
    )

    frame_dir = create_atmosphere(
        output_video.parent / (
            output_video.stem + "_atmosphere"
        ),
        duration,
        fps=fps,
        seed=seed,
    )

    frame_pattern = str(
        frame_dir / "frame_%05d.png"
    )

    command = [
        "ffmpeg",
        "-y",

        "-i", str(base_video),

        "-framerate", str(fps),
        "-start_number", "0",
        "-i", frame_pattern,

        "-filter_complex",
        (
            "[0:v][1:v]"
            "overlay=shortest=1:format=auto,"
            "format=yuv420p[v]"
        ),

        "-map", "[v]",
        "-map", "0:a?",

        "-c:v", "libx264",
        "-preset", "ultrafast",
        "-crf", "20",

        "-c:a", "copy",

        "-shortest",
        "-movflags", "+faststart",

        str(output_video),
    ]

    log("Compositing cinematic atmosphere...")

    subprocess.run(
        command,
        check=True,
    )

    if (
        not output_video.exists()
        or output_video.stat().st_size < 10000
    ):
        raise RuntimeError(
            "Atmosphere composition failed."
        )

    log(f"Cinematic video created: {output_video}")

    return output_video
