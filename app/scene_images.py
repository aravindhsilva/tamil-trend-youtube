
def search_commons(query):

    params = {
        "action": "query",
        "format": "json",
        "generator": "search",
        "gsrsearch": f"filetype:bitmap {query}",
        "gsrnamespace": 6,
        "gsrlimit": 50,
        "prop": "imageinfo",
        "iiprop": "url|size|mime|extmetadata",
        "iiurlwidth": 1920,
    }

    print("DEBUG search query:", query)

    response = SESSION.get(
        API_URL,
        params=params,
        timeout=45
    )

    response.raise_for_status()

    data = response.json()

    pages = data.get(
        "query", {}
    ).get(
        "pages", {}
    )

    print("DEBUG search results:", len(pages))

    for page in pages.values():
        info = page.get("imageinfo", [{}])[0]
        print(
            "FOUND:",
            page.get("title"),
            "| MIME:",
            info.get("mime")
        )

    return list(pages.values())
