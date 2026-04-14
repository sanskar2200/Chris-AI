"""
scraper.py
Three source types — NO API keys required:
  1. web_pages         — BeautifulSoup scraper
  2. reddit_subreddits — Reddit public JSON API (no key needed)
  3. youtube_channel   — kept for future use (currently skipped due to rate limits)
"""

import time
import logging
import requests
from bs4 import BeautifulSoup
from config import PERSONAS

logger = logging.getLogger(__name__)

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/120.0.0.0 Safari/537.36"
}

REDDIT_HEADERS = {
    # Reddit requires a descriptive User-Agent for its JSON API
    "User-Agent": "persona-ai-bot/1.0 (educational project)"
}

UNWANTED_TAGS = ["script", "style", "nav", "header", "footer", "aside", "form", "noscript", "iframe"]


# ─── Web page scraper ─────────────────────────────────────────────────────────

def fetch_page_text(url):
    try:
        resp = requests.get(url, headers=HEADERS, timeout=15)
        resp.raise_for_status()
    except requests.RequestException as e:
        logger.error(f"Failed to fetch {url}: {e}")
        return None

    soup = BeautifulSoup(resp.text, "html.parser")
    for tag in soup(UNWANTED_TAGS):
        tag.decompose()

    content = (
        soup.find("article")
        or soup.find("main")
        or soup.find("div", class_=lambda c: c and "content" in c.lower())
        or soup.body
    )

    if not content:
        return None

    text = " ".join(content.get_text(separator=" ", strip=True).split())
    return text if len(text) > 200 else None


def scrape_web_pages(urls, persona_id):
    docs = []
    for url in urls:
        logger.info(f"Scraping web page: {url}")
        text = fetch_page_text(url)
        if text:
            docs.append({
                "text": text,
                "metadata": {
                    "source": url,
                    "source_type": "web_page",
                    "persona_id": persona_id,
                },
            })
            logger.info(f"  Got {len(text.split())} words from {url}")
        time.sleep(1)
    return docs


# ─── Reddit scraper (no API key needed) ───────────────────────────────────────

def fetch_reddit_posts(subreddit, search_query, max_posts=50):
    """
    Uses Reddit's free public JSON API.
    First searches for the query, then fetches top posts from the subreddit.
    No API key or account needed.
    """
    posts = []

    # 1. Search within the subreddit
    search_url = f"https://www.reddit.com/r/{subreddit}/search.json"
    params = {
        "q": search_query,
        "restrict_sr": "true",   # only search within this subreddit
        "sort": "relevance",
        "limit": min(max_posts, 25),
        "t": "all",
    }

    try:
        resp = requests.get(search_url, headers=REDDIT_HEADERS, params=params, timeout=15)
        resp.raise_for_status()
        data = resp.json()

        for post in data.get("data", {}).get("children", []):
            post_data = post.get("data", {})
            title = post_data.get("title", "")
            selftext = post_data.get("selftext", "")
            url = f"https://reddit.com{post_data.get('permalink', '')}"
            score = post_data.get("score", 0)

            # Skip deleted/removed posts and very low quality
            if selftext in ("[deleted]", "[removed]", "") or score < 5:
                continue

            combined = f"{title}\n\n{selftext}".strip()
            if len(combined.split()) > 20:
                posts.append({
                    "text": combined,
                    "url": url,
                    "score": score,
                })

        logger.info(f"  Found {len(posts)} posts from r/{subreddit} search")
        time.sleep(2)   # Reddit rate limit: be polite

    except Exception as e:
        logger.error(f"Reddit search failed for r/{subreddit}: {e}")

    # 2. Also fetch top posts of all time from the subreddit
    top_url = f"https://www.reddit.com/r/{subreddit}/top.json"
    try:
        resp = requests.get(
            top_url,
            headers=REDDIT_HEADERS,
            params={"limit": 25, "t": "all"},
            timeout=15,
        )
        resp.raise_for_status()
        data = resp.json()

        for post in data.get("data", {}).get("children", []):
            post_data = post.get("data", {})
            title = post_data.get("title", "")
            selftext = post_data.get("selftext", "")
            url = f"https://reddit.com{post_data.get('permalink', '')}"
            score = post_data.get("score", 0)

            if selftext in ("[deleted]", "[removed]", "") or score < 10:
                continue

            combined = f"{title}\n\n{selftext}".strip()
            if len(combined.split()) > 20:
                posts.append({
                    "text": combined,
                    "url": url,
                    "score": score,
                })

        logger.info(f"  Found {len(posts)} total posts from r/{subreddit}")
        time.sleep(2)

    except Exception as e:
        logger.error(f"Reddit top posts failed for r/{subreddit}: {e}")

    return posts


def scrape_reddit(subreddits, search_query, max_posts, persona_id):
    docs = []
    posts_per_sub = max(max_posts // len(subreddits), 10)

    for subreddit in subreddits:
        logger.info(f"Scraping r/{subreddit} for '{search_query}'...")
        posts = fetch_reddit_posts(subreddit, search_query, posts_per_sub)

        for post in posts:
            docs.append({
                "text": post["text"],
                "metadata": {
                    "source": post["url"],
                    "source_type": "reddit_post",
                    "persona_id": persona_id,
                    "subreddit": subreddit,
                    "score": post["score"],
                },
            })

    logger.info(f"Total Reddit docs for '{persona_id}': {len(docs)}")
    return docs


# ─── Main entry point ─────────────────────────────────────────────────────────

def scrape_persona(persona_id):
    """
    Scrape all configured sources for a persona.
    Returns list of document dicts ready for embedding.
    No API keys required.
    """
    persona = PERSONAS.get(persona_id)
    if not persona:
        raise ValueError(f"Unknown persona: {persona_id}")

    docs = []

    for source in persona["sources"]:

        if source["type"] == "web_pages":
            result = scrape_web_pages(source["urls"], persona_id)
            docs.extend(result)
            logger.info(f"Web pages done: {len(result)} docs")

        elif source["type"] == "reddit_subreddits":
            result = scrape_reddit(
                subreddits=source["subreddits"],
                search_query=source["search_query"],
                max_posts=source.get("max_posts", 50),
                persona_id=persona_id,
            )
            docs.extend(result)
            logger.info(f"Reddit done: {len(result)} docs")

        elif source["type"] == "youtube_channel":
            logger.warning("YouTube scraping skipped — rate limited. Use web/Reddit sources instead.")

    logger.info(f"Total scraped for '{persona_id}': {len(docs)} documents")
    return docs
