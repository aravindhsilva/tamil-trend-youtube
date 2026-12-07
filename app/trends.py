import os, re, requests, feedparser
from urllib.parse import quote_plus

def get_india_trends():
    region = os.getenv("TREND_REGION", "IN")
    url = f"https://trends.google.com/trending/rss?geo={region}"
    response = requests.get(url, timeout=30, headers={"User-Agent": "Mozilla/5.0"})
    response.raise_for_status()
    feed = feedparser.parse(response.content)
    topics = []
    for entry in feed.entries:
        title = re.sub(r"\s+", " ", entry.get("title", "")).strip()
        if not title:
            continue
        links = []
        for news in entry.get("news_item", [])[:3]:
            if news.get("url"):
                links.append(news["url"])
        topics.append({
            "title": title,
            "traffic": entry.get("ht_approx_traffic", "unknown"),
            "trend_url": entry.get("link", ""),
            "news_urls": links
        })
    return topics

def choose_topic(topics, used):
    for item in topics:
        key = item["title"].casefold()
        if key not in used:
            return item
    return None
