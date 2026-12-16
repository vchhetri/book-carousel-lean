"""Lean English Editorial Carousel Generator (zero Docker, zero DB, zero FFmpeg).

Generates 6 magazine-grade 1080x1350 (4:5) JPEG slides + an ASCI/Amazon-compliant
caption for English Dark Psychology, Literary Fiction, and Thriller books.
"""

from __future__ import annotations

import argparse
import json
import os
import random
import re
import textwrap
import time
from pathlib import Path
from typing import Any

import httpx
from PIL import Image, ImageDraw, ImageFilter, ImageFont

ROOT = Path(__file__).resolve().parent
BOOKS_FILE = ROOT / "books.json"
OUTPUT_DIR = ROOT / "output"

BANNED_CLICHES = (
    "delve",
    "tapestry",
    "testament",
    "in today's fast-paced world",
    "in a world where",
    "buckle up",
    "game-changer",
    "unlock your potential",
    "let's dive in",
)
PRICE_RE = re.compile(r"(?:₹\s*\d+|\$\s*\d+|€\s*\d+|£\s*\d+|\b(?:rs\.?|inr|usd)\s*\d+)", re.I)
PIRACY_RE = re.compile(r"\b(pdf\s*download|free\s*pdf|free\s*epub|pirated|libgen|z-?lib|oceanofpdf)\b", re.I)

SERIF_ITALIC = (
    "C:/Windows/Fonts/georgiaz.ttf",
    "C:/Windows/Fonts/georgiai.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSerif-BoldItalic.ttf",
)
SERIF_BOLD = (
    "C:/Windows/Fonts/georgiab.ttf",
    "C:/Windows/Fonts/georgia.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf",
)
SANS_BOLD = (
    "C:/Windows/Fonts/segoeuib.ttf",
    "C:/Windows/Fonts/arialbd.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
)
SANS_REG = (
    "C:/Windows/Fonts/segoeui.ttf",
    "C:/Windows/Fonts/arial.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
)


def load_env(env_path: Path | None = None) -> dict[str, str]:
    """Load key=value pairs from .env without requiring python-dotenv."""
    path = env_path or (ROOT / ".env")
    env = dict(os.environ)
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            env.setdefault(k.strip(), v.strip().strip('"').strip("'"))
    return env


def _font(candidates: tuple[str, ...], size: int) -> ImageFont.ImageFont:
    for path in candidates:
        if Path(path).exists():
            return ImageFont.truetype(path, size=size)
    return ImageFont.load_default()


def validate_post_compliance(data: dict[str, Any], book: dict[str, Any]) -> None:
    """Enforce creative quality, copyright quote caps, and Amazon price rules."""
    hook = (data.get("hook") or "").strip()
    slides = data.get("slides") or []
    quote = (data.get("quote") or "").strip()
    caption_body = (data.get("caption_body") or "").strip()

    if not hook or len(hook.split()) > 10:
        raise ValueError("Hook must be 1-10 words.")
    if len(slides) != 4:
        raise ValueError("Expected exactly 4 insight slides.")

    text_blob = "\n".join(
        [hook, quote, caption_body]
        + [f"{s.get('kicker','')} {s.get('title','')} {s.get('body','')}" for s in slides]
    )
    low = text_blob.lower()
    for cliche in BANNED_CLICHES:
        if cliche in low:
            raise ValueError(f"Banned AI cliche detected: {cliche}")
    if PRICE_RE.search(text_blob):
        raise ValueError("Hardcoded prices are forbidden (Amazon Associates rule).")
    if PIRACY_RE.search(text_blob):
        raise ValueError("Piracy/PDF download wording is forbidden.")
    if book.get("license_mode") == "commentary_only" and len(quote.split()) > 15:
        raise ValueError("Quotes on copyrighted books must be <= 15 words.")


