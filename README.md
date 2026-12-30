# OYASUMI TRACKLOG — Garmin Sleep Sync

Đồng bộ dữ liệu giấc ngủ từ **Garmin Connect** về `data/sleep.json` (hiển thị trên dashboard Neo-Editorial `index.html`) và tab `RAW_DATA` trong Google Sheet **OYASUMI TRACKLOG**.

## Thông tin kết nối

- **Google Sheet ID**: `1MGFj0ZvUCmj7nCsrJ5jMmn6I5IeKVp83-3F1Ikg--hk`
- **Tab dữ liệu duy nhất**: `RAW_DATA` *(không đụng các tab tháng `T12_2026` → `T12_2027`)*
- **Apps Script Web App URL**: `https://script.google.com/macros/s/AKfycbyhNgR946JHnxEmDCjEk3uOzQd-lvnScVkTXmhtHSQCEEtBVQA4SlzCjkbitxbJKPq3/exec`
- **Múi giờ chuẩn**: `Asia/Ho_Chi_Minh` (`GMT+7`)

### Cấu trúc 13 cột (`A1:M1` của `RAW_DATA`)

`date | sleepScore | totalMinutes | deepMinutes | lightMinutes | remMinutes | awakeMinutes | avgHr | restingHr | avgSpo2 | sleepStart | sleepEnd | note`

## Chạy thử local

```bash
# Chạy chế độ demo (không cần tài khoản Garmin, không ghi lên Sheet thật)
python3 sync.py --demo --days 14

# Chạy sync thật từ Garmin Connect
pip install -r requirements.txt
export GARMIN_EMAIL="your-email@example.com"
export GARMIN_PASSWORD="your-password"
export APPS_SCRIPT_URL="https://script.google.com/macros/s/AKfycbyhNgR946JHnxEmDCjEk3uOzQd-lvnScVkTXmhtHSQCEEtBVQA4SlzCjkbitxbJKPq3/exec"
python3 sync.py --days 30
```

## GitHub Actions

Workflow `.github/workflows/sync.yml` chạy tự động lúc **07:30 GMT+7** mỗi ngày (`cron: '30 0 * * *'`) và hỗ trợ chạy tay qua **Actions → Run workflow** (nhập số ngày `days`).

Cần khai báo trong **Repository Settings → Secrets and variables → Actions**:
- `GARMIN_EMAIL`
- `GARMIN_PASSWORD`
- `APPS_SCRIPT_URL` *(tùy chọn — đã có sẵn URL mặc định ở trên)*
