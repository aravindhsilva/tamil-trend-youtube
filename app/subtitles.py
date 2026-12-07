
from pathlib import Path

SCRIPT = [
    (0, 4, "ஒரு பழமையான கிராமத்தில் மர்மமான கோவில் ஒன்று இருந்தது."),
    (4, 8, "ஒவ்வொரு இரவும் அந்தக் கோவிலிலிருந்து மணி ஒலி கேட்டது."),
    (8, 12, "அந்த மர்மத்தின் பின்னால் என்ன இருக்கிறது?"),
    (12, 16, "ஒரு இளைஞன் துணிச்சலுடன் கோவிலுக்குள் சென்றான்."),
]

def timestamp(seconds):
    hours = seconds // 3600
    minutes = (seconds % 3600) // 60
    secs = seconds % 60

    return f"{hours:02}:{minutes:02}:{secs:02},000"

def generate_srt():
    output = []

    for index, (start, end, text) in enumerate(SCRIPT, 1):
        output.extend([
            str(index),
            f"{timestamp(start)} --> {timestamp(end)}",
            text,
            ""
        ])

    Path("output").mkdir(exist_ok=True)

    Path("output/tamil_subtitles.srt").write_text(
        "\n".join(output),
        encoding="utf-8"
    )

    print("Tamil subtitle file generated")

if __name__ == "__main__":
    generate_srt()