def build_compliant_caption(caption_body: str, hashtags: list[str], has_affiliate: bool) -> str:
    """Prepend ASCI/CCPA disclosure on Line 1 before '...more'."""
    parts: list[str] = []
    if has_affiliate:
        parts.append("#Affiliate #Ad (Book link in bio / DM; I may earn a commission.)")
    parts.append(caption_body.strip())
    parts.append('Comment "READ" and I will send you the reading guide & book link.')
    tags = [t if t.startswith("#") else f"#{t}" for t in hashtags if str(t).strip()]
    if tags:
        parts.append(" ".join(tags[:6]))
    return "\n\n".join(parts)


def generate_with_gemini(book: dict[str, Any], env: dict[str, str]) -> dict[str, Any]:
    """Generate sharp human-style English carousel copy via Gemini Free Tier."""
    api_key = env.get("GEMINI_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY is missing in .env")

    model = env.get("GEMINI_MODEL", "gemini-flash-lite-latest").strip() or "gemini-flash-lite-latest"
    headers = {"x-goog-api-key": api_key}
    is_pd = book.get("license_mode") == "public_domain"
    quote_rule = (
        "Include 1 memorable quote (<= 20 words) from this public-domain book."
        if is_pd
        else "Include 1 short quote (<= 13 words) or a 1-sentence thematic reflection."
    )

    prompt = f"""You are a top Bookstagram editorial creator (Kinfolk / New Yorker literary taste).
Write a 6-slide English Instagram carousel analyzing this book:

Title: {book['title']}
Author: {book['author']} ({book.get('year', '')})
Subgenre: {book.get('subgenre', 'Fiction')}
Core Angle: {book.get('angle', '')}

Strict Rules:
- 'hook': 5-8 words, punchy curiosity gap (e.g., "Why guilt destroys you before anyone knows"). Never start with "Book Review:".
- 'slides': array of exactly 4 objects, each with:
  - 'kicker': 2-4 words (e.g., "The Silent Trap")
  - 'body': 18-26 words of sharp, human insight (no bullet lists, no academic tone).
  - 'highlight': 3-5 exact consecutive words from 'body' to highlight with an amber marker.
- 'quote': {quote_rule}
- 'caption_body': 2 crisp sentences that spark discussion in comments (no prices, no hashtags).
- 'hashtags': 5 relevant literary hashtags.
- NEVER use AI cliches ("delve", "tapestry", "testament", "game-changer", "buckle up", "in today's world").
- NEVER mention prices or currency symbols.

Return ONLY valid JSON with keys: hook, slides, quote, caption_body, hashtags."""

    candidates = list(dict.fromkeys([model, "gemini-flash-lite-latest", "gemini-2.5-flash", "gemini-2.0-flash"]))
    last_error = "No Gemini candidate succeeded."
    with httpx.Client(timeout=30.0) as client:
        for candidate in candidates:
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{candidate}:generateContent"
            for attempt in range(2):
                resp = client.post(
                    url,
                    headers=headers,
                    json={
                        "contents": [{"parts": [{"text": prompt}]}],
                        "generationConfig": {"temperature": 0.75, "responseMimeType": "application/json"},
                    },
                )
                if resp.status_code == 404:
                    last_error = f"{candidate}: 404 Not Found"
                    break
                if resp.status_code in (429, 500, 502, 503, 504):
                    last_error = f"{candidate}: HTTP {resp.status_code}"
                    if attempt == 0:
                        time.sleep(1.5)
                        continue
                    break
                resp.raise_for_status()
                raw = resp.json()["candidates"][0]["content"]["parts"][0]["text"]
                cleaned = re.sub(r"^```(?:json)?|```$", "", raw.strip(), flags=re.M).strip()
                data = json.loads(cleaned)
                validate_post_compliance(data, book)
                return data
    raise RuntimeError(f"Could not generate a compliant carousel from Gemini ({last_error}).")


