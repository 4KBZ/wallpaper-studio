#!/usr/bin/env python3
"""
Analyze multi-turn natural-language feedback on a 4KBZ wallpaper review PR
using Gemini 4, and output a structured routing decision + updated theme_plan.json.

Actions:
- regen_all: Regenerate midday base frame + all 4 camera-locked stages (composition/angle/overall change)
- regen_stages: Regenerate only specific stage(s) 1..5 (localized lighting/color/detail tweaks)
- update_metadata: Update title/subtitle/location/hero_index/stage descriptions only (no image gen)
- reply_only: Pure question/discussion or "wait, I'm still typing" (no regen, no commit)
"""

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path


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
        "-o",
        "json",
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, check=True)
    payload = json.loads(res.stdout)
    chunks = []
    for step in payload.get("steps", []):
        if step.get("type") == "model_output":
            for c in step.get("content", []):
                if c.get("type") == "text" and c.get("text"):
                    chunks.append(c["text"])
    if not chunks and isinstance(payload.get("text"), str):
        chunks.append(payload["text"])
    if not chunks:
        raise RuntimeError(f"Empty model output: {res.stdout[:400]}")
    return "\n".join(chunks)


ALLOWED_COMMENT_AUTHORS = {"shijiatongxue", "github-actions", "github-actions[bot]"}


