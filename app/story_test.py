
def discover_model():
    url = "https://generativelanguage.googleapis.com/v1beta/models"

    response = requests.get(
        url,
        headers=HEADERS,
        timeout=30
    )
    response.raise_for_status()

    models = response.json().get("models", [])

    available = []

    for model in models:
        methods = model.get("supportedGenerationMethods", [])
        name = model.get("name", "").replace("models/", "")

        if (
            "generateContent" in methods
            and name in [
                "gemini-3.8-flash",
                "gemini-3.5-flash-lite"
            ]
        ):
            available.append(name)

    # Prefer the main Flash model.
    preferences = [
        "gemini-3.8-flash",
        "gemini-3.5-flash-lite"
    ]

    for preferred in preferences:
        if preferred in available:
            print(f"Selected Gemini model: {preferred}")
            return preferred

    raise RuntimeError(
        "No supported current Gemini model found. "
        f"Available compatible models: {available}. "
        "Check your API key and Gemini model access."
    )
