# Lean English Editorial Book Carousels (Zero Docker, Zero DB)

1. Copy your `GEMINI_API_KEY` into `.env` (from `.env.example`).
2. Generate and preview a carousel locally in 2 seconds:
   ```powershell
   python generate.py --demo
   # Or live with Gemini:
   python generate.py
   ```
3. Inspect `output/<slug>/slide_1.jpg` .. `slide_6.jpg`.
4. When ready to auto-publish 2x/day, fill in `IG_USER_ID`, `IG_ACCESS_TOKEN`, and `PUBLIC_MEDIA_BASE_URL` in `.env`, and run `python publish.py --slug <slug>` via Windows Task Scheduler.
