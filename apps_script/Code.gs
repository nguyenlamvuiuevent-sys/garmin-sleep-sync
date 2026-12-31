/**
 * OYASUMI TRACKLOG — Garmin Sleep Sync (RAW_DATA Web App)
 *
 * Spreadsheet ID : 1MGFj0ZvUCmj7nCsrJ5jMmn6I5IeKVp83-3F1Ikg--hk
 * Target Sheet   : RAW_DATA (KHÔNG đụng vào các tab tháng T12_2026 → T12_2027)
 * Timezone       : Asia/Ho_Chi_Minh (GMT+7)
 * Columns (A1:M1):
 *   date | sleepScore | totalMinutes | deepMinutes | lightMinutes | remMinutes |
 *   awakeMinutes | avgHr | restingHr | avgSpo2 | sleepStart | sleepEnd | note
 *
 * LƯU Ý: Chỉ giữ 1 file duy nhất định nghĩa doGet / doPost trong Apps Script project
 * (xóa bản cũ nếu project đang có cả Code.gs và sync.gs).
 */

var OYASUMI_RAW_CONFIG = {
  SPREADSHEET_ID: '1MGFj0ZvUCmj7nCsrJ5jMmn6I5IeKVp83-3F1Ikg--hk',
  TARGET_SHEET_NAME: 'RAW_DATA',
  TIMEZONE: 'Asia/Ho_Chi_Minh',
  CALENDAR_EVENT_TITLE: 'Oyasumi Bedtime',
  DEFAULT_REMINDER_TIME: '21:00',
  HEADERS: [
    'date',
    'sleepScore',
    'totalMinutes',
    'deepMinutes',
    'lightMinutes',
    'remMinutes',
    'awakeMinutes',
    'avgHr',
    'restingHr',
    'avgSpo2',
    'sleepStart',
    'sleepEnd',
    'note',
  ],
};

/**
 * GET: Trả về toàn bộ dữ liệu từ tab RAW_DATA dưới dạng JSON (mới nhất lên đầu).
 */
function doGet() {
  try {
    const cfg = OYASUMI_RAW_CONFIG;
    const sheet = oyasumiGetRawDataSheet_();
    const lastRow = sheet.getLastRow();

    if (lastRow < 2) {
      return oyasumiJsonResponse_({
        status: 'ok',
        sheetName: cfg.TARGET_SHEET_NAME,
        timezone: cfg.TIMEZONE,
        count: 0,
        records: [],
      });
    }

    const values = sheet.getRange(2, 1, lastRow - 1, cfg.HEADERS.length).getValues();
    const records = [];

    for (let i = 0; i < values.length; i++) {
      const row = values[i];
      const dateStr = oyasumiNormalizeDate_(row[0]);
      if (!dateStr) continue;

      records.push({
        date: dateStr,
        sleepScore: oyasumiToNumberOrNull_(row[1]),
        totalMinutes: oyasumiToNumberOrNull_(row[2]) || 0,
        deepMinutes: oyasumiToNumberOrNull_(row[3]) || 0,
        lightMinutes: oyasumiToNumberOrNull_(row[4]) || 0,
        remMinutes: oyasumiToNumberOrNull_(row[5]) || 0,
        awakeMinutes: oyasumiToNumberOrNull_(row[6]) || 0,
        avgHr: oyasumiToNumberOrNull_(row[7]),
        restingHr: oyasumiToNumberOrNull_(row[8]),
        avgSpo2: oyasumiToNumberOrNull_(row[9]),
        sleepStart: oyasumiNormalizeTime_(row[10]),
        sleepEnd: oyasumiNormalizeTime_(row[11]),
        note: row[12] === null || row[12] === undefined ? '' : String(row[12]).trim(),
      });
    }

    records.sort((a, b) => (a.date < b.date ? 1 : a.date > b.date ? -1 : 0));

    return oyasumiJsonResponse_({
      status: 'ok',
      sheetName: cfg.TARGET_SHEET_NAME,
      timezone: cfg.TIMEZONE,
      count: records.length,
      records: records,
    });
  } catch (err) {
    return oyasumiJsonResponse_({
      status: 'error',
      message: `Lỗi doGet: ${err && err.message ? err.message : String(err)}`,
    });
  }
}

/**
 * POST: Nhận `{ sheetName: "RAW_DATA", records: [...] }` từ sync.py.
 * - Kiểm tra cột date (A2:A):
 *   + Nếu ngày đã tồn tại -> UPDATE dòng đó (giữ nguyên cột note nếu bản ghi mới để trống note).
 *   + Nếu chưa tồn tại    -> APPEND dòng mới vào cuối bảng.
 */
