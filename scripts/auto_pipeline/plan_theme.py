#!/usr/bin/env python3
"""
Plan a new 5-stage 4K dynamic wallpaper theme using Gemini 4 + Google Search.

Priority:
1. If --idea-title is provided (from a GitHub `wallpaper-idea` Issue or manual dispatch),
   build the 5-stage plan around that landmark/theme.
2. Otherwise, use Gemini 4 with Google Search grounding to discover a real-world,
   seasonally fitting scenic landmark that does not duplicate existing catalog entries.
"""

import argparse
import datetime
import json
import os
import re
import subprocess
import sys
from pathlib import Path

LIVE_CATALOG_URL = os.environ.get("CLOUDBASE_BASE", "").rstrip("/") + "/catalog.json"

STAGE_META = [
    ("01_dawn.jpg", "dawn", "06:30"),
    ("02_midday.jpg", "midday", "12:00"),
    ("03_sunset.jpg", "sunset", "18:30"),
    ("04_bluehour.jpg", "bluehour", "20:30"),
    ("05_midnight.jpg", "midnight", "00:00"),
]


def fetch_existing_catalog() -> list[dict]:
    try:
        raw = subprocess.check_output(
            [
                "curl",
                "-fsSL",
                "--retry",
                "5",
                "--retry-delay",
                "3",
                "--retry-all-errors",
                "-A",
                "4KBZ-AutoPipeline/1.0",
                LIVE_CATALOG_URL,
            ],
            text=True,
            timeout=90,
        )
        data = json.loads(raw)
        return data.get("wallpapers", [])
    except Exception as exc:
        print(f"[WARN] Failed to fetch live catalog.json ({exc}); falling back to empty list.", file=sys.stderr)
        return []


def fetch_open_review_prs() -> list[str]:
    repo = os.environ.get("GITHUB_REPOSITORY", "").strip()
    if not repo:
        return []
    try:
        out = subprocess.check_output(
            [
                "gh",
                "pr",
                "list",
                "--repo",
                repo,
                "--state",
                "open",
                "--label",
                "wallpaper-review",
                "--json",
                "number,title",
                "--limit",
                "50",
            ],
            text=True,
            stderr=subprocess.DEVNULL,
            timeout=30,
        )
        return [f"PR #{pr['number']}: {pr.get('title', '')}" for pr in json.loads(out)]
    except Exception as exc:
        print(f"[WARN] Failed to list open wallpaper-review PRs ({exc}).", file=sys.stderr)
        return []


def sanitize_slug(raw: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "_", raw.lower()).strip("_")
    return slug[:28] or "landscape"


def to_pascal_case(slug: str) -> str:
    parts = [p for p in re.split(r"[^a-zA-Z0-9]+", slug) if p]
    return "".join(p[:1].upper() + p[1:] for p in parts) or "DynamicTheme"


def extract_json_object(text: str) -> dict:
    cleaned = text.strip()
    fence = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", cleaned, flags=re.DOTALL)
    if fence:
        cleaned = fence.group(1)
    else:
        start = cleaned.find("{")
        end = cleaned.rfind("}")
        if start != -1 and end != -1 and end > start:
            cleaned = cleaned[start : end + 1]
    return json.loads(cleaned)


def call_gemini_text(prompt: str, model: str = "gemini-4-hydrogen") -> str:
    cmd = [
        "gemini-api",
        "generate",
        prompt,
        "-m",
        model,
        "--stream=false",
        "--body",
        json.dumps({"tools": [{"type": "google_search"}]}),
        "-o",
        "json",
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, check=True)
    payload = json.loads(res.stdout)
    # Interactions API response: text lives in .steps[] model_output content[] text
    chunks = []
    for step in payload.get("steps", []):
        if step.get("type") == "model_output":
            for c in step.get("content", []):
                if c.get("type") == "text" and c.get("text"):
                    chunks.append(c["text"])
    if not chunks and isinstance(payload.get("text"), str):
        chunks.append(payload["text"])
    if not chunks:
        raise RuntimeError(f"Empty model output from gemini-api generate: {res.stdout[:500]}")
    return "\n".join(chunks)