def format_comments(comments: list[dict]) -> str:
    lines = []
    for c in comments[-30:]:
        author = (c.get("author") or {}).get("login") or "unknown"
        if author not in ALLOWED_COMMENT_AUTHORS:
            continue
        body = (c.get("body") or "").strip()
        # Trim huge image markdown from bot comments to keep context crisp
        body = re.sub(r"!\[[^\]]*\]\([^\)]+\)", "[preview image]", body)
        lines.append(f"[{author}]: {body}")
    return "\n\n".join(lines) or "(no comments)"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--plan", required=True, help="Current theme_plan.json")
    parser.add_argument("--pr-json", required=True, help="JSON from `gh pr view --json title,body,comments`")
    parser.add_argument("--out-decision", required=True, help="Output decision.json")
    parser.add_argument("--out-plan", required=True, help="Output updated theme_plan.json")
    parser.add_argument("--model", default="gemini-4-hydrogen")
    args = parser.parse_args()

    plan = json.loads(Path(args.plan).read_text(encoding="utf-8"))
    pr_data = json.loads(Path(args.pr_json).read_text(encoding="utf-8"))
    comments = pr_data.get("comments", [])
    history_text = format_comments(comments)

    prompt = f"""You are the 4KBZ macOS 4K dynamic wallpaper review assistant.
The repository owner is reviewing a 5-stage wallpaper PR and has left natural-language comments.
Read the CURRENT theme_plan.json and the FULL comment history below, focusing on the owner's latest unaddressed feedback (while preserving all earlier requirements a, b, c that still apply!).

CURRENT theme_plan.json:
{json.dumps(plan, ensure_ascii=False, indent=2)}

PR DISCUSSION HISTORY (oldest -> newest):
{history_text}

DECISION RULES:
1. Choose ONE action:
   - "regen_all": The owner wants to change camera angle, framing, composition, landmark/season, or overall style across all 5 stages (or wants to change stage #2 midday base frame in a way that affects camera/layout).
   - "regen_stages": The owner wants to fix or tweak 1 to 4 specific stages (e.g., "#4 blue hour too dark", "make #3 sunset warmer and #5 midnight clearer stars") WITHOUT changing the overall camera framing. Set `stages_to_regen` to the exact stage numbers (1..5). Note: if stage 2 is changed structurally, prefer `regen_all`; if only stage 2 lighting/clouds change slightly while keeping geometry, `[2]` is okay.
   - "update_metadata": The owner ONLY wants to change text metadata (Chinese/English title, location, subtitle, stage labels/descriptions, or hero_index 0..4) without regenerating any images.
   - "reply_only": The owner is asking a question, chatting, saying "wait / hold on / let me think", or not requesting any regeneration or metadata edit.
2. When action is `regen_all`, `regen_stages`, or `update_metadata`:
   - Return the FULL `updated_plan` JSON preserving all top-level keys (`vol_num`, `vol`, `id`, `slug`, `folder_name`, `heic_name`, `title`, `title_en`, `location`, `location_en`, `subtitle`, `subtitle_en`, `strip_title`, `hero_index`, `created_at`, `source_idea`, `stages`) and bilingual stage fields (`label`, `label_en`, `desc`, `desc_en`, `prompt`). Keep Chinese and English metadata in sync when updating text!
   - Update the relevant English `prompt` field(s) inside `stages` to faithfully incorporate ALL cumulative user feedback. Keep `id`, `vol`, `vol_num`, `slug`, `folder_name`, `heic_name`, and `filename` UNCHANGED!
   - ANTI-AI-LOOK RULE: When rewriting prompts, ALWAYS write in authentic unedited medium-format documentary photography style (Hasselblad X2D / 28mm f/8, natural atmospheric haze, muted honest colors, realistic shadows, organic imperfect natural textures, subtle film grain). NEVER use AI-slop words like "photorealistic", "ultra-crisp", "luminous", "vibrant", "vivid", "emerald", "sapphire", "crystal-clear", or "breathtaking".
3. Also provide:
   - `ack_zh`: Short Chinese message (1-2 sentences) to post IMMEDIATELY when starting regeneration so the user knows what was understood and which stages are regenerating. Do NOT include any time estimate yourself (the script appends a calibrated ETA automatically based on frame count).
   - `reply_zh`: Short Chinese message to post for `reply_only` or `update_metadata` (or after completion).

Return ONLY a single valid JSON object matching this exact schema:
{{
  "action": "regen_all | regen_stages | update_metadata | reply_only",
  "stages_to_regen": [3, 5],
  "ack_zh": "收到！已综合你的反馈（...），正在重绘 #3、#5 并重新封装 .heic。",
  "reply_zh": "给用户的中文回复",
  "updated_plan": {{ ...full theme_plan.json... }}
}}
"""

    print(f"[INFO] Routing PR review comments with {args.model}...")
    raw = call_gemini_text(prompt, model=args.model)
    decision = extract_json_object(raw)

    action = decision.get("action", "reply_only")
    if action not in {"regen_all", "regen_stages", "update_metadata", "reply_only"}:
        action = "reply_only"

    raw_stages = decision.get("stages_to_regen") or []
    stages = sorted({int(s) for s in raw_stages if str(s).isdigit() and 1 <= int(s) <= 5})
    if action == "regen_stages" and not stages:
        action = "reply_only"
    if action == "regen_all":
        stages = [1, 2, 3, 4, 5]

    updated_plan = decision.get("updated_plan") if isinstance(decision.get("updated_plan"), dict) else plan
    # Lock immutable identifiers so the LLM can never corrupt paths or IDs
    for immutable in ("vol_num", "vol", "id", "slug", "folder_name", "heic_name", "created_at"):
        updated_plan[immutable] = plan[immutable]
    if len(updated_plan.get("stages", [])) != 5:
        updated_plan["stages"] = plan["stages"]
    else:
        for i in range(5):
            for k in ("index", "stage_number", "filename", "slug"):
                updated_plan["stages"][i][k] = plan["stages"][i][k]

    base_ack = (decision.get("ack_zh") or f"收到你的修改意见，正在重新生成（{action}）。").rstrip("。 ")
    eta_text = "预计约 12~18 分钟完成并回帖新预览" if len(stages) >= 3 else "预计约 8~12 分钟完成并回帖新预览"
    out_decision = {
        "action": action,
        "stages_to_regen": stages,
        "stages_csv": "all" if action == "regen_all" else ",".join(str(s) for s in stages),
        "ack_zh": f"{base_ack}（{eta_text}，如遇 GitHub macOS 排队会稍久）。",
        "reply_zh": decision.get("reply_zh") or "收到！",
    }

    Path(args.out_plan).write_text(json.dumps(updated_plan, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    Path(args.out_decision).write_text(json.dumps(out_decision, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"[OK] Decision: action={action}, stages={stages}")


if __name__ == "__main__":
    main()
