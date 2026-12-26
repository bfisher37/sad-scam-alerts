#!/usr/bin/env python3
"""
fetch_scams.py — weekly senior scam research via Gemini + commit to GitHub
Runs in GitHub Actions: .github/workflows/weekly-scams.yml
Manual run: Actions tab > Weekly scam update > Run workflow
"""

import json
import os
import re
import subprocess
import sys
import time
from datetime import datetime, timezone

from google import genai

REPO_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCAMS_FILE = os.path.join(REPO_DIR, "scams.json")

CATEGORIES = [
    "Medicare", "Social Security", "IRS", "Grandparent",
    "Romance", "Lottery", "Tech Support", "Government", "Other"
]

GEMINI_PROMPT = """Research the most current scams targeting seniors and retirees in the United States right now. Return exactly 6 to 8 scams.

Return a JSON array of scam objects. Each object must have exactly these fields:
- id: a URL-friendly slug (lowercase, hyphens, no spaces) — unique name for this scam
- name: the common name people search for (3-6 words)
- category: one of exactly: Medicare, Social Security, IRS, Grandparent, Romance, Lottery, Tech Support, Government, Other
- summary: 1-2 plain sentences describing the scam, no scare tactics
- red_flags: array of 2-4 short bullet points (strings, no bullet characters)
- what_to_do: 1-2 sentences with specific action steps and where to report
- source_date: current month in YYYY-MM format
- active: true

Focus on scams that are CURRENTLY circulating — not historical examples. Include any scams that have surged recently or are newly reported.

Return ONLY the JSON array, no preamble, no markdown, no code fences. Start directly with [."""


def slugify(text):
    text = text.lower().strip()
    text = re.sub(r"[^\w\s-]", "", text)
    text = re.sub(r"[\s_]+", "-", text)
    return text[:60]


def call_gemini():
    client = genai.Client()
    response = client.models.generate_content(
        model="gemini-3.5-flash",
        contents=GEMINI_PROMPT,
        config={
            "tools": [{"google_search": {}}],
            "temperature": 0.3,
            "max_output_tokens": 8192,
        },
    )
    parts = response.candidates[0].content.parts
    full_text = "".join([p.text for p in parts if hasattr(p, "text") and p.text])
    full_text = full_text.strip()
    full_text = re.sub(r"^```(?:json)?\s*", "", full_text)
    full_text = re.sub(r"\s*```\s*$", "", full_text)
    return json.loads(full_text)


def call_gemini_with_retry(attempts=3, wait=30):
    """Gemini occasionally returns truncated JSON; a retry usually fixes it."""
    for n in range(1, attempts + 1):
        try:
            scams = call_gemini()
            if not isinstance(scams, list) or not scams:
                raise ValueError("expected a non-empty JSON array")
            return scams
        except Exception as e:
            print(f"Gemini attempt {n}/{attempts} failed: {e}", file=sys.stderr)
            if n == attempts:
                raise
            time.sleep(wait)


def load_existing():
    """Read the checked-out list. Fails rather than ever starting from empty."""
    with open(SCAMS_FILE, encoding="utf-8") as f:
        data = json.load(f)
    if not data.get("scams"):
        raise ValueError("scams.json has no scams; refusing to overwrite it")
    return data


def validate_scam(s):
    if not isinstance(s, dict):
        return False
    required = {"id", "name", "category", "summary", "red_flags", "what_to_do", "source_date", "active"}
    if not required.issubset(s.keys()):
        return False
    if s["category"] not in CATEGORIES:
        s["category"] = "Other"
    if not isinstance(s["red_flags"], list) or len(s["red_flags"]) == 0:
        return False
    if not s.get("id"):
        s["id"] = slugify(s.get("name", "scam"))
    return True


def merge(existing, new_scams):
    existing_ids = {s["id"] for s in existing["scams"]}
    added = 0
    for scam in new_scams:
        if not validate_scam(scam):
            print(f"  Skipping invalid scam: {str(scam)[:80]}", file=sys.stderr)
            continue
        if scam["id"] not in existing_ids:
            existing["scams"].append(scam)
            existing_ids.add(scam["id"])
            added += 1
            print(f"  + Added: {scam['name']}")
        else:
            print(f"  ~ Exists: {scam['name']}")
    existing["updated"] = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    print(f"Merge complete: {added} new scam(s) added, {len(existing['scams'])} total.")
    return existing


def write_and_push(data):
    with open(SCAMS_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)
        f.write("\n")

    subprocess.run(["git", "-C", REPO_DIR, "add", "scams.json"], check=True)

    result = subprocess.run(["git", "-C", REPO_DIR, "diff", "--cached", "--quiet"])
    if result.returncode == 0:
        print("No changes to commit.")
        return

    msg = f"Weekly scam update {data['updated']}"
    subprocess.run(["git", "-C", REPO_DIR, "commit", "-m", msg], check=True)
    subprocess.run(["git", "-C", REPO_DIR, "push", "origin", "main"], check=True)
    print("Pushed to GitHub.")


def main():
    if not os.environ.get("GEMINI_API_KEY"):
        print("ERROR: GEMINI_API_KEY not set", file=sys.stderr)
        sys.exit(1)

    print(f"[{datetime.now(timezone.utc).isoformat()}] Starting scam fetch...")

    print("Calling Gemini API...")
    try:
        new_scams = call_gemini_with_retry()
        print(f"Gemini returned {len(new_scams)} scam(s).")
    except Exception as e:
        print(f"ERROR: Gemini API call failed: {e}", file=sys.stderr)
        sys.exit(1)

    print("Loading existing scams.json...")
    existing = load_existing()

    print("Merging...")
    merged = merge(existing, new_scams)

    print("Writing and pushing...")
    write_and_push(merged)

    print("Done.")


if __name__ == "__main__":
    main()