def build_planning_prompt(
    existing: list[dict],
    open_prs: list[str],
    idea_title: str,
    idea_body: str,
    month_str: str,
) -> str:
    existing_lines = [
        f"- {w.get('vol')}: {w.get('title')} ({w.get('location')}) [id={w.get('id')}]"
        for w in existing
    ]
    for pr_line in open_prs:
        existing_lines.append(f"- [OPEN REVIEW PR] {pr_line}")
    existing_summary = "\n".join(existing_lines) or "(none)"

    if idea_title.strip():
        mode_instruction = (
            f"USER-REQUESTED THEME (highest priority):\n"
            f"- Landmark / Theme: {idea_title.strip()}\n"
            f"- Extra notes: {idea_body.strip() or '(none)'}\n"
            f"Use Google Search to verify authentic geography, architecture, and iconic viewpoint details for this landmark."
        )
    else:
        mode_instruction = (
            f"AUTO-DISCOVERY MODE (current date: {month_str}):\n"
            f"Use Google Search to discover ONE breathtaking, real-world iconic natural or architectural landscape "
            f"that fits the current season ({month_str}), looks extraordinary as a MacBook 4K eye-friendly desktop wallpaper, "
            f"and showcases dramatic 5-stage daylight-to-midnight lighting transitions.\n"
            f"STRICTLY AVOID duplicating any existing landmark or repeating the exact same sub-region from the list below."
        )

    return f"""You are the creative director for 4KBZ (4KBZ壁纸研究所), a macOS 4K dynamic wallpaper studio.
Design a 5-stage (Dawn -> Midday -> Sunset -> Blue Hour -> Midnight) photorealistic desktop wallpaper pack.

{mode_instruction}

EXISTING CATALOG (DO NOT DUPLICATE):
{existing_summary}

AESTHETIC & ANTI-AI-LOOK PHOTOGRAPHY REQUIREMENTS (CRITICAL):
1. Authentic Documentary Medium-Format Realism: Every prompt MUST read like a real, unedited field photograph captured on a Hasselblad X2D 100C or Phase One medium-format camera (24mm–35mm lens, f/8, natural raw color science).
2. STRICTLY FORBIDDEN AI-SLOP WORDS (NEVER USE): "photorealistic", "hyperrealistic", "ultra-crisp", "ultra-detailed", "breathtaking", "stunning", "luminous", "vibrant", "vivid", "magical", "crystal-clear", "emerald", "sapphire", "jewel-toned", "cinematic masterpiece". These words trigger glossy CG/plastic rendering!
3. Natural Restraint & Imperfection:
   - Use muted, honest, natural colors (e.g. "muted blue-green mineral water", "subdued autumn ochre and olive pine", "pale overcast-softened sky") instead of stacking jewel-toned color adjectives.
   - Always include real optical cues: subtle atmospheric haze softening distant mountains/horizons, honest dark shadows (no lifted HDR shadows), slight organic imperfection in rocks/shoreline/foliage, subtle natural fine grain, and realistic non-glowing water surfaces.
   - Composition: Wide 16:9 landscape photography, generous calm sky/water negative space for macOS desktop icons, eye-friendly low-to-moderate contrast, NO people/tourists, NO text/watermarks.
4. Stage 2 (Midday, 12:00) is the BASE REFERENCE FRAME. Make it look like an authentic, calm National Geographic / Magnum documentary landscape photograph, grounded in real-world geography.
5. Stages 1, 3, 4, 5 (`dawn`, `sunset`, `bluehour`, `midnight`) will be generated using Stage 2 as a reference image. Keep camera angle, horizon, and landmark silhouettes 100% locked while changing sky, cloud formations, shadows, and lighting naturally (avoid neon sunsets or overly bright glowing artificial lights; keep midnight stars subtle and realistic like a real long-exposure RAW photo).
6. Return ONLY a single valid JSON object (no commentary outside JSON) with this exact bilingual (Chinese + English) schema:
{{
  "slug": "short_english_snake_case_slug",
  "title": "简短中文标题（4-8字，如：劳特布龙嫩瀑布谷）",
  "title_en": "Concise natural English title (2-5 words, e.g., Lauterbrunnen Valley)",
  "location": "国家 · 具体地名（如：瑞士 · 伯尔尼高地）",
  "location_en": "Country · Specific Region (e.g., Switzerland · Bernese Oberland)",
  "subtitle": "一句话中文副标题（15-24字，如：5 时段峡谷光影流转 · 从晨雾瀑布到午夜星河）",
  "subtitle_en": "Concise English subtitle (8-14 words, e.g., 5 solar stages · From valley morning mist to starry midnight)",
  "strip_title": "全天 5 时段光影流转标题（10-16字）",
  "hero_index": 4,
  "stages": [
    {{
      "slug": "dawn",
      "time": "06:30",
      "label": "4字中文时段名",
      "label_en": "2-3 word English stage name (e.g., Misty Dawn)",
      "desc": "12-18字中文光影描述（用 · 分隔两短句）",
      "desc_en": "Concise English lighting caption (6-12 words, separated by ·)",
      "prompt": "Detailed English prompt for 06:30 dawn stage (reference-locked to midday)"
    }},
    {{
      "slug": "midday",
      "time": "12:00",
      "label": "4字中文时段名",
      "label_en": "2-3 word English stage name (e.g., Crisp Midday)",
      "desc": "12-18字中文光影描述",
      "desc_en": "Concise English lighting caption (6-12 words)",
      "prompt": "Detailed English prompt for 12:00 midday BASE REFERENCE FRAME (16:9 widescreen, eye-friendly natural lighting)"
    }},
    {{
      "slug": "sunset",
      "time": "18:30",
      "label": "4字中文时段名",
      "label_en": "2-3 word English stage name (e.g., Golden Sunset)",
      "desc": "12-18字中文光影描述",
      "desc_en": "Concise English lighting caption (6-12 words)",
      "prompt": "Detailed English prompt for 18:30 golden sunset stage (reference-locked to midday)"
    }},
    {{
      "slug": "bluehour",
      "time": "20:30",
      "label": "4字中文时段名",
      "label_en": "2-3 word English stage name (e.g., Blue Hour)",
      "desc": "12-18字中文光影描述",
      "desc_en": "Concise English lighting caption (6-12 words)",
      "prompt": "Detailed English prompt for 20:30 twilight blue hour stage (reference-locked to midday)"
    }},
    {{
      "slug": "midnight",
      "time": "00:00",
      "label": "4字中文时段名",
      "label_en": "2-3 word English stage name (e.g., Starry Midnight)",
      "desc": "12-18字中文光影描述",
      "desc_en": "Concise English lighting caption (6-12 words)",
      "prompt": "Detailed English prompt for 00:00 quiet midnight starry night stage (reference-locked to midday)"
    }}
  ]
}}
"""


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--idea-title", default="", help="Optional landmark/theme from manual input or Issue")
    parser.add_argument("--idea-body", default="", help="Optional notes from Issue body")
    parser.add_argument("--vol", type=int, default=None, help="Optional explicit volume number")
    parser.add_argument("--model", default="gemini-4-hydrogen", help="Gemini text model for planning")
    parser.add_argument("--out", required=True, help="Output path for theme_plan.json")
    args = parser.parse_args()

    existing = fetch_existing_catalog()
    open_prs = fetch_open_review_prs()
    now_cn = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=8)))
    month_str = now_cn.strftime("%Y-%m")

    prompt = build_planning_prompt(existing, open_prs, args.idea_title, args.idea_body, month_str)
    label_hint = f"Vol.{args.vol:02d}" if args.vol else "DRAFT (Vol assigned on merge)"
    print(f"[INFO] Planning {label_hint} using {args.model} (idea={args.idea_title or 'AUTO'})...")
    raw_text = call_gemini_text(prompt, model=args.model)
    plan = extract_json_object(raw_text)

    slug = sanitize_slug(plan.get("slug", "scenic"))
    if args.vol:
        vol_num = args.vol
        vol_str = f"Vol.{vol_num:02d}"
        item_id = f"vol{vol_num:02d}_{slug}"
    else:
        # Defer Vol.XX assignment until PR merge so out-of-order merges or closed drafts never skip numbers
        vol_num = None
        vol_str = "DRAFT"
        item_id = f"draft_{slug}"
    pascal = to_pascal_case(slug)
    heic_name = f"{pascal}_5Stage_4K.heic"

    stages_in = plan.get("stages", [])
    if len(stages_in) != 5:
        raise ValueError(f"Expected 5 stages from planner, got {len(stages_in)}")

    normalized_stages = []
    for idx, (filename, expected_slug, default_time) in enumerate(STAGE_META):
        st = stages_in[idx]
        stage_obj = {
            "index": idx,
            "stage_number": idx + 1,
            "filename": filename,
            "slug": expected_slug,
            "time": st.get("time") or default_time,
            "label": st["label"],
            "desc": st["desc"],
            "prompt": st["prompt"],
        }
        if st.get("label_en"):
            stage_obj["label_en"] = str(st["label_en"]).strip()
        if st.get("desc_en"):
            stage_obj["desc_en"] = str(st["desc_en"]).strip()
        normalized_stages.append(stage_obj)

    hero_idx = int(plan.get("hero_index", 4))
    hero_idx = max(0, min(4, hero_idx))

    fallback_title_en = " ".join(p.capitalize() for p in slug.split("_") if p) or "Scenic Landscape"
    final_plan = {
        "vol_num": vol_num,
        "vol": vol_str,
        "id": item_id,
        "slug": slug,
        "folder_name": pascal,
        "heic_name": heic_name,
        "title": plan["title"],
        "title_en": str(plan.get("title_en") or fallback_title_en).strip(),
        "location": plan["location"],
        "location_en": str(plan.get("location_en") or "").strip(),
        "subtitle": plan["subtitle"],
        "subtitle_en": str(plan.get("subtitle_en") or "").strip(),
        "strip_title": plan.get("strip_title", f"全天 5 时段{plan['title']}光影流转"),
        "hero_index": hero_idx,
        "created_at": now_cn.isoformat(timespec="seconds"),
        "source_idea": args.idea_title.strip() or "auto_seasonal_discovery",
        "stages": normalized_stages,
    }

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(final_plan, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"[OK] Planned {vol_str} {final_plan['title']} ({final_plan['location']}) -> {out_path}")


if __name__ == "__main__":
    main()