def fetch_book_cover(title: str, author: str, dest: Path) -> bool:
    """Download real book cover from Open Library Covers API (no key required)."""
    try:
        with httpx.Client(timeout=12.0, follow_redirects=True) as client:
            r = client.get("https://openlibrary.org/search.json", params={"title": title, "author": author, "limit": 3})
            if r.status_code != 200:
                return False
            for doc in r.json().get("docs", []):
                cid = doc.get("cover_i")
                if cid:
                    img = client.get(f"https://covers.openlibrary.org/b/id/{cid}-L.jpg")
                    if img.status_code == 200 and len(img.content) > 5000:
                        dest.write_bytes(img.content)
                        return True
    except Exception:
        return False
    return False


def _paper_canvas(dark: bool) -> Image.Image:
    """Create 1080x1350 editorial canvas with subtle analog paper grain."""
    base_rgb = (20, 21, 27) if dark else (246, 241, 231)
    img = Image.new("RGB", (1080, 1350), base_rgb)
    rng = random.Random(42 if dark else 7)
    px = img.load()
    # Sparse micro-specks for warm editorial texture (fast on 1080x1350)
    delta = 7 if dark else -6
    for _ in range(18000):
        x = rng.randint(0, 1079)
        y = rng.randint(0, 1349)
        r, g, b = px[x, y]
        px[x, y] = (max(0, min(255, r + delta)), max(0, min(255, g + delta)), max(0, min(255, b + delta)))
    return img


def _draw_wrapped_with_highlight(
    draw: ImageDraw.ImageDraw,
    text: str,
    highlight: str,
    font: ImageFont.ImageFont,
    x: int,
    start_y: int,
    width_chars: int,
    line_height: int,
    fg: tuple[int, int, int],
    mark_rgba: tuple[int, int, int, int],
    canvas: Image.Image,
) -> int:
    lines = textwrap.wrap(" ".join(text.split()), width=width_chars)
    joined = " ".join(lines)
    hl_clean = " ".join((highlight or "").split()).strip()
    span_start, span_end = -1, -1
    if hl_clean:
        idx = joined.lower().find(hl_clean.lower())
        if idx != -1:
            span_start, span_end = idx, idx + len(hl_clean)

    overlay = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    odraw = ImageDraw.Draw(overlay)
    y = start_y
    cursor = 0
    for line in lines:
        line_start = cursor
        line_end = cursor + len(line)
        cursor = line_end + 1  # account for space between wrapped lines
        if span_start != -1:
            ov_start = max(span_start, line_start) - line_start
            ov_end = min(span_end, line_end) - line_start
            if ov_start < ov_end:
                pre_w = draw.textlength(line[:ov_start], font=font)
                seg_w = draw.textlength(line[ov_start:ov_end], font=font)
                odraw.rounded_rectangle(
                    [x + pre_w - 6, y + 6, x + pre_w + seg_w + 6, y + line_height - 10],
                    radius=8,
                    fill=mark_rgba,
                )
        y += line_height

    canvas.paste(Image.alpha_composite(canvas.convert("RGBA"), overlay).convert("RGB"))
    draw = ImageDraw.Draw(canvas)
    y = start_y
    for line in lines:
        draw.text((x, y), line, font=font, fill=fg)
        y += line_height
    return y


def _render_frame_chrome(
    canvas: Image.Image,
    book: dict[str, Any],
    slide_num: int,
    total_slides: int,
    dark: bool,
    has_affiliate: bool,
) -> ImageDraw.ImageDraw:
    draw = ImageDraw.Draw(canvas)
    fg_muted = (170, 164, 154) if dark else (112, 104, 96)
    accent = (238, 190, 96) if dark else (186, 86, 38)
    border = (48, 50, 60) if dark else (218, 210, 198)

    f_meta = _font(SANS_BOLD, 21)
    f_foot = _font(SANS_REG, 22)

    draw.text((88, 72), f"{book['title'].upper()}  ·  {book['author'].upper()}", font=f_meta, fill=fg_muted)
    draw.text((992, 72), f"{slide_num:02d} / {total_slides:02d}", font=f_meta, fill=fg_muted, anchor="ra")
    draw.line([(88, 118), (992, 118)], fill=border, width=2)

    draw.line([(88, 1230), (992, 1230)], fill=border, width=2)
    left_foot = "LITERARY VAULT" + ("  ·  #Affiliate" if (has_affiliate and slide_num in (1, total_slides)) else "")
    right_foot = "SWIPE →" if slide_num < total_slides else "SAVE FOR LATER"
    draw.text((88, 1258), left_foot, font=f_foot, fill=fg_muted)
    draw.text((992, 1258), right_foot, font=f_meta, fill=accent, anchor="ra")
    return draw


