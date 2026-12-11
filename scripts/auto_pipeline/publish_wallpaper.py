#!/usr/bin/env python3
"""
Two-mode publisher for the 4KBZ PR-based wallpaper pipeline:
- `--mode prepare`: Update lightweight repo metadata (`configs/<id>.json`,
  `app/scripts/publish_catalog.py`, `GEMINI.md`) inside the PR branch before review.
- `--mode publish`: Triggered after PR merge — download staged assets from CloudBase
  `4kbz/_staging/<id>/`, deploy `4kbz/wallpapers/<id>` and `4kbz/catalog.json` to CloudBase,
  and output updated `catalog.json` for syncing to `4KBZ/4kbz.github.io`.
"""

import argparse
import datetime
import hashlib
import hmac
import json
import os
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CLOUDBASE_BASE = os.environ.get("CLOUDBASE_BASE", "").rstrip("/") + "/"
CLOUDBASE_ENV = os.environ.get("TCB_ENV_ID", "")


def download_file(url: str, dst: Path):
    dst.parent.mkdir(parents=True, exist_ok=True)
    # Use curl with retries to survive transient cross-region CDN hiccups
    subprocess.run(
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
            "-o",
            str(dst),
            url,
        ],
        check=True,
    )


def fetch_live_catalog() -> dict:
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
            f"{CLOUDBASE_BASE}catalog.json",
        ],
        text=True,
        timeout=90,
    )
    return json.loads(raw)


def parse_hour(time_str: str) -> float:
    hh, mm = time_str.split(":")
    return int(hh) + int(mm) / 60.0


def write_vol_config(plan: dict):
    cfg_path = ROOT / "configs" / f"{plan['id']}.json"
    stages = []
    for st in plan["stages"]:
        stages.append(
            {
                "slug": st["slug"],
                "time": st["time"],
                "label": st["label"],
                "desc": st["desc"],
                "path": f"frames/{st['filename']}",
            }
        )
    cfg = {
        "vol": plan["vol"],
        "kicker": "MACBOOK 4K DYNAMIC WALLPAPER",
        "title": plan["title"],
        "subtitle": plan["subtitle"],
        "strip_title": plan.get("strip_title", f"全天 5 时段{plan['title']}光影流转"),
        "hero_index": plan["hero_index"],
        "out_dir": f"posts/{plan['id']}",
        "stages": stages,
    }
    cfg_path.parent.mkdir(parents=True, exist_ok=True)
    cfg_path.write_text(json.dumps(cfg, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"[OK] Wrote {cfg_path}")


def update_publish_catalog_def(plan: dict):
    script_path = ROOT / "app" / "scripts" / "publish_catalog.py"
    if not script_path.exists():
        return
    txt = script_path.read_text(encoding="utf-8")
    if f'"{plan["id"]}"' in txt:
        print(f"[INFO] {plan['id']} already in publish_catalog.py CATALOG_DEF")
        return
    new_line = (
        f'    ("{plan["id"]}", "{plan["vol"]}", "{plan["title"]}", "{plan["location"]}", '
        f'"{plan["folder_name"]}", "{plan["heic_name"]}", {plan["hero_index"]}, "{plan["id"]}.json"),\n'
    )
    marker = "\n]\n\n\ndef resize_jpg"
    if marker not in txt:
        print("[WARN] Could not locate CATALOG_DEF closing bracket in publish_catalog.py")
        return
    txt = txt.replace(marker, "\n" + new_line + "]\n\n\ndef resize_jpg", 1)
    script_path.write_text(txt, encoding="utf-8")
    print(f"[OK] Registered {plan['id']} in publish_catalog.py")


def update_gemini_md(plan: dict, total_count: int):
    md_path = ROOT / "GEMINI.md"
    if not md_path.exists():
        return
    txt = md_path.read_text(encoding="utf-8")
    if f"| {plan['vol']} |" in txt or f"| **{plan['vol']}** |" in txt:
        print(f"[INFO] {plan['vol']} already in GEMINI.md")
        return
    new_row = (
        f"| {plan['vol']} | {plan['title']} | `wallpapers/{plan['id']}` "
        f"| ✅ 已上架 4KBZ 云端 · 待制作小红书 |\n"
    )
    anchor = "\n### 3 时段动态壁纸"
    if anchor in txt:
        txt = txt.replace(anchor, new_row + anchor, 1)
        txt = re.sub(r"## 3\. \d+ 套 4K 动态壁纸库存", f"## 3. {total_count} 套 4K 动态壁纸库存", txt, count=1)
        # Keep the 5-stage section count accurate too
        sec_m = re.search(r"### 5 时段动态壁纸（\d+ 套(.*?)### 3 时段动态壁纸", txt, flags=re.DOTALL)
        if sec_m:
            five_stage_rows = re.findall(r"^\| (?:\*\*)?Vol\.\d+(?:\*\*)? \|", sec_m.group(1), flags=re.MULTILINE)
            if five_stage_rows:
                txt = re.sub(
                    r"### 5 时段动态壁纸（\d+ 套",
                    f"### 5 时段动态壁纸（{len(five_stage_rows)} 套",
                    txt,
                    count=1,
                )
        md_path.write_text(txt, encoding="utf-8")
        print(f"[OK] Updated GEMINI.md with {plan['vol']} {plan['title']}")


def run_prepare(plan_path: Path):
    """Only write the wallpaper's own unique configs/<id>.json so concurrent PRs NEVER conflict."""
    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    write_vol_config(plan)


def next_vol_from_catalog(wallpapers: list[dict]) -> int:
    """Allocate the smallest unused Vol number (>= 21), avoiding both published items and legacy open Vol.XX PRs."""
    used: set[int] = set()
    for item in wallpapers:
        m = re.search(r"(\d+)", str(item.get("vol", "")))
        if m:
            used.add(int(m.group(1)))

    # Also reserve explicit Vol.XX numbers still open on legacy pre-DRAFT PRs so they never collide if merged later
    repo = os.environ.get("GITHUB_REPOSITORY", "").strip()
    if repo:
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
                    "title",
                    "--limit",
                    "50",
                ],
                text=True,
                stderr=subprocess.DEVNULL,
                timeout=30,
            )
            for pr in json.loads(out):
                m = re.search(r"Vol\.(\d+)", pr.get("title", ""), flags=re.IGNORECASE)
                if m:
                    used.add(int(m.group(1)))
        except Exception:
            pass

    candidate = 21
    while candidate in used:
        candidate += 1
    return candidate