function doPost(e) {
  const cfg = OYASUMI_RAW_CONFIG;
  const lock = LockService.getScriptLock();

  try {
    lock.waitLock(25000);

    if (!e || !e.postData || !e.postData.contents) {
      return oyasumiJsonResponse_({
        status: 'error',
        message: 'Thiếu dữ liệu JSON trong request body.',
      });
    }

    const payload = JSON.parse(e.postData.contents);

    // Action 1: Tạo / cập nhật sự kiện nhắc giờ ngủ trên Google Calendar
    if (payload.action === 'sync_bedtime_reminder') {
      return oyasumiSyncBedtimeReminder_(payload);
    }

    // Action 2 (mặc định): Đồng bộ dữ liệu giấc ngủ vào tab RAW_DATA
    const requestedSheet = payload.sheetName
      ? String(payload.sheetName).trim()
      : cfg.TARGET_SHEET_NAME;

    if (requestedSheet !== cfg.TARGET_SHEET_NAME) {
      return oyasumiJsonResponse_({
        status: 'error',
        message: `Chỉ được phép ghi vào tab "${cfg.TARGET_SHEET_NAME}", từ chối "${requestedSheet}".`,
      });
    }

    let records = [];
    if (Array.isArray(payload.records)) {
      records = payload.records;
    } else if (Array.isArray(payload)) {
      records = payload;
    } else if (payload.date) {
      records = [payload];
    }

    if (records.length === 0) {
      return oyasumiJsonResponse_({
        status: 'ok',
        sheetName: cfg.TARGET_SHEET_NAME,
        inserted: 0,
        updated: 0,
        skipped: 0,
        message: 'Không có bản ghi nào cần đồng bộ.',
      });
    }

    const sheet = oyasumiGetRawDataSheet_();
    const lastRow = sheet.getLastRow();

    const existingByDate = {};
    if (lastRow >= 2) {
      const dateValues = sheet.getRange(2, 1, lastRow - 1, 1).getValues();
      const noteValues = sheet.getRange(2, cfg.HEADERS.length, lastRow - 1, 1).getValues();

      for (let i = 0; i < dateValues.length; i++) {
        const dateKey = oyasumiNormalizeDate_(dateValues[i][0]);
        if (dateKey && !existingByDate[dateKey]) {
          existingByDate[dateKey] = {
            rowNumber: i + 2,
            note:
              noteValues[i][0] === null || noteValues[i][0] === undefined
                ? ''
                : String(noteValues[i][0]).trim(),
          };
        }
      }
    }

    let updated = 0;
    let inserted = 0;
    let skipped = 0;
    const rowsToAppend = [];
    const seenNewDates = {};

    for (let i = 0; i < records.length; i++) {
      const rec = records[i];
      if (!rec || typeof rec !== 'object') {
        skipped++;
        continue;
      }

      const dateKey = oyasumiNormalizeDate_(rec.date);
      if (!dateKey) {
        skipped++;
        continue;
      }

      const incomingNote =
        rec.note === null || rec.note === undefined ? '' : String(rec.note).trim();

      if (existingByDate[dateKey]) {
        const target = existingByDate[dateKey];
        const finalNote = incomingNote !== '' ? incomingNote : target.note;
        const rowData = oyasumiBuildRow_(rec, dateKey, finalNote);
        sheet.getRange(target.rowNumber, 1, 1, cfg.HEADERS.length).setValues([rowData]);
        sheet.getRange(target.rowNumber, 1).setNumberFormat('@');
        sheet.getRange(target.rowNumber, 11, 1, 2).setNumberFormat('@');
        target.note = finalNote;
        updated++;
      } else if (seenNewDates[dateKey] !== undefined) {
        const idx = seenNewDates[dateKey];
        const prevNote = rowsToAppend[idx][12];
        const finalNote = incomingNote !== '' ? incomingNote : prevNote;
        rowsToAppend[idx] = oyasumiBuildRow_(rec, dateKey, finalNote);
      } else {
        seenNewDates[dateKey] = rowsToAppend.length;
        rowsToAppend.push(oyasumiBuildRow_(rec, dateKey, incomingNote));
        inserted++;
      }
    }

    if (rowsToAppend.length > 0) {
      const startRow = Math.max(2, sheet.getLastRow() + 1);
      sheet.getRange(startRow, 1, rowsToAppend.length, cfg.HEADERS.length).setValues(rowsToAppend);
      sheet.getRange(startRow, 1, rowsToAppend.length, 1).setNumberFormat('@');
      sheet.getRange(startRow, 11, rowsToAppend.length, 2).setNumberFormat('@');
    }

    return oyasumiJsonResponse_({
      status: 'ok',
      sheetName: cfg.TARGET_SHEET_NAME,
      inserted: inserted,
      updated: updated,
      skipped: skipped,
      message: `Đồng bộ RAW_DATA hoàn tất: thêm mới ${inserted}, cập nhật ${updated}, bỏ qua ${skipped}.`,
    });
  } catch (err) {
    return oyasumiJsonResponse_({
      status: 'error',
      message: `Lỗi doPost: ${err && err.message ? err.message : String(err)}`,
    });
  } finally {
    try {
      lock.releaseLock();
    } catch (_) {
      // Ignore if lock was not acquired
    }
  }
}

