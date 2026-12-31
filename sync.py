#!/usr/bin/env python3
"""
OYASUMI TRACKLOG — Garmin Connect Sleep Sync

- Kéo dữ liệu giấc ngủ từ Garmin Connect (mặc định SYNC_DAYS=7, múi giờ GMT+7).
- Chuẩn hóa đúng 13 cột của tab RAW_DATA:
  date | sleepScore | totalMinutes | deepMinutes | lightMinutes | remMinutes |
  awakeMinutes | avgHr | restingHr | avgSpo2 | sleepStart | sleepEnd | note
- Merge không trùng theo `date` (YYYY-MM-DD) vào `data/sleep.json` (mới nhất lên đầu).
- Nếu có `APPS_SCRIPT_URL`, POST JSON `{sheetName: "RAW_DATA", records: [...]}` lên Google Sheets.
- Hỗ trợ `--demo` để test local an toàn khi chưa có Garmin credentials.
"""

from __future__ import annotations

import argparse
import json
import os
import random
import sys
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

TZ_NAME = "Asia/Ho_Chi_Minh"
SHEET_NAME = "RAW_DATA"
DEFAULT_SYNC_DAYS = 7
DEFAULT_APPS_SCRIPT_URL = (
    "https://script.google.com/macros/s/"
    "AKfycbyhNgR946JHnxEmDCjEk3uOzQd-lvnScVkTXmhtHSQCEEtBVQA4SlzCjkbitxbJKPq3/exec"
)
DEFAULT_OUTPUT_PATH = Path(__file__).resolve().parent / "data" / "sleep.json"

COLUMNS = [
    "date",
    "sleepScore",
    "totalMinutes",
    "deepMinutes",
    "lightMinutes",
    "remMinutes",
    "awakeMinutes",
    "avgHr",
    "restingHr",
    "avgSpo2",
    "sleepStart",
    "sleepEnd",
    "note",
]


def get_tz() -> timezone | ZoneInfo:
    try:
        return ZoneInfo(TZ_NAME)
    except ZoneInfoNotFoundError:
        return timezone(timedelta(hours=7))


def get_vietnam_now() -> datetime:
    return datetime.now(get_tz())


def get_vietnam_today() -> date:
    return get_vietnam_now().date()


def to_int_or_none(value: Any) -> int | None:
    if value is None or value == "":
        return None
    try:
        return int(round(float(value)))
    except (TypeError, ValueError):
        return None


def to_float_or_none(value: Any, ndigits: int = 1) -> float | None:
    if value is None or value == "":
        return None
    try:
        num = round(float(value), ndigits)
        return int(num) if num.is_integer() else num
    except (TypeError, ValueError):
        return None


def format_timestamp_hhmm(gmt_ms: Any, local_ms: Any = None) -> str:
    """Chuyển epoch milliseconds sang chuỗi HH:MM theo GMT+7."""
    if gmt_ms is not None:
        try:
            dt = datetime.fromtimestamp(float(gmt_ms) / 1000.0, tz=timezone.utc).astimezone(get_tz())
            return dt.strftime("%H:%M")
        except (TypeError, ValueError, OSError):
            pass

    if local_ms is not None:
        try:
            # Garmin *TimestampLocal thường được encode theo UTC với offset local đã cộng sẵn
            dt = datetime.fromtimestamp(float(local_ms) / 1000.0, tz=timezone.utc)
            return dt.strftime("%H:%M")
        except (TypeError, ValueError, OSError):
            pass

    return ""


def compute_avg_from_series(series: Any, value_keys: tuple[str, ...] = ("value", "spo2Reading")) -> float | None:
    """Tính trung bình từ mảng điểm đo Garmin (nếu trường tổng hợp không có sẵn)."""
    if not isinstance(series, list) or not series:
        return None

    vals: list[float] = []
    for item in series:
        if isinstance(item, dict):
            for key in value_keys:
                raw = item.get(key)
                if raw is not None:
                    try:
                        num = float(raw)
                        if num > 0:
                            vals.append(num)
                            break
                    except (TypeError, ValueError):
                        pass
        elif isinstance(item, (list, tuple)) and len(item) >= 2:
            try:
                num = float(item[1])
                if num > 0:
                    vals.append(num)
            except (TypeError, ValueError):
                pass

    if not vals:
        return None
    return sum(vals) / len(vals)