def run_publish(item_id: str, work_dir: Path, out_catalog: Path, dry_run: bool):
    staging_base = f"{CLOUDBASE_BASE}_staging/{item_id}/"
    plan_path = work_dir / "theme_plan.json"
    print(f"[INFO] Downloading staged plan from {staging_base}theme_plan.json ...")
    download_file(f"{staging_base}theme_plan.json", plan_path)
    plan = json.loads(plan_path.read_text(encoding="utf-8"))

    catalog = fetch_live_catalog()
    wallpapers = catalog.get("wallpapers", [])

    # Dynamically assign sequential Vol.XX at publish time for draft_* PRs
    draft_cfg = ROOT / "configs" / f"{item_id}.json"
    if plan.get("vol") == "DRAFT" or str(plan.get("id", "")).startswith("draft_"):
        # If this slug was already published earlier (re-publish), reuse its Vol; else allocate next sequential Vol
        existing_match = next(
            (w for w in wallpapers if w.get("heicFileName") == plan.get("heic_name")),
            None,
        )
        if existing_match:
            m = re.search(r"(\d+)", str(existing_match.get("vol", "")))
            vol_num = int(m.group(1)) if m else next_vol_from_catalog(wallpapers)
        else:
            vol_num = next_vol_from_catalog(wallpapers)
        plan["vol_num"] = vol_num
        plan["vol"] = f"Vol.{vol_num:02d}"
        plan["id"] = f"vol{vol_num:02d}_{plan['slug']}"
        print(f"[INFO] Dynamically assigned {plan['vol']} -> {plan['id']} on merge")
        if draft_cfg.exists() and draft_cfg.name.startswith("draft_"):
            draft_cfg.unlink()

    final_id = plan["id"]
    wp_dir = work_dir / "wallpapers" / final_id
    wp_dir.mkdir(parents=True, exist_ok=True)

    heic_name = plan["heic_name"]
    files_to_fetch = ["thumb.jpg", heic_name] + [f"preview_{i}.jpg" for i in range(1, 6)]
    for fname in files_to_fetch:
        print(f"[INFO] Downloading {fname} ...")
        download_file(f"{staging_base}{fname}", wp_dir / fname)

    heic_size = (wp_dir / heic_name).stat().st_size

    stages = []
    for st in plan["stages"]:
        st_entry = {
            "index": st["index"],
            "time": st["time"],
            "hour": parse_hour(st["time"]),
            "label": st["label"],
            "desc": st["desc"],
            "previewURL": f"wallpapers/{plan['id']}/preview_{st['stage_number']}.jpg?v=2560",
        }
        if st.get("label_en"):
            st_entry["labelEn"] = st["label_en"]
        if st.get("desc_en"):
            st_entry["descEn"] = st["desc_en"]
        stages.append(st_entry)

    entry = {
        "id": plan["id"],
        "vol": plan["vol"],
        "title": plan["title"],
        "subtitle": plan["subtitle"],
        "location": plan["location"],
        "heroIndex": plan["hero_index"],
        "stageCount": len(stages),
        "fileSizeBytes": heic_size,
        "heicFileName": heic_name,
        "thumbURL": f"wallpapers/{plan['id']}/thumb.jpg?v=1200",
        "heicURL": f"wallpapers/{plan['id']}/{heic_name}",
        "stages": stages,
    }
    if plan.get("title_en"):
        entry["titleEn"] = plan["title_en"]
    if plan.get("subtitle_en"):
        entry["subtitleEn"] = plan["subtitle_en"]
    if plan.get("location_en"):
        entry["locationEn"] = plan["location_en"]

    replaced = False
    for idx, existing in enumerate(wallpapers):
        if existing.get("id") == plan["id"]:
            wallpapers[idx] = entry
            replaced = True
            break
    if not replaced:
        wallpapers.append(entry)

    catalog["wallpapers"] = wallpapers
    catalog["baseURL"] = CLOUDBASE_BASE
    catalog["updatedAt"] = datetime.datetime.now(
        datetime.timezone(datetime.timedelta(hours=8))
    ).isoformat(timespec="seconds")

    out_catalog.parent.mkdir(parents=True, exist_ok=True)
    out_catalog.write_text(json.dumps(catalog, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    # Keep direct static CDN heicURL in client catalog_v2 (zero SCF signing RTT);
    # keep stripping heicURL & heicFileName from public web catalog_web.json.
    client_v2_wps = [
        {k: v for k, v in wp.items() if k != "heicFileName"}
        for wp in wallpapers
    ]
    stripped_wps = [
        {k: v for k, v in wp.items() if k not in ("heicURL", "heicFileName")}
        for wp in wallpapers
    ]
    out_catalog_v2 = out_catalog.parent / "catalog_v2.json"
    catalog_v2 = {
        **catalog,
        "version": 2,
        "downloadEndpoint": "https://cloudbase-sh-d1gv5ic4p909e0a3c.service.tcloudbase.com/4kbz-api/wallpaper-url",
        "wallpapers": client_v2_wps,
    }
    out_catalog_v2.write_text(json.dumps(catalog_v2, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    out_catalog_web = out_catalog.parent / "catalog_web.json"
    catalog_web = {
        **catalog,
        "wallpapers": stripped_wps,
    }
    out_catalog_web.write_text(json.dumps(catalog_web, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"[OK] Updated catalog.json, catalog_v2.json, catalog_web.json ({len(wallpapers)} wallpapers)")

    if not dry_run:
        # Strictly deploy under 4kbz/ sub-path — NEVER touch root /
        subprocess.run(
            ["tcb", "hosting", "deploy", str(wp_dir), f"4kbz/wallpapers/{plan['id']}", "-e", CLOUDBASE_ENV],
            check=True,
        )
        heic_local = wp_dir / heic_name
        if heic_local.exists():
            subprocess.run(
                [
                    "tcb", "storage", "objects", "upload",
                    str(heic_local), f"heic/{plan['id']}.heic",
                    "-b", "fourkbz-vault",
                    "-e", CLOUDBASE_ENV,
                    "--upsert",
                ],
                check=True,
            )
            print(f"[OK] Uploaded private HEIC -> fourkbz-vault/heic/{plan['id']}.heic")
        subprocess.run(
            ["tcb", "hosting", "deploy", str(out_catalog), "4kbz/catalog.json", "-e", CLOUDBASE_ENV],
            check=True,
        )
        subprocess.run(
            ["tcb", "hosting", "deploy", str(out_catalog_v2), "4kbz/catalog_v2.json", "-e", CLOUDBASE_ENV],
            check=True,
        )
        print(f"[OK] Deployed 4kbz/wallpapers/{plan['id']}, catalog.json, and catalog_v2.json to CloudBase")

    write_vol_config(plan)
    update_publish_catalog_def(plan)
    update_gemini_md(plan, len(wallpapers))

    summary = {
        "id": plan["id"],
        "vol": plan["vol"],
        "title": plan["title"],
        "location": plan["location"],
        "total_wallpapers": len(wallpapers),
        "heic_mb": round(heic_size / 1024 / 1024, 2),
    }
    (work_dir / "publish_summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", choices=["prepare", "publish"], required=True)
    parser.add_argument("--plan", help="Path to theme_plan.json (required for --mode prepare)")
    parser.add_argument("--item-id", help="Wallpaper id (required for --mode publish)")
    parser.add_argument("--work-dir", help="Temporary work directory (required for --mode publish)")
    parser.add_argument("--out-catalog", help="Path to write updated catalog.json (required for --mode publish)")
    parser.add_argument("--dry-run", action="store_true", help="Skip actual CloudBase deploy")
    args = parser.parse_args()

    if args.mode == "prepare":
        if not args.plan:
            raise ValueError("--plan is required for --mode prepare")
        run_prepare(Path(args.plan))
    else:
        if not (args.item_id and args.work_dir and args.out_catalog):
            raise ValueError("--item-id, --work-dir, and --out-catalog are required for --mode publish")
        run_publish(args.item_id, Path(args.work_dir), Path(args.out_catalog), args.dry_run)


if __name__ == "__main__":
    main()