def render_carousel(
    book: dict[str, Any],
    data: dict[str, Any],
    out_dir: Path,
    cover_path: Path | None,
    has_affiliate: bool,
) -> list[Path]:
    """Render 6 clean 1080x1350 editorial JPEG slides."""
    out_dir.mkdir(parents=True, exist_ok=True)
    paths: list[Path] = []
    total = 6

    f_hook = _font(SERIF_ITALIC, 68)
    f_kicker = _font(SERIF_BOLD, 50)
    f_body = _font(SANS_REG, 43)
    f_sub = _font(SANS_BOLD, 24)
    f_quote = _font(SERIF_ITALIC, 52)

    # Slide 1: Deep Charcoal Cover + Book Cover (or centered editorial emblem) + Hook
    s1 = _paper_canvas(dark=True)
    d1 = _render_frame_chrome(s1, book, 1, total, dark=True, has_affiliate=has_affiliate)
    has_cover = bool(cover_path and cover_path.exists())
    if has_cover:
        cov = Image.open(cover_path).convert("RGB")
        cov.thumbnail((250, 360))
        shadow = Image.new("RGBA", (cov.width + 36, cov.height + 36), (0, 0, 0, 0))
        ImageDraw.Draw(shadow).rectangle([18, 18, cov.width + 18, cov.height + 18], fill=(0, 0, 0, 150))
        shadow = shadow.filter(ImageFilter.GaussianBlur(10))
        sx = (1080 - cov.width) // 2
        s1.paste(shadow, (sx - 18, 172), shadow)
        s1.paste(cov, (sx, 190))
        y_cursor = 190 + cov.height + 64
    else:
        y_cursor = 430

    d1.text((540, y_cursor), book.get("subgenre", "LITERATURE").upper(), font=f_sub, fill=(238, 190, 96), anchor="mm")
    hook_lines = textwrap.wrap(data["hook"], width=22)
    hy = y_cursor + 56
    for line in hook_lines:
        d1.text((540, hy), line, font=f_hook, fill=(248, 243, 234), anchor="ma")
        hy += 84
    if not has_cover:
        d1.line([(460, hy + 28), (620, hy + 28)], fill=(238, 190, 96), width=2)
        d1.text((540, hy + 68), f"{book['title']}  ·  4 key ideas", font=_font(SANS_REG, 24), fill=(170, 164, 154), anchor="mm")
    p1 = out_dir / "slide_1.jpg"
    s1.save(p1, quality=94)
    paths.append(p1)

    # Slides 2-5: Warm Cream Editorial Paper Insights with Highlighter
    for idx, slide in enumerate(data["slides"], start=2):
        sc = _paper_canvas(dark=False)
        dc = _render_frame_chrome(sc, book, idx, total, dark=False, has_affiliate=has_affiliate)
        dc.text((88, 305), f"0{idx - 1}", font=f_sub, fill=(186, 86, 38))
        kicker_lines = textwrap.wrap(slide["kicker"], width=23)
        ky = 355
        for line in kicker_lines:
            dc.text((88, ky), line, font=f_kicker, fill=(27, 25, 23))
            ky += 62
        dc.line([(88, ky + 14), (168, ky + 14)], fill=(186, 86, 38), width=3)

        _draw_wrapped_with_highlight(
            draw=dc,
            text=slide["body"],
            highlight=slide.get("highlight", ""),
            font=f_body,
            x=88,
            start_y=ky + 54,
            width_chars=32,
            line_height=62,
            fg=(44, 41, 38),
            mark_rgba=(245, 197, 99, 120),
            canvas=sc,
        )
        pn = out_dir / f"slide_{idx}.jpg"
        sc.save(pn, quality=94)
        paths.append(pn)

    # Slide 6: Deep Charcoal Quote & Comment CTA
    s6 = _paper_canvas(dark=True)
    d6 = _render_frame_chrome(s6, book, 6, total, dark=True, has_affiliate=has_affiliate)
    quote = data.get("quote") or book.get("angle", "")
    q_lines = textwrap.wrap(f'"{quote}"', width=26)
    qy = 340
    for line in q_lines:
        d6.text((540, qy), line, font=f_quote, fill=(248, 243, 234), anchor="ma")
        qy += 68

    d6.rounded_rectangle([140, 860, 940, 1020], radius=24, fill=(32, 34, 44), outline=(238, 190, 96), width=2)
    d6.text((540, 912), 'Comment "READ" below', font=_font(SANS_BOLD, 34), fill=(238, 190, 96), anchor="mm")
    d6.text((540, 968), "and I will send you the book notes & link.", font=_font(SANS_REG, 26), fill=(225, 220, 212), anchor="mm")

    p6 = out_dir / "slide_6.jpg"
    s6.save(p6, quality=94)
    paths.append(p6)
    return paths


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate a 6-slide English editorial book carousel.")
    parser.add_argument("--slug", help="Specific book slug from books.json")
    parser.add_argument("--demo", action="store_true", help="Render locally using offline sample copy (no API key needed)")
    args = parser.parse_args()

    books = json.loads(BOOKS_FILE.read_text(encoding="utf-8"))
    book = next((b for b in books if b["slug"] == args.slug), None) if args.slug else next((b for b in books if b["status"] == "queued"), None)
    if not book:
        raise SystemExit("No queued book found in books.json.")

    env = load_env()
    if args.demo:
        data = {
            "hook": "Why guilt destroys you before anyone knows",
            "slides": [
                {
                    "kicker": "The Rationalization Trap",
                    "body": "Raskolnikov convinces himself extraordinary people sit above normal rules, yet his own conscience turns against him within hours.",
                    "highlight": "conscience turns against him",
                },
                {
                    "kicker": "Isolation Amplifies Fear",
                    "body": "The real punishment is not a prison cell—it is carrying a secret you cannot speak aloud to anyone.",
                    "highlight": "carrying a secret you cannot",
                },
                {
                    "kicker": "Pride Masks Suffering",
                    "body": "Dostoevsky shows how wounded pride disguises itself as superiority when people feel powerless and unseen by the world.",
                    "highlight": "disguises itself as superiority",
                },
                {
                    "kicker": "Why Read It Today",
                    "body": "If you overthink every mistake at two in the morning, this 1866 novel reads like a mirror.",
                    "highlight": "reads like a mirror",
                },
            ],
            "quote": "Pain and suffering are always inevitable for a large intelligence and a deep heart.",
            "caption_body": "Every overthinker should read Crime and Punishment once. What novel changed how you understand human psychology?",
            "hashtags": ["#dostoevsky", "#classicbooks", "#darkpsychology", "#bookstagram", "#philosophy"],
        }
        validate_post_compliance(data, book)
    else:
        data = generate_with_gemini(book, env)

    post_dir = OUTPUT_DIR / book["slug"]
    cover_path = post_dir / "cover.jpg"
    has_cover = fetch_book_cover(book["title"], book["author"], cover_path)
    has_aff = "amazon." in (book.get("store_url") or "")
    slides = render_carousel(book, data, post_dir, cover_path if has_cover else None, has_aff)
    caption = build_compliant_caption(data["caption_body"], data["hashtags"], has_aff)

    meta = {
        "slug": book["slug"],
        "title": book["title"],
        "caption": caption,
        "slides": [str(p) for p in slides],
        "store_url": book.get("store_url", ""),
    }
    (post_dir / "post.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
    print(f"Rendered {len(slides)} slides to: {post_dir}")
    print("\n--- CAPTION ---\n" + caption)


if __name__ == "__main__":
    main()