def normalize_record(record: dict[str, Any]) -> dict[str, Any]:
    """Đảm bảo bản ghi có đúng 13 trường theo thứ tự cột RAW_DATA."""
    return {
        "date": str(record.get("date", "")).strip(),
        "sleepScore": to_int_or_none(record.get("sleepScore")),
        "totalMinutes": to_int_or_none(record.get("totalMinutes")) or 0,
        "deepMinutes": to_int_or_none(record.get("deepMinutes")) or 0,
        "lightMinutes": to_int_or_none(record.get("lightMinutes")) or 0,
        "remMinutes": to_int_or_none(record.get("remMinutes")) or 0,
        "awakeMinutes": to_int_or_none(record.get("awakeMinutes")) or 0,
        "avgHr": to_int_or_none(record.get("avgHr")),
        "restingHr": to_int_or_none(record.get("restingHr")),
        "avgSpo2": to_float_or_none(record.get("avgSpo2"), ndigits=1),
        "sleepStart": str(record.get("sleepStart") or "").strip(),
        "sleepEnd": str(record.get("sleepEnd") or "").strip(),
        "note": str(record.get("note") or "").strip(),
    }


def extract_sleep_record(raw_data: Any, target_date: date) -> dict[str, Any] | None:
    """
    Trích xuất 13 trường chuẩn RAW_DATA từ payload Garmin Connect `get_sleep_data`.
    Trả về None nếu ngày đó chưa có dữ liệu giấc ngủ hợp lệ.
    """
    if not isinstance(raw_data, dict):
        return None

    dto = raw_data.get("dailySleepDTO")
    if not isinstance(dto, dict):
        return None

    deep_sec = dto.get("deepSleepSeconds") or 0
    light_sec = dto.get("lightSleepSeconds") or 0
    rem_sec = dto.get("remSleepSeconds") or 0
    awake_sec = dto.get("awakeSleepSeconds") or 0
    total_sec = dto.get("sleepTimeSeconds") or (deep_sec + light_sec + rem_sec)

    if not total_sec or total_sec <= 0:
        return None

    sleep_score = None
    sleep_scores = dto.get("sleepScores")
    if isinstance(sleep_scores, dict):
        overall = sleep_scores.get("overall")
        if isinstance(overall, dict) and overall.get("value") is not None:
            sleep_score = to_int_or_none(overall.get("value"))
    if sleep_score is None and dto.get("sleepScore") is not None:
        sleep_score = to_int_or_none(dto.get("sleepScore"))

    avg_hr = (
        to_int_or_none(dto.get("averageHeartRate"))
        or to_int_or_none(raw_data.get("averageHeartRate"))
        or to_int_or_none(compute_avg_from_series(raw_data.get("sleepHeartRate")))
    )
    resting_hr = (
        to_int_or_none(raw_data.get("restingHeartRate"))
        or to_int_or_none(dto.get("restingHeartRate"))
    )
    avg_spo2 = (
        to_float_or_none(dto.get("averageSpO2Value"), ndigits=1)
        or to_float_or_none(raw_data.get("averageSpO2Value"), ndigits=1)
        or to_float_or_none(compute_avg_from_series(raw_data.get("wellnessEpochSPO2DataDTOList")), ndigits=1)
    )

    sleep_start = format_timestamp_hhmm(
        dto.get("sleepStartTimestampGMT"),
        dto.get("sleepStartTimestampLocal"),
    )
    sleep_end = format_timestamp_hhmm(
        dto.get("sleepEndTimestampGMT"),
        dto.get("sleepEndTimestampLocal"),
    )

    return normalize_record(
        {
            "date": target_date.strftime("%Y-%m-%d"),
            "sleepScore": sleep_score,
            "totalMinutes": round(total_sec / 60.0),
            "deepMinutes": round(deep_sec / 60.0),
            "lightMinutes": round(light_sec / 60.0),
            "remMinutes": round(rem_sec / 60.0),
            "awakeMinutes": round(awake_sec / 60.0),
            "avgHr": avg_hr,
            "restingHr": resting_hr,
            "avgSpo2": avg_spo2,
            "sleepStart": sleep_start,
            "sleepEnd": sleep_end,
            "note": "",
        }
    )


