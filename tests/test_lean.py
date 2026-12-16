"""Compliance, caption, rendering, and dry-run tests for book-carousel-lean."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx
from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from generate import build_compliant_caption, generate_with_gemini, render_carousel, validate_post_compliance
from publish import publish_carousel


def _sample_data() -> dict:
    return {
        "hook": "Why guilt destroys you before anyone knows",
        "slides": [
            {
                "kicker": "The Rationalization Trap",
                "body": "Raskolnikov convinces himself extraordinary people sit above rules, yet conscience turns against him fast.",
                "highlight": "conscience turns against him",
            },
            {
                "kicker": "Isolation Sharpens Fear",
                "body": "Silence inside a cramped room makes every knock sound like an accusation.",
                "highlight": "makes every knock sound",
            },
            {
                "kicker": "Intellect Meets Cat-and-Mouse",
                "body": "Porfiry uses calm patience instead of force so Raskolnikov talks himself into panic.",
                "highlight": "talks himself into panic",
            },
            {
                "kicker": "Redemption Over Ego",
                "body": "Sonia shows that honesty, not superiority, ends the war inside his mind.",
                "highlight": "ends the war inside",
            },
        ],
        "quote": "Pain and suffering are always inevitable for a large intelligence.",
        "caption_body": "Why Crime and Punishment still hits hard in 2026.",
        "hashtags": ["dostoevsky", "#classicbooks"],
    }


class LeanCarouselTests(unittest.TestCase):
    def setUp(self) -> None:
        self.pd_book = {
            "slug": "crime-and-punishment",
            "title": "Crime and Punishment",
            "author": "Fyodor Dostoevsky",
            "subgenre": "Dark Psychology",
            "license_mode": "public_domain",
        }
        self.cr_book = {
            "slug": "the-silent-patient",
            "title": "The Silent Patient",
            "author": "Alex Michaelides",
            "subgenre": "Psychological Thriller",
            "license_mode": "commentary_only",
        }

    def test_valid_data_passes(self) -> None:
        validate_post_compliance(_sample_data(), self.pd_book)

    def test_blocks_ai_cliches(self) -> None:
        bad = _sample_data()
        bad["slides"][0]["body"] = "This story is a testament to human resilience."
        with self.assertRaisesRegex(ValueError, "cliche"):
            validate_post_compliance(bad, self.pd_book)

    def test_blocks_hardcoded_prices(self) -> None:
        bad = _sample_data()
        bad["caption_body"] = "Grab your copy today for $14.99!"
        with self.assertRaisesRegex(ValueError, "prices"):
            validate_post_compliance(bad, self.pd_book)

    def test_blocks_piracy_wording(self) -> None:
        bad = _sample_data()
        bad["slides"][1]["kicker"] = "Free PDF Download"
        with self.assertRaisesRegex(ValueError, "Piracy"):
            validate_post_compliance(bad, self.pd_book)

    def test_blocks_long_quotes_on_copyrighted_books(self) -> None:
        bad = _sample_data()
        bad["quote"] = " ".join(["word"] * 16)
        with self.assertRaisesRegex(ValueError, "<= 15 words"):
            validate_post_compliance(bad, self.cr_book)

    def test_caption_places_affiliate_disclosure_on_line_one(self) -> None:
        cap = build_compliant_caption("Deep literary insight.", ["books", "#reading"], has_affiliate=True)
        first_line = cap.splitlines()[0]
        self.assertTrue(first_line.startswith("#Affiliate #Ad"))
        self.assertIn("#books #reading", cap)

        no_aff = build_compliant_caption("Deep literary insight.", ["books"], has_affiliate=False)
        self.assertNotIn("#Affiliate", no_aff)

    def test_render_carousel_creates_six_1080x1350_jpegs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp) / "carousel"
            paths = render_carousel(self.pd_book, _sample_data(), out_dir, cover_path=None, has_affiliate=True)
            self.assertEqual(len(paths), 6)
            for idx, p in enumerate(paths, start=1):
                self.assertEqual(p.name, f"slide_{idx}.jpg")
                self.assertTrue(p.exists())
                with Image.open(p) as im:
                    self.assertEqual(im.size, (1080, 1350))

    def test_publish_dry_run_cli(self) -> None:
        proc = subprocess.run(
            [sys.executable, str(ROOT / "publish.py"), "--slug", "crime-and-punishment", "--dry-run"],
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            check=True,
        )
        self.assertIn("DRY RUN OK:", proc.stdout)
        self.assertIn("crime-and-punishment", proc.stdout)

    def test_gemini_retries_and_falls_back_on_503(self) -> None:
        payload = {"candidates": [{"content": {"parts": [{"text": json.dumps(_sample_data())}]}}]}
        responses = [
            httpx.Response(503, request=httpx.Request("POST", "https://example.com")),
            httpx.Response(503, request=httpx.Request("POST", "https://example.com")),
            httpx.Response(200, json=payload, request=httpx.Request("POST", "https://example.com")),
        ]
        with patch("generate.time.sleep"), patch.object(httpx.Client, "post", side_effect=responses) as mock_post:
            out = generate_with_gemini(self.pd_book, {"GEMINI_API_KEY": "test-key", "GEMINI_MODEL": "gemini-flash-lite-latest"})
        self.assertEqual(out["hook"], _sample_data()["hook"])
        self.assertEqual(mock_post.call_count, 3)

    def test_publish_carousel_preflights_and_polls_status(self) -> None:
        meta = {"slug": "crime-and-punishment", "caption": "#Affiliate #Ad\n\nTest"}
        head_ok = httpx.Response(200, request=httpx.Request("HEAD", "https://example.com"))
        post_resps = [
            httpx.Response(200, json={"id": f"c{i}"}, request=httpx.Request("POST", "https://example.com"))
            for i in range(1, 7)
        ] + [
            httpx.Response(200, json={"id": "parent_1"}, request=httpx.Request("POST", "https://example.com")),
            httpx.Response(200, json={"id": "ig_media_99"}, request=httpx.Request("POST", "https://example.com")),
        ]
        get_resp = httpx.Response(200, json={"status_code": "FINISHED"}, request=httpx.Request("GET", "https://example.com"))
        with (
            patch.object(httpx.Client, "head", return_value=head_ok) as mock_head,
            patch.object(httpx.Client, "post", side_effect=post_resps) as mock_post,
            patch.object(httpx.Client, "get", return_value=get_resp) as mock_get,
        ):
            media_id = publish_carousel(meta, "https://raw.githubusercontent.com/u/r/main/output", "12345", "tok")
        self.assertEqual(media_id, "ig_media_99")
        self.assertEqual(mock_head.call_count, 6)
        self.assertEqual(mock_post.call_count, 8)
        self.assertEqual(mock_get.call_count, 1)


if __name__ == "__main__":
    unittest.main()
