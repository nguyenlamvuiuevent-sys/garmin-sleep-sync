#!/usr/bin/env bash
set -euo pipefail

export PATH="/Library/Frameworks/Python.framework/Versions/3.14/bin:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin:${PATH:-}"

PROJECT_DIR="/Users/nguyenlamvu/.gemini/antigravity/scratch/garmin-sleep-sync"
ENV_FILE="$PROJECT_DIR/.env"
DAYS="${1:-3}"

cd "$PROJECT_DIR"

echo "============================================================"
echo "[$(date '+%Y-%m-%d %H:%M:%S %z')] Bắt đầu auto_sync.sh (--days $DAYS)"

if [[ ! -f "$ENV_FILE" ]]; then
  echo "[LỖI] Không tìm thấy file $ENV_FILE. Hãy tạo file .env trước khi chạy."
  exit 1
fi

set -a
# shellcheck disable=SC1090
source "$ENV_FILE"
set +a

if [[ -z "${GARMIN_EMAIL:-}" || -z "${GARMIN_PASSWORD:-}" ]]; then
  echo "[LỖI] Thiếu GARMIN_EMAIL hoặc GARMIN_PASSWORD trong $ENV_FILE."
  exit 1
fi

PYTHON_BIN="python3"
if [[ -x "$PROJECT_DIR/.venv/bin/python" ]]; then
  PYTHON_BIN="$PROJECT_DIR/.venv/bin/python"
fi

echo "[INFO] Python: $("$PYTHON_BIN" --version 2>&1) ($PYTHON_BIN)"
"$PYTHON_BIN" "$PROJECT_DIR/sync.py" --days "$DAYS"

if ! git diff --quiet -- data/sleep.json || [[ -n "$(git ls-files --others --exclude-standard -- data/sleep.json)" ]]; then
  echo "[INFO] Phát hiện thay đổi trong data/sleep.json → commit & push lên main..."
  git add data/sleep.json
  git commit -m "chore: auto sync sleep data"
  git push origin main
  echo "[OK] Đã push data/sleep.json lên origin/main (Vercel sẽ tự redeploy)."
else
  echo "[INFO] Không có thay đổi mới trong data/sleep.json."
fi

echo "[$(date '+%Y-%m-%d %H:%M:%S %z')] Hoàn tất auto_sync.sh"