function oyasumiComputeReminderMinutes_(startTime, reminderTimeStr) {
  const cfg = OYASUMI_RAW_CONFIG;
  const hhmm = oyasumiNormalizeTime_(reminderTimeStr || cfg.DEFAULT_REMINDER_TIME) || '21:00';
  const startDateStr = Utilities.formatDate(startTime, cfg.TIMEZONE, 'yyyy-MM-dd');
  const startHour = Number(Utilities.formatDate(startTime, cfg.TIMEZONE, 'H'));
  let reminderDate = new Date(`${startDateStr}T${hhmm}:00+07:00`);
  if (isNaN(reminderDate.getTime())) {
    reminderDate = new Date(`${startDateStr}T21:00:00+07:00`);
  }
  if (startHour < 12) {
    reminderDate = new Date(reminderDate.getTime() - 24 * 60 * 60 * 1000);
  }
  return Math.max(0, Math.round((startTime.getTime() - reminderDate.getTime()) / 60000));
}

function oyasumiSyncBedtimeReminder_(payload) {
  const cfg = OYASUMI_RAW_CONFIG;
  const cal = CalendarApp.getDefaultCalendar();
  const title = payload.title ? String(payload.title).trim() : cfg.CALENDAR_EVENT_TITLE;
  const reminderTime = payload.reminderTime
    ? oyasumiNormalizeTime_(payload.reminderTime)
    : cfg.DEFAULT_REMINDER_TIME;
  const durationMinutes =
    payload.durationMinutes !== undefined && !isNaN(Number(payload.durationMinutes))
      ? Math.max(15, Number(payload.durationMinutes))
      : 30;

  let startTime = null;
  let endTime = null;

  if (payload.startIso) {
    startTime = new Date(payload.startIso);
  } else if (payload.date && payload.bedtime) {
    const dateStr = oyasumiNormalizeDate_(payload.date);
    const timeStr = oyasumiNormalizeTime_(payload.bedtime);
    if (dateStr && timeStr) {
      startTime = new Date(`${dateStr}T${timeStr}:00+07:00`);
    }
  }

  if (!startTime || isNaN(startTime.getTime())) {
    return oyasumiJsonResponse_({
      status: 'error',
      action: 'sync_bedtime_reminder',
      message: 'Thiếu hoặc sai định dạng thời gian (cần startIso hoặc date + bedtime HH:MM).',
    });
  }

  const reminderMinutes =
    payload.reminderMinutes !== undefined && !isNaN(Number(payload.reminderMinutes))
      ? Math.max(0, Number(payload.reminderMinutes))
      : oyasumiComputeReminderMinutes_(startTime, reminderTime);

  if (payload.endIso) {
    endTime = new Date(payload.endIso);
  }
  if (!endTime || isNaN(endTime.getTime()) || endTime <= startTime) {
    endTime = new Date(startTime.getTime() + durationMinutes * 60 * 1000);
  }

  const descriptionParts = [];
  if (payload.description) {
    descriptionParts.push(String(payload.description).trim());
  } else {
    if (payload.bedtime) descriptionParts.push(`Recommended Bedtime: ${oyasumiNormalizeTime_(payload.bedtime)}`);
    if (payload.waketime) descriptionParts.push(`Recommended Wake: ${oyasumiNormalizeTime_(payload.waketime)}`);
    if (payload.cycles) descriptionParts.push(`Target: ${payload.cycles} cycles (90m each)`);
    if (payload.sleepDebt) descriptionParts.push(`7D Sleep Debt: ${payload.sleepDebt}`);
    descriptionParts.push(`Daily Reminder: ${reminderTime} (${cfg.TIMEZONE})`);
    descriptionParts.push('Auto-synced by OYASUMI TRACKLOG');
  }
  const description = descriptionParts.join('\n');

  // Tìm sự kiện "Oyasumi Bedtime" đã tồn tại trong ±12 giờ quanh startTime để cập nhật (không tạo trùng)
  const searchStart = new Date(startTime.getTime() - 12 * 60 * 60 * 1000);
  const searchEnd = new Date(startTime.getTime() + 12 * 60 * 60 * 1000);
  const existingEvents = cal.getEvents(searchStart, searchEnd).filter((ev) => ev.getTitle() === title);

  let event;
  let mode = 'created';

  if (existingEvents.length > 0) {
    event = existingEvents[0];
    event.setTime(startTime, endTime);
    event.setDescription(description);
    event.removeAllReminders();
    event.addPopupReminder(reminderMinutes);
    // Xóa các bản trùng nếu có
    for (let i = 1; i < existingEvents.length; i++) {
      existingEvents[i].deleteEvent();
    }
    mode = 'updated';
  } else {
    event = cal.createEvent(title, startTime, endTime, { description: description });
    event.removeAllReminders();
    event.addPopupReminder(reminderMinutes);
  }

  return oyasumiJsonResponse_({
    status: 'ok',
    action: 'sync_bedtime_reminder',
    mode: mode,
    eventId: event.getId(),
    title: title,
    startTime: Utilities.formatDate(startTime, cfg.TIMEZONE, "yyyy-MM-dd'T'HH:mm:ssXXX"),
    endTime: Utilities.formatDate(endTime, cfg.TIMEZONE, "yyyy-MM-dd'T'HH:mm:ssXXX"),
    reminderTime: reminderTime,
    reminderMinutes: reminderMinutes,
    message: `Đã ${mode === 'updated' ? 'cập nhật' : 'tạo mới'} sự kiện "${title}".`,
  });
}