def generate_demo_records(days: int) -> list[dict[str, Any]]:
    """Sinh dữ liệu mẫu thực tế theo GMT+7 để test local an toàn."""
    rng = random.Random(20261230)
    today = get_vietnam_today()
    sample_notes = [
        "Ngủ sâu tốt, không thức giấc giữa đêm",
        "",
        "Chạy nhẹ buổi chiều, hồi phục nhanh",
        "",
        "Ngủ hơi muộn do làm việc",
        "",
        "Đọc sách 20 phút trước khi ngủ",
    ]
    records: list[dict[str, Any]] = []

    for offset in range(days):
        target = today - timedelta(days=offset)
        total_min = rng.randint(365, 485)
        deep_min = int(round(total_min * rng.uniform(0.16, 0.25)))
        rem_min = int(round(total_min * rng.uniform(0.19, 0.27)))
        light_min = max(60, total_min - deep_min - rem_min)
        awake_min = rng.randint(4, 28)

        score_base = 60 + int((total_min - 360) * 0.22) + int((deep_min - 65) * 0.15) - int(awake_min * 0.25)
        sleep_score = max(52, min(96, score_base + rng.randint(-4, 4)))

        resting_hr = rng.randint(48, 56)
        avg_hr = resting_hr + rng.randint(3, 9)
        avg_spo2 = round(rng.uniform(95.5, 98.8), 1)

        start_hour = rng.choice([22, 23, 23, 0])
        start_minute = rng.choice([5, 15, 25, 35, 45, 55])
        start_dt = datetime(target.year, target.month, target.day, start_hour, start_minute, tzinfo=get_tz())
        if start_hour >= 20:
            start_dt -= timedelta(days=1)
        end_dt = start_dt + timedelta(minutes=total_min + awake_min)

        records.append(
            normalize_record(
                {
                    "date": target.strftime("%Y-%m-%d"),
                    "sleepScore": sleep_score,
                    "totalMinutes": total_min,
                    "deepMinutes": deep_min,
                    "lightMinutes": light_min,
                    "remMinutes": rem_min,
                    "awakeMinutes": awake_min,
                    "avgHr": avg_hr,
                    "restingHr": resting_hr,
                    "avgSpo2": avg_spo2,
                    "sleepStart": start_dt.strftime("%H:%M"),
                    "sleepEnd": end_dt.strftime("%H:%M"),
                    "note": sample_notes[offset % len(sample_notes)],
                }
            )
        )

    records.sort(key=lambda r: r["date"], reverse=True)
    return records


def iter_date_chunks(start_d: date, end_d: date, chunk_days: int = 30) -> list[tuple[date, date]]:
    """Chia khoảng [start_d, end_d] thành các đoạn tối đa `chunk_days` ngày."""
    chunks: list[tuple[date, date]] = []
    cur = start_d
    step = max(1, chunk_days)
    while cur <= end_d:
        chunk_end = min(end_d, cur + timedelta(days=step - 1))
        chunks.append((cur, chunk_end))
        cur = chunk_end + timedelta(days=1)
    return chunks


def login_garmin_client() -> Any:
    """Đăng nhập Garmin Connect 1 lần và trả về client dùng chung."""
    email = os.environ.get("GARMIN_EMAIL", "").strip()
    password = os.environ.get("GARMIN_PASSWORD", "").strip()

    missing = [name for name, val in [("GARMIN_EMAIL", email), ("GARMIN_PASSWORD", password)] if not val]
    if missing:
        print(f"[LỖI] Thiếu biến môi trường bắt buộc: {', '.join(missing)}")
        print("[GỢI Ý] Dùng `python sync.py --demo` để test local mà không cần Garmin credentials.")
        sys.exit(1)

    try:
        from garminconnect import (
            Garmin,
            GarminConnectAuthenticationError,
            GarminConnectConnectionError,
            GarminConnectTooManyRequestsError,
        )
    except ImportError:
        print("[LỖI] Chưa cài thư viện `garminconnect`. Chạy `pip install -r requirements.txt`.")
        sys.exit(1)

    print("[INFO] Đang đăng nhập Garmin Connect...")
    try:
        client = Garmin(email, password)
        client.login()
        print("[OK] Đăng nhập Garmin Connect thành công.")
        return client
    except GarminConnectAuthenticationError:
        print("[LỖI] Sai thông tin đăng nhập Garmin Connect (hoặc tài khoản yêu cầu MFA).")
        sys.exit(1)
    except (GarminConnectConnectionError, GarminConnectTooManyRequestsError) as exc:
        print(f"[LỖI] Không thể kết nối Garmin Connect: {type(exc).__name__}")
        sys.exit(1)
    except Exception as exc:
        print(f"[LỖI] Đăng nhập Garmin Connect thất bại: {type(exc).__name__}")
        sys.exit(1)


