#!/usr/bin/env python3
"""
Generate 5-stage native 4K (5504x3072) wallpaper frames using gemini-nano-banana-2.1,
lock camera angle to the midday reference frame, and render review collage + previews.
"""

import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

CAMERA_LOCK_PREFIX = (
    "CRITICAL CAMERA LOCK: Keep the EXACT same camera position, focal length, horizon line, "
    "terrain contours, water shoreline, and architectural/landmark silhouettes pixel-aligned with "
    "the provided reference photograph. Do NOT zoom, crop, pan, tilt, or shift any landmark. "
    "Redraw the sky, clouds, atmospheric haze, shadows, reflections, and lighting naturally for "
    "the target time of day. Maintain authentic unedited medium-format documentary film photography "
    "realism: muted honest colors, natural atmospheric depth, realistic dark shadows without HDR lift, "
    "subtle natural grain, no glossy CG rendering, no glowing water, no text or watermarks.\n\n"
)


def run_image_gen(prompt: str, out_path: Path, ref_path: Path | None = None, model: str = "gemini-nano-banana-2.1"):
    out_path.parent.mkdir(parents=True, exist_ok=True)
    body = {
        "response_format": {"mime_type": "image/jpeg"},
        "tools": [{"type": "google_search"}],
    }
    cmd = [
        "gemini-api",
        "image",
        prompt,
        "-m",
        model,
        "--aspect-ratio",
        "16:9",
        "--image-size",
        "4K",
        "--body",
        json.dumps(body),
        "--out",
        str(out_path),
        "-o",
        "json",
    ]
    if ref_path is not None:
        cmd.extend(["-i", str(ref_path)])

    last_err = None
    for attempt in range(1, 4):
        try:
            print(f"[GEN] {out_path.name} (attempt {attempt}/3, ref={ref_path.name if ref_path else 'none'})...")
            res = subprocess.run(cmd, capture_output=True, text=True, check=True)
            info = json.loads(res.stdout)
            actual_path = Path(info["path"])
            if actual_path != out_path and actual_path.exists():
                actual_path.replace(out_path)
            with Image.open(out_path) as im:
                w, h = im.size
            print(f"[OK]  {out_path.name}: {w}x{h} ({out_path.stat().st_size / 1024 / 1024:.2f} MB)")
            return
        except Exception as exc:
            last_err = exc
            stderr = getattr(exc, "stderr", "")
            print(f"[WARN] Attempt {attempt} failed for {out_path.name}: {exc}\n{stderr}", file=sys.stderr)
            if attempt < 3:
                time.sleep(8 * attempt)
    raise RuntimeError(f"Failed to generate {out_path.name} after 3 attempts: {last_err}")


def resize_jpg(src: Path, dst: Path, max_dim: int, quality: int):
    dst.parent.mkdir(parents=True, exist_ok=True)
    with Image.open(src) as im:
        im = im.convert("RGB")
        im.thumbnail((max_dim, max_dim), Image.Resampling.LANCZOS)
        im.save(dst, format="JPEG", quality=quality, optimize=True)


