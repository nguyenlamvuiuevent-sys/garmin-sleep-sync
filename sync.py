import os
import sys
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import requests
from garminconnect import (
    Garmin,
    GarminConnectAuthenticationError,
    GarminConnectConnectionError,
    GarminConnectTooManyRequestsError,
)


def get_vietnam_today():
    """Trả về đối tượng date của ngày hôm nay theo múi giờ Asia/Ho_Chi_Minh (UTC+7)."""
    try:
        tz = ZoneInfo("Asia/Ho_Chi_Minh")
    except ZoneInfoNotFoundError:
        tz = timezone(timedelta(hours=7))
    return datetime.now(tz).date()


def load_env_config():
    """Đọc biến môi trường bắt buộc (không hardcode, không in ra log)."""
    email = os.environ.get("GARMIN_EMAIL", "").strip()
    password = os.environ.get("GARMIN_PASSWORD", "").strip()
    webhook_url = os.environ.get("SHEETS_WEBHOOK_URL", "").strip()

    missing = []
    if not email:
        missing.append("GARMIN_EMAIL")
    if not password:
        missing.append("GARMIN_PASSWORD")
    if not webhook_url:
        missing.append("SHEETS_WEBHOOK_URL")

    if missing:
        print(f"[LỖI] Thiếu biến môi trường bắt buộc: {', '.join(missing)}")
        sys.exit(1)

    return email, password, webhook_url


def extract_sleep_payload(raw_data, target_date):
    """
    Trích xuất dữ liệu giấc ngủ từ Garmin Connect.
    Trả về dict payload nếu có dữ liệu hợp lệ, ngược lại trả về None.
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

    # Nếu tổng thời gian ngủ bằng 0 thì coi như đồng hồ chưa đồng bộ dữ liệu ngày này
    if not total_sec or total_sec <= 0:
        return None

    sleep_score = ""
    sleep_scores = dto.get("sleepScores")
    if isinstance(sleep_scores, dict):
        overall = sleep_scores.get("overall")
        if isinstance(overall, dict) and overall.get("value") is not None:
            sleep_score = int(round(float(overall["value"])))
    elif dto.get("sleepScore") is not None:
        sleep_score = int(round(float(dto["sleepScore"])))

    return {
        "date": target_date.strftime("%Y-%m-%d"),
        "tab_name": f"T{target_date.month}_{target_date.year}",
        "sleep_score": sleep_score,
        "total_hours": round(total_sec / 3600.0, 2),
        "deep_hours": round(deep_sec / 3600.0, 2),
        "light_hours": round(light_sec / 3600.0, 2),
        "rem_hours": round(rem_sec / 3600.0, 2),
        "awake_mins": int(round(awake_sec / 60.0)),
        "note": "",
    }


def fetch_latest_sleep_data(client):
    """Lấy dữ liệu giấc ngủ hôm nay (UTC+7); nếu chưa có thì fallback sang hôm qua."""
    today = get_vietnam_today()
    yesterday = today - timedelta(days=1)

    for label, target_date in [("hôm nay", today), ("hôm qua (fallback)", yesterday)]:
        date_str = target_date.strftime("%Y-%m-%d")
        print(f"[INFO] Đang lấy dữ liệu giấc ngủ ngày {date_str} ({label})...")
        try:
            raw_data = client.get_sleep_data(date_str)
        except (GarminConnectConnectionError, GarminConnectTooManyRequestsError) as exc:
            print(f"[LỖI] Lỗi kết nối Garmin Connect khi lấy ngày {date_str}: {type(exc).__name__}")
            raise
        except Exception as exc:
            print(f"[LỖI] Lỗi không xác định khi lấy dữ liệu ngày {date_str}: {type(exc).__name__}")
            raise

        payload = extract_sleep_payload(raw_data, target_date)
        if payload is not None:
            print(f"[OK] Đã tìm thấy dữ liệu giấc ngủ ngày {date_str}.")
            return payload

        print(f"[WARN] Chưa có dữ liệu giấc ngủ cho ngày {date_str}.")

    return None


def send_to_google_sheets(webhook_url, payload):
    """Gửi payload JSON sang Google Apps Script Webhook (không in URL ra log)."""
    print(
        f"[INFO] Đang gửi dữ liệu ngày {payload['date']} tới tab {payload['tab_name']} "
        f"(Điểm: {payload['sleep_score']}, Tổng: {payload['total_hours']}h)..."
    )
    try:
        response = requests.post(
            webhook_url,
            json=payload,
            timeout=30,
            allow_redirects=True,
        )
    except requests.Timeout:
        print("[LỖI] Hết thời gian chờ (timeout) khi gửi dữ liệu tới Google Sheets webhook.")
        sys.exit(1)
    except requests.RequestException as exc:
        print(f"[LỖI] Gửi request tới Google Sheets webhook thất bại: {type(exc).__name__}")
        sys.exit(1)

    print(f"[INFO] HTTP Status từ webhook: {response.status_code}")
    if response.status_code < 200 or response.status_code >= 300:
        print(f"[LỖI] Webhook trả về mã lỗi HTTP {response.status_code}.")
        sys.exit(1)

    try:
        body = response.json()
    except ValueError:
        print(
            "[LỖI] Webhook không trả về JSON hợp lệ. "
            "Hãy kiểm tra quyền Deploy Web App (Who has access: Anyone)."
        )
        sys.exit(1)

    if body.get("status") != "ok":
        err_msg = body.get("message", "Lỗi không xác định từ Apps Script")
        print(f"[LỖI] Google Apps Script báo lỗi: {err_msg}")
        sys.exit(1)

    print(f"[THÀNH CÔNG] Đã đồng bộ lên Google Sheets: {body.get('message', 'OK')}")


def main():
    email, password, webhook_url = load_env_config()

    print("[INFO] Đang đăng nhập Garmin Connect...")
    try:
        client = Garmin(email, password)
        client.login()
        print("[OK] Đăng nhập Garmin Connect thành công.")
    except GarminConnectAuthenticationError:
        print("[LỖI] Sai thông tin đăng nhập Garmin Connect (hoặc tài khoản yêu cầu xác thực bổ sung).")
        sys.exit(1)
    except (GarminConnectConnectionError, GarminConnectTooManyRequestsError) as exc:
        print(f"[LỖI] Không thể kết nối Garmin Connect: {type(exc).__name__}")
        sys.exit(1)
    except Exception as exc:
        print(f"[LỖI] Đăng nhập Garmin Connect thất bại: {type(exc).__name__}")
        sys.exit(1)

    try:
        payload = fetch_latest_sleep_data(client)
    except Exception:
        sys.exit(1)

    if payload is None:
        print("[WARN] Không có dữ liệu giấc ngủ cho cả hôm nay và hôm qua. Dừng đồng bộ.")
        sys.exit(0)

    print(
        "[INFO] Tóm tắt giấc ngủ: "
        f"date={payload['date']}, tab={payload['tab_name']}, "
        f"score={payload['sleep_score']}, total={payload['total_hours']}h, "
        f"deep={payload['deep_hours']}h, light={payload['light_hours']}h, "
        f"rem={payload['rem_hours']}h, awake={payload['awake_mins']}p"
    )
    send_to_google_sheets(webhook_url, payload)


if __name__ == "__main__":
    main()