def fetch_garmin_chunk(
    client: Any,
    start_d: date,
    end_d: date,
    delay_sec: float = 0.2,
    verbose: bool = True,
) -> list[dict[str, Any]]:
    """Kéo dữ liệu giấc ngủ cho 1 khoảng ngày [start_d, end_d] trên client đã login."""
    from garminconnect import GarminConnectConnectionError, GarminConnectTooManyRequestsError

    records: list[dict[str, Any]] = []
    cur = start_d
    while cur <= end_d:
        date_str = cur.strftime("%Y-%m-%d")
        raw_data = None
        for attempt in range(2):
            try:
                raw_data = client.get_sleep_data(date_str)
                break
            except GarminConnectTooManyRequestsError:
                if attempt == 0:
                    print(f"[WARN] Rate limit (429) tại {date_str}, chờ 6s rồi thử lại...")
                    time.sleep(6.0)
                else:
                    print(f"[WARN] Vẫn bị 429 tại {date_str}. Bỏ qua ngày này.")
            except GarminConnectConnectionError as exc:
                if attempt == 0:
                    time.sleep(2.0)
                else:
                    print(f"[WARN] Lỗi kết nối Garmin ngày {date_str}: {type(exc).__name__}. Bỏ qua.")
            except Exception as exc:
                print(f"[WARN] Không lấy được dữ liệu ngày {date_str}: {type(exc).__name__}. Bỏ qua.")
                break

        record = extract_sleep_record(raw_data, cur)
        if record is not None:
            records.append(record)
            if verbose:
                print(
                    f"[OK] {date_str}: score={record['sleepScore']}, "
                    f"total={record['totalMinutes']}m, "
                    f"{record['sleepStart']}→{record['sleepEnd']}"
                )
        elif verbose:
            print(f"[INFO] Chưa có dữ liệu giấc ngủ ngày {date_str}.")

        if delay_sec > 0:
            time.sleep(delay_sec)
        cur += timedelta(days=1)

    records.sort(key=lambda r: r["date"], reverse=True)
    return records


def fetch_garmin_records(days: int) -> list[dict[str, Any]]:
    """Đăng nhập Garmin Connect và kéo dữ liệu giấc ngủ trong `days` ngày gần nhất (GMT+7)."""
    client = login_garmin_client()
    today = get_vietnam_today()
    start_d = today - timedelta(days=max(0, days - 1))
    return fetch_garmin_chunk(client, start_d, today, delay_sec=0.15, verbose=True)


