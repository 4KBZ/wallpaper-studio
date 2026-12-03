#!/usr/bin/env python3
"""
Lightweight monthly Gemini API credit ledger stored on CloudBase `4kbz/_staging/usage_ledger.json`.
Estimates spent & remaining monthly $100 Google AI Ultra GCP credits based on Nano Banana 2.1
4K image pricing ($0.113/image) + Gemini 4 text planning/routing (~$0.005/call).
"""

import argparse
import datetime
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

CLOUDBASE_BASE = os.environ.get("CLOUDBASE_BASE", "").rstrip("/") + "/"
CLOUDBASE_ENV = os.environ.get("TCB_ENV_ID", "")
LEDGER_REL = "4kbz/_staging/usage_ledger.json"

UNIT_COST_4K = 0.113
UNIT_COST_TEXT = 0.005
MONTHLY_CREDIT_USD = 100.0


def default_ledger() -> dict:
    return {
        "monthly_credit_usd": MONTHLY_CREDIT_USD,
        "unit_cost_4k_usd": UNIT_COST_4K,
        "months": {},
    }


def fetch_ledger() -> tuple[dict, bool]:
    """
    Fetch existing usage ledger from CloudBase with retries.
    Returns (ledger_dict, safe_to_deploy):
    - HTTP 200 with valid JSON -> (parsed, True)
    - HTTP 404 -> first-time initialization -> (default_ledger(), True)
    - Transient network / 5xx / parse error -> (default_ledger(), False) so we NEVER wipe live history.
    """
    url = f"{CLOUDBASE_BASE}_staging/usage_ledger.json"
    with tempfile.NamedTemporaryFile(delete=False) as tf:
        tmp_path = Path(tf.name)
    try:
        res = subprocess.run(
            [
                "curl",
                "-sSL",
                "--retry",
                "4",
                "--retry-delay",
                "2",
                "--retry-all-errors",
                "-A",
                "4KBZ-AutoPipeline/1.0",
                "-o",
                str(tmp_path),
                "-w",
                "%{http_code}",
                url,
            ],
            capture_output=True,
            text=True,
            timeout=60,
        )
        code = (res.stdout or "").strip()
        if code == "200":
            data = json.loads(tmp_path.read_text(encoding="utf-8"))
            if isinstance(data, dict) and isinstance(data.get("months"), dict):
                return data, True
            print(f"[WARN] Remote usage_ledger.json has unexpected structure; skipping deploy.", file=sys.stderr)
            return default_ledger(), False
        if code == "404":
            print("[INFO] Remote usage_ledger.json not found (404); initializing new ledger.")
            return default_ledger(), True
        print(f"[WARN] Failed to fetch usage_ledger.json (HTTP {code or 'ERR'}); skipping deploy to protect history.", file=sys.stderr)
        return default_ledger(), False
    except Exception as exc:
        print(f"[WARN] Exception fetching usage_ledger.json ({exc}); skipping deploy to protect history.", file=sys.stderr)
        return default_ledger(), False
    finally:
        tmp_path.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--item-id", required=True)
    parser.add_argument("--images", type=int, default=5, help="Number of 4K images generated in this run")
    parser.add_argument("--text-calls", type=int, default=1, help="Number of Gemini 4 text calls in this run")
    parser.add_argument("--event-type", default="generate", help="generate | regen")
    parser.add_argument("--out-ledger", required=True, help="Local path to save updated usage_ledger.json")
    parser.add_argument("--out-md", required=True, help="Local path to save single-line Markdown summary")
    parser.add_argument("--deploy", action="store_true", help="Deploy updated ledger to CloudBase")
    args = parser.parse_args()

    now_cn = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=8)))
    month_key = now_cn.strftime("%Y-%m")

    ledger, safe_to_deploy = fetch_ledger()
    months = ledger.setdefault("months", {})
    m = months.setdefault(
        month_key,
        {"images_4k": 0, "text_calls": 0, "estimated_spent_usd": 0.0, "events": []},
    )

    this_cost = round(args.images * UNIT_COST_4K + args.text_calls * UNIT_COST_TEXT, 3)
    m["images_4k"] = int(m.get("images_4k", 0)) + args.images
    m["text_calls"] = int(m.get("text_calls", 0)) + args.text_calls
    m["estimated_spent_usd"] = round(float(m.get("estimated_spent_usd", 0.0)) + this_cost, 3)
    events = m.setdefault("events", [])
    events.append(
        {
            "ts": now_cn.isoformat(timespec="seconds"),
            "item_id": args.item_id,
            "type": args.event_type,
            "images_4k": args.images,
            "cost_usd": this_cost,
        }
    )
    # Keep last 200 events per month
    if len(events) > 200:
        m["events"] = events[-200:]

    credit_limit = float(ledger.get("monthly_credit_usd", MONTHLY_CREDIT_USD))
    remaining = max(0.0, round(credit_limit - m["estimated_spent_usd"], 2))

    out_ledger = Path(args.out_ledger)
    out_ledger.parent.mkdir(parents=True, exist_ok=True)
    out_ledger.write_text(json.dumps(ledger, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    if args.deploy and safe_to_deploy:
        subprocess.run(
            ["tcb", "hosting", "deploy", str(out_ledger), LEDGER_REL, "-e", CLOUDBASE_ENV],
            check=True,
        )

    if safe_to_deploy:
        md_line = (
            f"💰 **API 额度估算（{month_key}）**：本次 `{args.images} 张 4K ≈ ${this_cost:.2f}` · "
            f"本月累计 `{m['images_4k']} 张 ≈ ${m['estimated_spent_usd']:.2f} / ${credit_limit:.0f}` · "
            f"估算剩余 **`${remaining:.2f}`**（[核对官方余额](https://aistudio.google.com/billing)）"
        )
    else:
        md_line = (
            f"💰 **API 额度估算（{month_key}）**：本次 `{args.images} 张 4K ≈ ${this_cost:.2f}`"
            f"（线上账本暂不可达，已跳过覆盖以保护历史记录 · [核对官方余额](https://aistudio.google.com/billing)）"
        )
    Path(args.out_md).write_text(md_line + "\n", encoding="utf-8")
    print(md_line)


if __name__ == "__main__":
    main()
