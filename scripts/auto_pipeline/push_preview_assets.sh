#!/usr/bin/env bash
# Manage PR preview images on the isolated orphan branch `preview-assets` safely under concurrency
# (no force-push race) so GitHub renders them natively without touching `main` or PR diffs.
#
# Usage:
#   bash scripts/auto_pipeline/push_preview_assets.sh <item_id> <stage_dir> <repo_url>
#   bash scripts/auto_pipeline/push_preview_assets.sh <item_id> --prune-hd <repo_url>
#   bash scripts/auto_pipeline/push_preview_assets.sh <item_id> --delete <repo_url>

set -euo pipefail

ITEM_ID="$1"
MODE_OR_DIR="$2"
REPO_URL="$3"

if [[ ! "$ITEM_ID" =~ ^[a-z0-9_]+$ ]]; then
  echo "[ERROR] Invalid item_id: '$ITEM_ID'" >&2
  exit 1
fi

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

MAX_ATTEMPTS=5
for attempt in $(seq 1 "$MAX_ATTEMPTS"); do
  REPO_DIR="$WORK/repo_${attempt}"
  rm -rf "$REPO_DIR"

  BRANCH_EXISTS=0
  if git clone --depth 1 --branch preview-assets "$REPO_URL" "$REPO_DIR" 2>/dev/null; then
    BRANCH_EXISTS=1
    cd "$REPO_DIR"
  else
    if [[ "$MODE_OR_DIR" == "--delete" || "$MODE_OR_DIR" == "--prune-hd" ]]; then
      echo "[INFO] Branch preview-assets does not exist; nothing to clean for ${ITEM_ID}."
      exit 0
    fi
    mkdir -p "$REPO_DIR"
    cd "$REPO_DIR"
    git init -q
    git checkout -b preview-assets
    git remote add origin "$REPO_URL"
  fi

  case "$MODE_OR_DIR" in
    --delete)
      if [ -d "$ITEM_ID" ]; then
        git rm -rfq "$ITEM_ID"
      fi
      COMMIT_MSG="preview(${ITEM_ID}): clean up closed draft previews"
      ;;
    --prune-hd)
      if [ -d "$ITEM_ID" ]; then
        for i in 1 2 3 4 5; do
          if [ -f "$ITEM_ID/preview_${i}.jpg" ]; then
            git rm -fq "$ITEM_ID/preview_${i}.jpg"
          fi
        done
      fi
      COMMIT_MSG="preview(${ITEM_ID}): prune 2560px previews after publish (keep review_grid.jpg)"
      ;;
    *)
      mkdir -p "$ITEM_ID"
      for f in review_grid.jpg preview_1.jpg preview_2.jpg preview_3.jpg preview_4.jpg preview_5.jpg; do
        if [ -f "$MODE_OR_DIR/$f" ]; then
          cp "$MODE_OR_DIR/$f" "$ITEM_ID/$f"
        fi
      done
      git add "$ITEM_ID"
      COMMIT_MSG="preview(${ITEM_ID}): update PR preview images"
      ;;
  esac

  if git diff --cached --quiet; then
    echo "[OK] No preview-assets changes needed for ${ITEM_ID}."
    exit 0
  fi

  git config user.name "4KBZ Wallpaper Bot"
  git config user.email "release@4kbz.github.io"
  git commit -q -m "$COMMIT_MSG"

  # Non-force push so concurrent workflows never clobber each other's directories
  if git push origin preview-assets; then
    echo "[OK] Synced preview-assets for ${ITEM_ID} (mode=${MODE_OR_DIR}, attempt=${attempt})"
    exit 0
  fi

  echo "[WARN] Concurrent push conflict on preview-assets (attempt ${attempt}/${MAX_ATTEMPTS}); retrying..." >&2
  sleep $((attempt * 2))
done

echo "[ERROR] Failed to push preview-assets for ${ITEM_ID} after ${MAX_ATTEMPTS} attempts." >&2
exit 1