def load_existing_records(output_path: Path) -> list[dict[str, Any]]:
    """Đọc các bản ghi đã lưu từ `data/sleep.json` (hỗ trợ cả dạng object và mảng)."""
    if not output_path.exists():
        return []

    try:
        raw = json.loads(output_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        print(f"[WARN] Không đọc được {output_path}: {exc}. Sẽ tạo mới.")
        return []

    items = raw.get("records", []) if isinstance(raw, dict) else raw
    if not isinstance(items, list):
        return []

    return [normalize_record(item) for item in items if isinstance(item, dict) and item.get("date")]


def merge_records(existing: list[dict[str, Any]], incoming: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """
    Merge không trùng theo `date` (YYYY-MM-DD), sắp xếp mới nhất lên đầu.
    Giữ nguyên `note` cũ nếu bản ghi mới để trống `note`.
    """
    by_date: dict[str, dict[str, Any]] = {}
    for rec in existing:
        if rec.get("date"):
            by_date[rec["date"]] = normalize_record(rec)

    for rec in incoming:
        norm = normalize_record(rec)
        key = norm["date"]
        if not key:
            continue
        prev = by_date.get(key)
        if prev and not norm["note"] and prev.get("note"):
            norm["note"] = prev["note"]
        by_date[key] = norm

    merged = list(by_date.values())
    merged.sort(key=lambda r: r["date"], reverse=True)
    return merged


def parse_bedtime_offset_min(hhmm: str) -> int | None:
    """Chuyển HH:MM sang số phút lệch từ 18:00 (23:00=300, 01:00=420)."""
    if not hhmm or ":" not in hhmm:
        return None
    parts = hhmm.strip().split(":")
    try:
        mins = int(parts[0]) * 60 + int(parts[1])
    except ValueError:
        return None
    return mins - 18 * 60 if mins >= 18 * 60 else mins + 6 * 60


def fmt_offset_hhmm(offset_min: float) -> str:
    total = (int(round(offset_min)) + 18 * 60) % (24 * 60)
    return f"{total // 60:02d}:{total % 60:02d}"


def compute_bedtime_plan(records: list[dict[str, Any]]) -> dict[str, Any] | None:
    """
    Tính nợ ngủ 7 ngày gần nhất (mọi ngày thiếu bản ghi tính 0h = +7h30 nợ)
    và gợi ý giờ đi ngủ / thức dậy tối nay theo chu kỳ 90 phút.
    """
    by_date = {r["date"]: r for r in records if r.get("date")}
    if not by_date:
        return None

    earliest = date.fromisoformat(min(by_date.keys()))
    today = get_vietnam_today()
    win_start = max(earliest, today - timedelta(days=6))

    total_7 = 0
    days_count = 0
    no_sleep_days = 0
    logged_bed_offsets: list[int] = []
    logged_wake_offsets: list[int] = []

    cur = win_start
    while cur <= today:
        iso = cur.isoformat()
        rec = by_date.get(iso)
        days_count += 1
        if rec is None:
            no_sleep_days += 1
        else:
            total_7 += int(rec.get("totalMinutes") or 0)
            bo = parse_bedtime_offset_min(str(rec.get("sleepStart") or ""))
            wo = parse_bedtime_offset_min(str(rec.get("sleepEnd") or ""))
            if bo is not None:
                logged_bed_offsets.append(bo)
            if wo is not None:
                logged_wake_offsets.append(wo)
        cur += timedelta(days=1)

    debt_diff = total_7 - 450 * days_count
    is_debt = debt_diff < 0
    debt_abs = abs(debt_diff)

    avg_bed = round(sum(logged_bed_offsets) / len(logged_bed_offsets)) if logged_bed_offsets else 330
    last_bed = logged_bed_offsets[-1] if logged_bed_offsets else avg_bed
    avg_wake = round(sum(logged_wake_offsets) / len(logged_wake_offsets)) if logged_wake_offsets else avg_bed + 465

    anchor_bed = round(avg_bed * 0.6 + last_bed * 0.4)
    if no_sleep_days >= 1 and anchor_bed > 390:
        shift = 60
    elif no_sleep_days >= 1 or (is_debt and debt_abs >= 240) or anchor_bed > 450:
        shift = 45
    elif (is_debt and debt_abs >= 90) or anchor_bed > 390:
        shift = 35
    elif anchor_bed > 345:
        shift = 20
    else:
        shift = 0

    floor_bed = min(240, anchor_bed)
    rec_bed = round(max(floor_bed, anchor_bed - shift) / 5) * 5
    cycles = 6 if ((no_sleep_days >= 1 or (is_debt and debt_abs >= 270)) and rec_bed + 555 <= avg_wake + 75) else 5
    rec_wake = round((rec_bed + cycles * 90 + 15) / 5) * 5

    return {
        "days": days_count,
        "noSleepDays": no_sleep_days,
        "debtMinutes": -debt_abs if is_debt else debt_abs,
        "bedtime": fmt_offset_hhmm(rec_bed),
        "waketime": fmt_offset_hhmm(rec_wake),
        "cycles": cycles,
    }


def save_sleep_json(output_path: Path, records: list[dict[str, Any]], is_demo: bool = False) -> None:
    """Ghi danh sách bản ghi đã chuẩn hóa vào `data/sleep.json`."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "updatedAt": get_vietnam_now().isoformat(timespec="seconds"),
        "timezone": TZ_NAME,
        "sheetName": SHEET_NAME,
        "source": "demo" if is_demo else "garmin",
        "columns": COLUMNS,
        "count": len(records),
        "records": records,
    }
    output_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"[OK] Đã lưu {len(records)} bản ghi vào {output_path}")
    plan = compute_bedtime_plan(records)
    if plan:
        debt_m = plan["debtMinutes"]
        debt_str = f"-{abs(debt_m) // 60}h{abs(debt_m) % 60:02d}m" if debt_m < 0 else f"+{debt_m // 60}h{debt_m % 60:02d}m"
        print(
            f"[PLAN] {plan['days']}D Debt={debt_str} (No Sleep={plan['noSleepDays']}) | "
            f"Tonight: {plan['bedtime']} → {plan['waketime']} ({plan['cycles']} cycles)"
        )


def push_to_apps_script(url: str, records: list[dict[str, Any]]) -> None:
    """
    Gửi POST JSON `{sheetName: "RAW_DATA", records: [...]}` lên Google Apps Script.
    Nếu lỗi endpoint thì log cảnh báo nhẹ, không làm fail quá trình lưu `data/sleep.json`.
    """
    if not url or not records:
        return

    try:
        import requests
    except ImportError:
        print("[WARN] Chưa cài thư viện `requests`, bỏ qua bước đồng bộ Google Sheet.")
        return

    payload = {
        "sheetName": SHEET_NAME,
        "records": records,
    }
    print(f"[INFO] Đang đồng bộ {len(records)} bản ghi lên Google Sheet tab `{SHEET_NAME}`...")

    try:
        response = requests.post(
            url,
            json=payload,
            timeout=30,
            allow_redirects=True,
        )
    except requests.Timeout:
        print("[WARN] Timeout khi gọi Apps Script Web App. Dữ liệu local `data/sleep.json` vẫn đã được lưu.")
        return
    except requests.RequestException as exc:
        print(f"[WARN] Không gửi được tới Apps Script ({type(exc).__name__}). Dữ liệu local vẫn đã được lưu.")
        return

    if response.status_code < 200 or response.status_code >= 300:
        print(
            f"[WARN] Apps Script trả về HTTP {response.status_code}. "
            "Dữ liệu local `data/sleep.json` vẫn đã được lưu."
        )
        return

    try:
        body = response.json()
    except ValueError:
        print(
            "[WARN] Apps Script không trả về JSON hợp lệ (kiểm tra quyền Deploy: Anyone). "
            "Dữ liệu local vẫn đã được lưu."
        )
        return

    if body.get("status") != "ok":
        print(
            f"[WARN] Apps Script báo lỗi: {body.get('message', 'Không rõ nguyên nhân')}. "
            "Dữ liệu local vẫn đã được lưu."
        )
        return

    print(
        f"[OK] Đồng bộ `{SHEET_NAME}` thành công: "
        f"inserted={body.get('inserted', 0)}, updated={body.get('updated', 0)}, "
        f"message={body.get('message', 'OK')}"
    )


def push_bedtime_reminder_to_apps_script(url: str, records: list[dict[str, Any]]) -> None:
    """
    Gửi POST `{action: "sync_bedtime_reminder", ...}` lên Google Apps Script
    để tự động tạo/cập nhật sự kiện `Oyasumi Bedtime` trên Google Calendar.
    """
    if not url or not records:
        return

    plan = compute_bedtime_plan(records)
    if not plan:
        return

    try:
        import requests
    except ImportError:
        print("[WARN] Chưa cài thư viện `requests`, bỏ qua bước nhắc lịch Google Calendar.")
        return

    now = get_vietnam_now()
    bh, bm = map(int, plan["bedtime"].split(":"))
    target_date = now.date() + timedelta(days=1) if bh < 12 else now.date()
    start_dt = datetime(target_date.year, target_date.month, target_date.day, bh, bm, tzinfo=get_tz())

    # Daily reminder fixed at 21:00 (Asia/Ho_Chi_Minh) on the evening of bedtime
    reminder_date = target_date - timedelta(days=1) if bh < 12 else target_date
    reminder_dt = datetime(
        reminder_date.year, reminder_date.month, reminder_date.day, 21, 0, tzinfo=get_tz()
    )
    reminder_minutes = max(0, int(round((start_dt - reminder_dt).total_seconds() / 60)))

    debt_m = plan["debtMinutes"]
    debt_str = (
        f"-{abs(debt_m) // 60}h {abs(debt_m) % 60:02d}m"
        if debt_m < 0
        else f"+{debt_m // 60}h {debt_m % 60:02d}m"
    )
    ns = plan["noSleepDays"]
    sleep_debt_label = f"{debt_str} ({ns} No Sleep)" if ns > 0 else debt_str

    payload = {
        "action": "sync_bedtime_reminder",
        "title": "Oyasumi Bedtime",
        "startIso": start_dt.isoformat(),
        "bedtime": plan["bedtime"],
        "waketime": plan["waketime"],
        "cycles": plan["cycles"],
        "debtMinutes": debt_m,
        "noSleepDays": ns,
        "sleepDebt": sleep_debt_label,
        "reminderTime": "21:00",
        "reminderMinutes": reminder_minutes,
        "durationMinutes": 30,
    }

    print(
        f"[INFO] Đang đồng bộ lịch nhắc ngủ `Oyasumi Bedtime` ({plan['bedtime']} → {plan['waketime']}, "
        f"{plan['cycles']} cycles, reminder at 21:00 GMT+7 / {reminder_minutes}m before)..."
    )
    try:
        response = requests.post(url, json=payload, timeout=30, allow_redirects=True)
    except requests.RequestException as exc:
        print(f"[WARN] Không gửi được sync_bedtime_reminder ({type(exc).__name__}).")
        return

    if response.status_code < 200 or response.status_code >= 300:
        print(f"[WARN] sync_bedtime_reminder trả về HTTP {response.status_code}.")
        return

    try:
        body = response.json()
    except ValueError:
        print("[WARN] sync_bedtime_reminder không trả về JSON hợp lệ.")
        return

    if body.get("status") != "ok":
        print(f"[WARN] sync_bedtime_reminder báo lỗi: {body.get('message', 'Không rõ nguyên nhân')}")
        return

    print(
        f"[OK] Calendar `Oyasumi Bedtime`: mode={body.get('mode')}, "
        f"start={body.get('startTime')}, reminder={body.get('reminderMinutes')}m"
    )


def parse_args() -> argparse.Namespace:
    env_days = os.environ.get("SYNC_DAYS", str(DEFAULT_SYNC_DAYS)).strip()
    try:
        default_days = max(1, int(env_days))
    except ValueError:
        default_days = DEFAULT_SYNC_DAYS

    parser = argparse.ArgumentParser(description="OYASUMI TRACKLOG — Garmin Sleep Sync")
    parser.add_argument(
        "--days",
        type=int,
        default=default_days,
        help=f"Số ngày kéo dữ liệu giấc ngủ gần nhất (mặc định: {default_days}, hoặc biến SYNC_DAYS).",
    )
    parser.add_argument(
        "--start-date",
        type=str,
        default="",
        help="Ngày bắt đầu kéo dữ liệu (YYYY-MM-DD). Khi đặt sẽ tự chia nhỏ theo --chunk-days.",
    )
    parser.add_argument(
        "--end-date",
        type=str,
        default="",
        help="Ngày kết thúc kéo dữ liệu (YYYY-MM-DD, mặc định hôm nay GMT+7).",
    )
    parser.add_argument(
        "--chunk-days",
        type=int,
        default=30,
        help="Số ngày tối đa mỗi đợt khi chạy theo khoảng ngày (mặc định: 30).",
    )
    parser.add_argument(
        "--delay",
        type=float,
        default=0.2,
        help="Độ trễ (giây) giữa các lần gọi ngày Garmin để tránh 429 (mặc định: 0.2s).",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=DEFAULT_OUTPUT_PATH,
        help=f"Đường dẫn file JSON đầu ra (mặc định: {DEFAULT_OUTPUT_PATH}).",
    )
    parser.add_argument(
        "--demo",
        action="store_true",
        help="Chạy chế độ demo tạo dữ liệu mẫu an toàn khi chưa có Garmin credentials.",
    )
    parser.add_argument(
        "--push-demo",
        action="store_true",
        help="Cho phép đẩy dữ liệu demo lên APPS_SCRIPT_URL (mặc định --demo không đẩy lên Sheet thật).",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    days = max(1, args.days)

    apps_script_url = (
        os.environ.get("APPS_SCRIPT_URL", "").strip()
        or os.environ.get("SHEETS_WEBHOOK_URL", "").strip()
        or DEFAULT_APPS_SCRIPT_URL
    )

    if args.start_date and not args.demo:
        start_d = date.fromisoformat(args.start_date)
        raw_end = date.fromisoformat(args.end_date) if args.end_date else get_vietnam_today()
        today = get_vietnam_today()
        end_d = min(raw_end, today)
        if end_d < start_d:
            print(f"[WARN] Khoảng ngày không hợp lệ hoặc nằm trong tương lai: {start_d} → {end_d}")
            return

        chunks = iter_date_chunks(start_d, end_d, chunk_days=max(1, args.chunk_days))
        print(
            f"[INFO] Kéo dữ liệu Garmin từ {start_d} đến {end_d} "
            f"({len(chunks)} đợt x tối đa {args.chunk_days} ngày, múi giờ {TZ_NAME})...",
            flush=True,
        )
        client = login_garmin_client()
        existing = load_existing_records(args.output)
        total_new_fetched = 0

        for idx, (c_start, c_end) in enumerate(chunks, 1):
            print(f"\n[CHUNK {idx}/{len(chunks)}] {c_start} → {c_end}...", flush=True)
            chunk_records = fetch_garmin_chunk(
                client,
                c_start,
                c_end,
                delay_sec=max(0.0, args.delay),
                verbose=False,
            )
            total_new_fetched += len(chunk_records)
            print(f"[CHUNK {idx}/{len(chunks)}] Lấy được {len(chunk_records)} đêm có dữ liệu.", flush=True)

            if chunk_records:
                existing = merge_records(existing, chunk_records)
                save_sleep_json(args.output, existing, is_demo=False)
                if apps_script_url:
                    push_to_apps_script(apps_script_url, chunk_records)

            if idx < len(chunks):
                time.sleep(1.0)

        dates = sorted(r["date"] for r in existing if r.get("date"))
        if apps_script_url and existing:
            push_bedtime_reminder_to_apps_script(apps_script_url, existing)
        print(
            f"\n[DONE] Hoàn tất {start_d} → {end_d}: kéo được {total_new_fetched} bản ghi trong đợt chạy, "
            f"tổng trong {args.output} = {len(dates)} ngày "
            f"(sớm nhất: {dates[0] if dates else '—'}, muộn nhất: {dates[-1] if dates else '—'}).",
            flush=True,
        )
        return

    if args.demo:
        print(f"[INFO] Chạy chế độ --demo ({days} ngày, múi giờ {TZ_NAME})...")
        fetched = generate_demo_records(days)
    else:
        print(f"[INFO] Bắt đầu kéo dữ liệu Garmin {days} ngày gần nhất (múi giờ {TZ_NAME})...")
        fetched = fetch_garmin_records(days)

    existing = load_existing_records(args.output)
    if not fetched:
        print("[WARN] Không có bản ghi giấc ngủ mới nào để cập nhật.")
        if not args.demo and apps_script_url and existing:
            push_bedtime_reminder_to_apps_script(apps_script_url, existing)
        return

    merged = merge_records(existing, fetched)
    save_sleep_json(args.output, merged, is_demo=args.demo)

    if args.demo and not args.push_demo:
        print("[INFO] Chế độ --demo: bỏ qua bước POST lên Google Sheet (thêm --push-demo nếu muốn gửi thử).")
        return

    if apps_script_url:
        push_to_apps_script(apps_script_url, fetched)
        push_bedtime_reminder_to_apps_script(apps_script_url, merged)
    else:
        print("[INFO] Chưa cấu hình `APPS_SCRIPT_URL`, bỏ qua bước đồng bộ Google Sheet.")


if __name__ == "__main__":
    main()