def load_font(size: int):
    candidates = [
        "/System/Library/Fonts/PingFang.ttc",
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/truetype/noto/NotoSansCJK-Bold.ttc",
        "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    ]
    for fp in candidates:
        if Path(fp).exists():
            try:
                return ImageFont.truetype(fp, size)
            except Exception:
                continue
    return ImageFont.load_default()


def build_review_grid(plan: dict, frames_dir: Path, out_grid: Path):
    """Build a crisp 5-stage vertical review strip for fast mobile/desktop approval."""
    tile_w = 1280
    tile_h = 720
    pad = 24
    header_h = 88
    label_h = 44

    total_w = tile_w + pad * 2
    total_h = header_h + 5 * (tile_h + label_h + pad) + pad

    canvas = Image.new("RGB", (total_w, total_h), (16, 18, 22))
    draw = ImageDraw.Draw(canvas)
    title_font = load_font(34)
    sub_font = load_font(22)
    label_font = load_font(24)

    vol_label = "4KBZ" if plan.get("vol") == "DRAFT" else plan["vol"]
    header_title = f"{vol_label}  {plan['title']}  ({plan['location']})"
    draw.text((pad, 18), header_title, fill=(245, 247, 250), font=title_font)
    draw.text((pad, 58), plan.get("subtitle", ""), fill=(165, 175, 190), font=sub_font)

    y = header_h
    for st in plan["stages"]:
        fpath = frames_dir / st["filename"]
        idx = st["stage_number"]
        tag = f"#{idx}  {st['time']}  {st['label']}  —  {st['desc']}"
        if st["index"] == plan.get("hero_index", 4):
            tag += "  [HERO]"
        draw.text((pad, y + 8), tag, fill=(225, 232, 242), font=label_font)
        y += label_h

        if fpath.exists():
            with Image.open(fpath) as im:
                im = im.convert("RGB").resize((tile_w, tile_h), Image.Resampling.LANCZOS)
                canvas.paste(im, (pad, y))
        else:
            draw.rectangle([pad, y, pad + tile_w, y + tile_h], fill=(40, 42, 48))
            draw.text((pad + 40, y + 340), f"Missing {st['filename']}", fill=(255, 120, 120), font=title_font)
        y += tile_h + pad

    out_grid.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(out_grid, format="JPEG", quality=88, optimize=True)
    print(f"[OK]  Review grid -> {out_grid} ({out_grid.stat().st_size / 1024:.0f} KB)")




def add_preview_watermark(im: Image.Image, text: str = "4KBZ · PREVIEW") -> Image.Image:
    """Apply subtle diagonal anti-theft watermark ONLY to public-PR preview copies."""
    base = im.convert("RGBA")
    overlay = Image.new("RGBA", base.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    w, h = base.size
    font = load_font(max(24, w // 26))
    step_x = max(280, w // 3)
    step_y = max(180, h // 4)
    for y in range(-h // 2, h * 2, step_y):
        for x in range(-w // 2, w * 2, step_x):
            draw.text((x, y), text, fill=(255, 255, 255, 58), font=font)
    overlay = overlay.rotate(24, resample=Image.Resampling.BICUBIC, expand=False)
    return Image.alpha_composite(base, overlay).convert("RGB")


def build_pr_watermarked_previews(plan: dict, frames_dir: Path, out_dir: Path):
    """Build 1280px watermarked PR-only previews so public GitHub PRs never expose clean usable wallpapers."""
    pr_dir = out_dir / "pr_previews"
    pr_dir.mkdir(parents=True, exist_ok=True)
    for st in plan["stages"]:
        src = frames_dir / st["filename"]
        if src.exists():
            with Image.open(src) as im:
                im = im.convert("RGB")
                im.thumbnail((1280, 1280), Image.Resampling.LANCZOS)
                wm = add_preview_watermark(im)
                wm.save(pr_dir / f"preview_{st['stage_number']}.jpg", format="JPEG", quality=82, optimize=True)
    grid_src = out_dir / "review_grid.jpg"
    if grid_src.exists():
        with Image.open(grid_src) as im:
            wm = add_preview_watermark(im.convert("RGB"))
            wm.save(pr_dir / "review_grid.jpg", format="JPEG", quality=82, optimize=True)


def build_web_previews(plan: dict, frames_dir: Path, out_dir: Path):
    for st in plan["stages"]:
        src = frames_dir / st["filename"]
        if src.exists():
            dst = out_dir / f"preview_{st['stage_number']}.jpg"
            resize_jpg(src, dst, max_dim=2560, quality=88)

    hero_idx = int(plan.get("hero_index", 4))
    hero_stage = plan["stages"][min(hero_idx, len(plan["stages"]) - 1)]
    hero_src = frames_dir / hero_stage["filename"]
    if hero_src.exists():
        resize_jpg(hero_src, out_dir / "thumb.jpg", max_dim=1200, quality=85)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--plan", required=True, help="Path to theme_plan.json")
    parser.add_argument("--out-dir", required=True, help="Working directory for frames & previews")
    parser.add_argument("--regen-stage", type=int, default=None, help="Regenerate only stage 1..5")
    parser.add_argument("--regen-stages", default="", help="Comma-separated stages (e.g. '3,5') or 'all'")
    parser.add_argument("--note", default="", help="Optional revision feedback for --regen-stage")
    parser.add_argument("--model", default="gemini-nano-banana-2.1", help="Image generation model")
    args = parser.parse_args()

    plan = json.loads(Path(args.plan).read_text(encoding="utf-8"))
    out_dir = Path(args.out_dir)
    frames_dir = out_dir / "frames"
    frames_dir.mkdir(parents=True, exist_ok=True)

    midday_stage = plan["stages"][1]  # stage_number == 2
    midday_path = frames_dir / midday_stage["filename"]

    regen_list: list[int] = []
    if args.regen_stages.strip().lower() == "all":
        regen_list = []  # empty means full regeneration below
    elif args.regen_stages.strip():
        regen_list = [int(x.strip()) for x in args.regen_stages.split(",") if x.strip()]
    elif args.regen_stage is not None:
        regen_list = [args.regen_stage]

    if regen_list:
        for s_num in regen_list:
            if not 1 <= s_num <= 5:
                raise ValueError(f"Invalid stage number: {s_num}")
        # Always generate stage 2 first if it's included in regen_list
        ordered = ([2] if 2 in regen_list else []) + [s for s in regen_list if s != 2]
        for s_num in ordered:
            st = plan["stages"][s_num - 1]
            prompt = st["prompt"]
            if args.note.strip():
                prompt += f"\n\nUSER REVISION REQUEST: {args.note.strip()}"
            if s_num == 2:
                # For partial regen of stage #2, lock camera to an untouched sibling frame (e.g. #1 dawn or #3 sunset)
                # so stage #2 stays pixel-aligned with the rest of the set instead of drifting to a new angle!
                sibling_ref = None
                for cand in (1, 3, 4, 5):
                    if cand not in regen_list:
                        cand_path = frames_dir / plan["stages"][cand - 1]["filename"]
                        if cand_path.exists():
                            sibling_ref = cand_path
                            break
                if sibling_ref is not None:
                    run_image_gen(
                        CAMERA_LOCK_PREFIX + prompt,
                        midday_path,
                        ref_path=sibling_ref,
                        model=args.model,
                    )
                else:
                    run_image_gen(prompt, midday_path, ref_path=None, model=args.model)
            else:
                if not midday_path.exists():
                    raise FileNotFoundError(f"Midday reference frame missing: {midday_path}")
                run_image_gen(
                    CAMERA_LOCK_PREFIX + prompt,
                    frames_dir / st["filename"],
                    ref_path=midday_path,
                    model=args.model,
                )
    else:
        # 1. Generate midday base reference frame first
        run_image_gen(midday_stage["prompt"], midday_path, ref_path=None, model=args.model)
        # 2. Generate the remaining 4 camera-locked stages
        for st in plan["stages"]:
            if st["stage_number"] == 2:
                continue
            run_image_gen(
                CAMERA_LOCK_PREFIX + st["prompt"],
                frames_dir / st["filename"],
                ref_path=midday_path,
                model=args.model,
            )

    build_web_previews(plan, frames_dir, out_dir)
    build_review_grid(plan, frames_dir, out_dir / "review_grid.jpg")
    build_pr_watermarked_previews(plan, frames_dir, out_dir)


if __name__ == "__main__":
    main()