function oyasumiGetRawDataSheet_() {
  const cfg = OYASUMI_RAW_CONFIG;
  const ss = SpreadsheetApp.openById(cfg.SPREADSHEET_ID);
  const sheet = ss.getSheetByName(cfg.TARGET_SHEET_NAME);
  if (!sheet) {
    throw new Error(`Không tìm thấy tab "${cfg.TARGET_SHEET_NAME}" trong OYASUMI TRACKLOG.`);
  }
  return sheet;
}

function oyasumiBuildRow_(rec, dateKey, finalNote) {
  return [
    dateKey,
    oyasumiToCellValue_(rec.sleepScore),
    oyasumiToCellValue_(rec.totalMinutes),
    oyasumiToCellValue_(rec.deepMinutes),
    oyasumiToCellValue_(rec.lightMinutes),
    oyasumiToCellValue_(rec.remMinutes),
    oyasumiToCellValue_(rec.awakeMinutes),
    oyasumiToCellValue_(rec.avgHr),
    oyasumiToCellValue_(rec.restingHr),
    oyasumiToCellValue_(rec.avgSpo2),
    oyasumiNormalizeTime_(rec.sleepStart),
    oyasumiNormalizeTime_(rec.sleepEnd),
    finalNote,
  ];
}

function oyasumiNormalizeDate_(value) {
  if (value === null || value === undefined || value === '') return '';

  if (value instanceof Date && !isNaN(value.getTime())) {
    return Utilities.formatDate(value, OYASUMI_RAW_CONFIG.TIMEZONE, 'yyyy-MM-dd');
  }

  const str = String(value).trim();
  const isoMatch = str.match(/^(\d{4})-(\d{2})-(\d{2})/);
  if (isoMatch) {
    return `${isoMatch[1]}-${isoMatch[2]}-${isoMatch[3]}`;
  }

  return '';
}

function oyasumiNormalizeTime_(value) {
  if (value === null || value === undefined || value === '') return '';

  if (value instanceof Date && !isNaN(value.getTime())) {
    return Utilities.formatDate(value, OYASUMI_RAW_CONFIG.TIMEZONE, 'HH:mm');
  }

  const str = String(value).trim();
  const match = str.match(/^(\d{1,2}):(\d{2})/);
  if (match) {
    const hh = match[1].length === 1 ? `0${match[1]}` : match[1];
    return `${hh}:${match[2]}`;
  }

  return str;
}

function oyasumiToCellValue_(val) {
  if (val === null || val === undefined || val === '') return '';
  const num = Number(val);
  return isNaN(num) ? '' : num;
}

function oyasumiToNumberOrNull_(val) {
  if (val === null || val === undefined || val === '') return null;
  const num = Number(val);
  return isNaN(num) ? null : num;
}

function oyasumiJsonResponse_(obj) {
  return ContentService.createTextOutput(JSON.stringify(obj)).setMimeType(
    ContentService.MimeType.JSON
  );
}
