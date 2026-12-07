import os, requests, time
from pathlib import Path

API = "https://commons.wikimedia.org/w/api.php"

def find_commons_image(query, out_path):
    params = {
        "action": "query", "format": "json", "generator": "search",
        "gsrsearch": f"filetype:bitmap {query}", "gsrnamespace": 6,
        "gsrlimit": 8, "prop": "imageinfo", "iiprop": "url|extmetadata",
        "iiurlwidth": 1600
    }
    r = requests.get(API, params=params, timeout=30,
                     headers={"User-Agent": "TamilVideoAutomation/1.0 (personal project)"})
    r.raise_for_status()
    pages = r.json().get("query", {}).get("pages", {})
    for page in pages.values():
        info = (page.get("imageinfo") or [{}])[0]
        meta = info.get("extmetadata", {})
        license_name = meta.get("LicenseShortName", {}).get("value", "")
        license_url = meta.get("LicenseUrl", {}).get("value", "")
        artist = meta.get("Artist", {}).get("value", "Unknown author")
        if not info.get("thumburl") or not license_name:
            continue
        try:
            img = requests.get(info["thumburl"], timeout=45,
                               headers={"User-Agent": "TamilVideoAutomation/1.0"})
            img.raise_for_status()
            Path(out_path).write_bytes(img.content)
            return {
                "title": page.get("title", ""),
                "url": info.get("descriptionurl", ""),
                "author": artist,
                "license": license_name,
                "license_url": license_url
            }
        except Exception:
            continue
    raise RuntimeError(f"No image with license metadata found for: {query}")
