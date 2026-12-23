#!/usr/bin/env python3
"""
Fill in blog posts that point at a LinkedIn post.

A post can be as small as:

    ---
    linkedin: https://lnkd.in/p/abc123
    ---

For every _posts/*.md with a `linkedin:` field, this script reads the post's
public embed page and adds whatever is missing:

  - linkedin         short lnkd.in links are replaced with the full post URL
  - title            from the post text (first sentence after any greeting)
  - date             when the post was published on LinkedIn
  - author, tags     pritam-das / lab news
  - photos           downloaded to images/ and listed
  - linkedin_height  estimated height of the embedded post
  - body             summary from the opening of the post text

Fields already in the file are never changed, so anything can be overridden
by writing it in by hand. A file without a date at the start of its name is
renamed, as Jekyll ignores such files.

Run from the repository root: python _cite/linkedin_sync.py
"""

import datetime as dt
import html
import math
import re
import sys
import urllib.request
from html.parser import HTMLParser
from pathlib import Path

import yaml

POSTS = Path("_posts")
IMAGES = Path("images")
DEFAULT_AUTHOR = "pritam-das"
DEFAULT_TAGS = ["lab news"]
USER_AGENT = "Mozilla/5.0 (compatible; lab-website-builder)"

FRONT_MATTER = re.compile(r"\A---\s*\n(.*?)\n---\s*\n?(.*)\Z", re.S)
DATED_NAME = re.compile(r"^\d{4}-\d{2}-\d{2}-")
URN = re.compile(r"urn:li:(activity|ugcPost|share):(\d{10,})")
URL_ID = re.compile(r"(activity|ugcPost|share)-(\d{10,})")
GREETING = re.compile(r"^(hello|hi|hey|dear|greetings|good (morning|afternoon|evening))\b", re.I)
PICTURE_REF = re.compile(r"\s*\((?:see )?(?:pictures?|pics?|photos?|images?)[^)]*\)", re.I)


def fetch(url):
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=30) as response:
        return response.geturl(), response.read()


def find_urn(text):
    match = URN.search(text) or URL_ID.search(text)
    return f"urn:li:{match.group(1)}:{match.group(2)}" if match else None


def resolve(link):
    """Return (full post url, urn) for any kind of LinkedIn post link."""
    urn = find_urn(link)
    if not urn:
        # short link such as https://lnkd.in/p/abc: follow the redirect
        final, _ = fetch(link)
        urn = find_urn(final)
        if not urn:
            raise ValueError(f"no post id found behind {link}")
        link = final
    # drop tracking parameters (utm_*, rcm, ...)
    return link.split("?")[0], urn


def published(urn):
    """LinkedIn ids carry their creation time (ms) in the top 41 bits."""
    ms = int(urn.rsplit(":", 1)[1]) >> 22
    return dt.datetime.fromtimestamp(ms / 1000, dt.timezone.utc)


class EmbedParser(HTMLParser):
    """Pull the post text and photo urls out of the public embed page."""

    def __init__(self):
        super().__init__()
        self.text, self.photos = [], []
        self.depth = 0  # >0 while inside the commentary <p>

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        test_id = attrs.get("data-test-id", "")
        if test_id == "main-feed-activity-embed-card__commentary":
            self.depth = 1
        elif self.depth and tag == "p":
            self.depth += 1
        elif self.depth and tag == "br":
            self.text.append("\n")
        if tag == "img" and "feedshare" in (attrs.get("data-delayed-url") or ""):
            self.photos.append(attrs["data-delayed-url"])

    def handle_endtag(self, tag):
        if self.depth and tag == "p":
            self.depth -= 1

    def handle_data(self, data):
        if self.depth:
            self.text.append(data)


def read_embed(urn):
    _, body = fetch(f"https://www.linkedin.com/embed/feed/update/{urn}")
    parser = EmbedParser()
    parser.feed(body.decode("utf-8", "replace"))
    text = html.unescape("".join(parser.text)).strip()
    photos = list(dict.fromkeys(parser.photos))  # unique, in order
    if not text and not photos:
        raise ValueError(f"embed page for {urn} has no text or photos (is the post public?)")
    return text, photos


def sentences(text):
    flat = PICTURE_REF.sub("", re.sub(r"\s+", " ", text)).strip()
    parts = re.split(r"(?<=[.!?])\s+(?=[\"'A-Z0-9])", flat)
    parts = [p.strip() for p in parts if p.strip()]
    # skip opening greetings such as "Hello LinkedIn Community!"
    while len(parts) > 1 and (GREETING.match(parts[0]) or len(parts[0].split()) <= 3):
        parts.pop(0)
    return parts


