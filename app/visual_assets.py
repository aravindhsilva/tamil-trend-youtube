
import os
import requests
from PIL import Image

OUTPUT = "output/assets"
os.makedirs(OUTPUT, exist_ok=True)

# Safe initial test assets from Wikimedia Commons.
# These are search pages, not direct media URLs.
SEARCHES = [
    "ancient Indian temple",
    "Indian village night",
    "ancient stone architecture"
]

API = "https://commons.wikimedia.org/w/api.php"

def search_images(query, count=3):
    params = {
        "action": "query",
        "generator": "search",
        "gsrsearch": f"filetype:bitmap {query}",
        "gsrnamespace": 6,
        "gsrlimit": count,
        "prop": "imageinfo",
        "iiprop": "url|extmetadata",
        "iiurlwidth": 1280,
        "format": "json"
    }

    response = requests.get(
        API,
        params=params,
        headers={"User-Agent": "TamilVideoAutomation/1.0"},
        timeout=30
    )
    response.raise_for_status()

    pages = response.json().get("query", {}).get("pages", {})
    return list(pages.values())


def download_assets():
    records = []

    for search in SEARCHES:
        print("Searching:", search)

        for page in search_images(search):
            info = page.get("imageinfo", [{}])[0]
            url = info.get("thumburl") or info.get("url")

            if not url:
                continue

            name = f"asset_{len(records)+1}.jpg"
            path = os.path.join(OUTPUT, name)

            try:
                result = requests.get(url, timeout=30)
                result.raise_for_status()

                with open(path, "wb") as file:
                    file.write(result.content)

                image = Image.open(path)
                image.verify()

                metadata = info.get("extmetadata", {})

                records.append({
                    "file": path,
                    "title": page.get("title", ""),
                    "license": metadata.get("LicenseShortName", {}).get("value", "Unknown"),
                    "artist": metadata.get("Artist", {}).get("value", "Unknown"),
                    "source": info.get("descriptionurl", ""),
                })

            except Exception as error:
                print("Skipping asset:", error)

    with open(f"{OUTPUT}/attribution.txt", "w", encoding="utf-8") as file:
        for item in records:
            file.write(
                f"File: {item['file']}\n"
                f"Title: {item['title']}\n"
                f"License: {item['license']}\n"
                f"Artist: {item['artist']}\n"
                f"Source: {item['source']}\n\n"
            )

    print("Downloaded assets:", len(records))

    if len(records) < 3:
        raise RuntimeError("Not enough visual assets downloaded")

if __name__ == "__main__":
    download_assets()
