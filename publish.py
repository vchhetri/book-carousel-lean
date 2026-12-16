"""Lean Instagram Carousel Publisher (official Meta Graph API).

Requires your rendered slide_1.jpg..slide_6.jpg to be reachable via a public HTTPS
base URL (e.g., GitHub raw URL, Cloudflare R2, or local Cloudflare Tunnel).
"""

from __future__ import annotations

import argparse
import json
import time
from pathlib import Path
import httpx

from generate import BOOKS_FILE, OUTPUT_DIR, load_env


def _raise_for_meta(resp: httpx.Response, step: str) -> dict:
    if resp.is_error:
        raise RuntimeError(f"Meta API error at {step} (HTTP {resp.status_code}): {resp.text}")
    return resp.json()


def publish_carousel(post_meta: dict, public_base_url: str, ig_user_id: str, token: str) -> str:
    """Publish 6-slide carousel via official Meta Graph API."""
    base = public_base_url.rstrip("/")
    slug = post_meta["slug"]
    image_urls = [f"{base}/{slug}/slide_{i}.jpg" for i in range(1, 7)]
    graph = "https://graph.facebook.com/v21.0"

    with httpx.Client(timeout=30.0, follow_redirects=True) as client:
        for url in image_urls:
            check = client.head(url)
            if check.status_code >= 400:
                raise RuntimeError(
                    f"Slide URL is not publicly reachable ({check.status_code}): {url}\n"
                    f"Push output/{slug}/ to GitHub first so Meta can download the slides."
                )

        child_ids: list[str] = []
        for url in image_urls:
            r = client.post(
                f"{graph}/{ig_user_id}/media",
                data={"image_url": url, "is_carousel_item": "true", "access_token": token},
            )
            child_ids.append(_raise_for_meta(r, "create_item")["id"])

        parent = client.post(
            f"{graph}/{ig_user_id}/media",
            data={
                "media_type": "CAROUSEL",
                "children": ",".join(child_ids),
                "caption": post_meta["caption"],
                "access_token": token,
            },
        )
        parent_id = _raise_for_meta(parent, "create_carousel")["id"]

        for _ in range(15):
            st = client.get(
                f"{graph}/{parent_id}",
                params={"fields": "status_code", "access_token": token},
            )
            status = _raise_for_meta(st, "poll_container").get("status_code")
            if status == "FINISHED":
                break
            if status in ("ERROR", "EXPIRED"):
                raise RuntimeError(f"Meta container failed with status={status}")
            time.sleep(2.0)

        pub = client.post(
            f"{graph}/{ig_user_id}/media_publish",
            data={"creation_id": parent_id, "access_token": token},
        )
        return _raise_for_meta(pub, "media_publish")["id"]


def main() -> None:
    parser = argparse.ArgumentParser(description="Publish a generated carousel to Instagram.")
    parser.add_argument("--slug", required=True, help="Book slug inside output/")
    parser.add_argument("--dry-run", action="store_true", help="Print payload without calling Meta")
    args = parser.parse_args()

    post_meta = json.loads((OUTPUT_DIR / args.slug / "post.json").read_text(encoding="utf-8"))
    env = load_env()

    if args.dry_run:
        print("DRY RUN OK:", json.dumps(post_meta, indent=2))
        return

    media_id = publish_carousel(
        post_meta=post_meta,
        public_base_url=env["PUBLIC_MEDIA_BASE_URL"],
        ig_user_id=env["IG_USER_ID"],
        token=env["IG_ACCESS_TOKEN"],
    )
    books = json.loads(BOOKS_FILE.read_text(encoding="utf-8"))
    for b in books:
        if b["slug"] == args.slug:
            b["status"] = "published"
            b["ig_media_id"] = media_id
    BOOKS_FILE.write_text(json.dumps(books, indent=2), encoding="utf-8")
    print(f"Published carousel {args.slug} -> IG Media ID: {media_id}")


if __name__ == "__main__":
    main()