def shorten(text, limit):
    if len(text) <= limit:
        return text
    cut = text[:limit].rsplit(" ", 1)[0].rstrip(",;:-")
    return cut + "…"


def make_title(parts):
    title = parts[0] if parts else "LinkedIn post"
    title = re.sub(r"#\w+", "", title).strip()
    title = title.rstrip(".")
    return shorten(title, 110)


def make_summary(parts, words=45):
    summary = []
    for part in parts:
        summary.append(part)
        if len(" ".join(summary).split()) >= words:
            break
    return shorten(" ".join(summary), 600)


def estimate_height(text, photo_sizes):
    """Rough height (px) of the embedded post at 550px wide."""
    lines = sum(max(1, math.ceil(len(line) / 72)) for line in text.split("\n"))
    height = 80 + round(lines * 20.5) + 110  # header, text, reactions and buttons
    if len(photo_sizes) == 1:
        width, tall = photo_sizes[0]
        height += min(400, round(550 * tall / width))
    elif len(photo_sizes) == 2:
        height += 280
    elif photo_sizes:
        height += 370
    return int(math.ceil((height + 20) / 25) * 25)  # small pad, round up to 25


def save_photos(urls, prefix):
    saved, sizes = [], []
    for index, url in enumerate(urls, 1):
        path = IMAGES / f"{prefix}-{index}.jpg"
        if not path.exists():
            _, data = fetch(url)
            path.write_bytes(data)
        try:
            from PIL import Image

            with Image.open(path) as image:
                sizes.append(image.size)
        except Exception:
            sizes.append((4, 3))
        saved.append(path.as_posix())
    return saved, sizes


def yaml_line(key, value):
    return yaml.safe_dump({key: value}, allow_unicode=True, sort_keys=False, width=1000).rstrip("\n")


def sync(path):
    match = FRONT_MATTER.match(path.read_text(encoding="utf-8"))
    if not match:
        return None
    header, body = match.groups()
    data = yaml.safe_load(header) or {}
    link = str(data.get("linkedin") or "").strip()
    if not link:
        return None

    wanted = {"title", "date", "author", "tags", "linkedin_height", "photos"}
    short_link = not find_urn(link)
    if not short_link and wanted <= data.keys() and body.strip():
        return None  # nothing to do

    url, urn = resolve(link)
    when = published(urn)
    text, photo_urls = read_embed(urn)
    parts = sentences(text)
    stem = DATED_NAME.sub("", path.stem)
    if stem.lower().startswith(("linkedin", "untitled", "new")) or not stem:
        words = re.sub(r"[^a-z0-9]+", " ", make_title(parts).lower()).split()
        stem = "-".join(words[:6]) or "linkedin-post"

    added = []
    lines = header.split("\n")
    if short_link:
        lines = [
            yaml_line("linkedin", url) if re.match(r"^linkedin\s*:", line) else line
            for line in lines
        ]
        added.append("linkedin")

    def add(key, value):
        if key not in data:
            lines.append(yaml_line(key, value))
            added.append(key)

    add("title", make_title(parts))
    add("date", when.strftime("%Y-%m-%d %H:%M:%S %z"))
    add("author", DEFAULT_AUTHOR)
    add("tags", DEFAULT_TAGS)
    sizes = []
    if "photos" not in data and photo_urls:
        photos, sizes = save_photos(photo_urls, f"{when:%y-%m-%d}-{stem}")
        add("photos", photos)
    if "linkedin_height" not in data:
        if not sizes and data.get("photos"):
            sizes = [(4, 3)] * len(data["photos"])
        elif not sizes:
            sizes = [(4, 3)] * len(photo_urls)
        add("linkedin_height", estimate_height(text, sizes))
    if not body.strip():
        body = make_summary(parts) + "\n"
        added.append("summary")

    path.write_text("---\n" + "\n".join(lines) + "\n---\n\n" + body.lstrip("\n"), encoding="utf-8")

    if not DATED_NAME.match(path.name):
        target = path.with_name(f"{when:%Y-%m-%d}-{stem}.md")
        path.rename(target)
        added.append(f"renamed to {target.name}")
    return added


def main():
    failed = False
    for path in sorted(POSTS.glob("*.md")):
        try:
            added = sync(path)
        except Exception as error:  # keep going; one bad post shouldn't block the rest
            print(f"✗ {path}: {error}", file=sys.stderr)
            failed = True
            continue
        if added:
            print(f"✓ {path}: {', '.join(added)}")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
