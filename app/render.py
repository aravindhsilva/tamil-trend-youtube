import subprocess, math, re
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

def run(cmd):
    subprocess.run(cmd, check=True)

def duration_of(audio):
    out = subprocess.check_output([
        "ffprobe", "-v", "error", "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1", str(audio)
    ], text=True).strip()
    return float(out)

def make_card(source, target, heading):
    im = Image.open(source).convert("RGB")
    w, h = 1280, 720
    ratio = max(w/im.width, h/im.height)
    im = im.resize((int(im.width*ratio), int(im.height*ratio)))
    x = (im.width-w)//2; y = (im.height-h)//2
    im = im.crop((x,y,x+w,y+h))
    overlay = Image.new("RGBA", (w,h), (0,0,0,0))
    d = ImageDraw.Draw(overlay)
    d.rectangle((0, 570, w, h), fill=(0,0,0,155))
    try:
        font = ImageFont.truetype("/usr/share/fonts/truetype/noto/NotoSansTamil-Regular.ttf", 42)
    except Exception:
        font = ImageFont.load_default()
    d.text((55, 615), heading[:60], font=font, fill=(255,255,255,255))
    im = Image.alpha_composite(im.convert("RGBA"), overlay).convert("RGB")
    im.save(target, quality=92)

def render_scene(image, audio, out, heading):
    dur = duration_of(audio)
    card = str(Path(out).with_suffix(".jpg"))
    make_card(image, card, heading)
    frames = max(1, int(dur*25))
    # Slow zoom-in on a still image; output length is driven by Tamil narration.
    run([
        "ffmpeg", "-y", "-loop", "1", "-i", card, "-i", str(audio),
        "-vf", f"zoompan=z='min(zoom+0.00035,1.08)':d={frames}:s=1280x720:fps=25,format=yuv420p",
        "-t", f"{dur:.3f}", "-r", "25", "-c:v", "libx264", "-preset", "veryfast",
        "-crf", "24", "-c:a", "aac", "-b:a", "128k", "-shortest", str(out)
    ])
    return dur

def join_scenes(scene_files, output):
    listing = Path("work/concat.txt")
    listing.write_text("".join(f"file '{Path(p).resolve()}'\n" for p in scene_files), encoding="utf-8")
    run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(listing),
         "-c", "copy", "-movflags", "+faststart", str(output)])

def render_episode(episode, voice_fn):
    Path("work").mkdir(exist_ok=True)
    Path("output").mkdir(exist_ok=True)
    scene_files = []
    total = 0
    for i, scene in enumerate(episode["scenes"], 1):
        img = f"work/image_{i:02}.jpg"
        audio = f"work/voice_{i:02}.mp3"
        clip = f"work/scene_{i:02}.mp4"
        voice_fn(scene["narration"], audio)
        # image path is populated by caller
        total += render_scene(scene["_image"], audio, clip, scene["heading"])
        scene_files.append(clip)
    if total < 300:
        raise RuntimeError(f"Narration is only {total/60:.1f} minutes; refusing upload (need at least 5 minutes).")
    if total > 660:
        raise RuntimeError(f"Narration is {total/60:.1f} minutes; trim to <=11 minutes.")
    final = "output/tamil_episode.mp4"
    join_scenes(scene_files, final)
    return final, total
