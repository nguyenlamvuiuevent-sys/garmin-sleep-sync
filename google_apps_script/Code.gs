/**
 * OYASUMI TRACKLOG — Garmin Connect Sleep Sync Webhook
 * Spreadsheet: https://docs.google.com/spreadsheets/d/1MGFj0ZvUCmj7nCsrJ5jMmn6I5IeKVp83-3F1Ikg--hk/edit
 */

const SPREADSHEET_ID = '1MGFj0ZvUCmj7nCsrJ5jMmn6I5IeKVp83-3F1Ikg--hk';

// Bảng màu chuẩn OYASUMI TRACKLOG
const COLORS = {
  ELITE_BLUE: '#0251B0',
  VOLT_LIME: '#D1FF42',
  COOL_BLUE: '#C7D1DD',
  ALERT_BG: '#FFE0E0',
  ALERT_TEXT: '#B00020',
};

/**
 * Kiểm tra trạng thái hoạt động của Webhook (GET).
 */
function doGet() {
  return createJsonResponse({
    status: 'ok',
    service: 'OYASUMI TRACKLOG - Garmin Sleep Sync Webhook',
    spreadsheet_id: SPREADSHEET_ID,
    timestamp: new Date().toISOString(),
  });
}

/**
 * Nhận JSON dữ liệu giấc ngủ từ sync.py (POST) và điền vào đúng ô ngày trong tab tháng.
 */
function doPost(e) {
  try {
    if (!e || !e.postData || !e.postData.contents) {
      return createJsonResponse({
        status: 'error',
        message: 'Thiếu dữ liệu JSON trong request body.',
      });
    }

    const data = JSON.parse(e.postData.contents);
    const parsedDate = parseIsoDate(data.date);
    if (!parsedDate) {
      return createJsonResponse({
        status: 'error',
        message: 'Trường date không hợp lệ (cần định dạng YYYY-MM-DD).',
      });
    }

    const tabName =
      (data.tab_name && String(data.tab_name).trim()) ||
      `T${parsedDate.month}_${parsedDate.year}`;

    const ss = SpreadsheetApp.openById(SPREADSHEET_ID);
    const sheet = ss.getSheetByName(tabName);
    if (!sheet) {
      return createJsonResponse({
        status: 'error',
        message: `Không tìm thấy tab "${tabName}" trong file OYASUMI TRACKLOG.`,
      });
    }

    const cellPos = findDateCellInWeeklyBlocks(sheet, parsedDate.day, parsedDate.month);
    if (!cellPos) {
      const ddMM = `${pad2(parsedDate.day)}/${pad2(parsedDate.month)}`;
      return createJsonResponse({
        status: 'error',
        message: `Không tìm thấy ô ngày "${ddMM}" trong các block "Lịch Ngủ Từ ..." tại tab "${tabName}".`,
      });
    }

    const foundRow = cellPos.row;
    const foundCol = cellPos.col;

    // Chuẩn hóa giá trị chỉ số
    const hasScore =
      data.sleep_score !== null &&
      data.sleep_score !== undefined &&
      data.sleep_score !== '' &&
      !isNaN(Number(data.sleep_score));
    const sleepScore = hasScore ? Number(data.sleep_score) : '';
    const totalHours = toNumberOrBlank(data.total_hours);
    const deepHours = toNumberOrBlank(data.deep_hours);
    const lightHours = toNumberOrBlank(data.light_hours);
    const remHours = toNumberOrBlank(data.rem_hours);
    const awakeMins = toNumberOrBlank(data.awake_mins);

    // Xác định trạng thái & màu sắc
    const statusInfo = evaluateSleepStatus(hasScore ? sleepScore : -1, Number(totalHours) || 0);

    // Điền 7 dòng chỉ số đầu tiên (foundRow + 2 đến foundRow + 8)
    sheet.getRange(foundRow + 2, foundCol).setValue(sleepScore);    // ĐIỂM NGỦ
    sheet.getRange(foundRow + 3, foundCol).setValue(totalHours);    // TỔNG GIỜ
    sheet.getRange(foundRow + 4, foundCol).setValue(deepHours);     // NGỦ SÂU (h)
    sheet.getRange(foundRow + 5, foundCol).setValue(lightHours);    // NGỦ NÔNG (h)
    sheet.getRange(foundRow + 6, foundCol).setValue(remHours);      // REM (h)
    sheet.getRange(foundRow + 7, foundCol).setValue(awakeMins);     // THỨC (phút)

    const statusCell = sheet.getRange(foundRow + 8, foundCol);      // TRẠNG THÁI
    statusCell
      .setValue(statusInfo.label)
      .setBackground(statusInfo.bg)
      .setFontColor(statusInfo.fg)
      .setFontWeight('bold');

    // Dòng GHI CHÚ (foundRow + 9): tuyệt đối giữ lại ghi chú tay nếu đã có
    const noteCell = sheet.getRange(foundRow + 9, foundCol);
    const existingNote = String(noteCell.getValue() || '').trim();
    const incomingNote = String(data.note || '').trim();
    if (existingNote === '' && incomingNote !== '') {
      noteCell.setValue(incomingNote);
    }

    const colLetter = columnToLetter(foundCol);
    return createJsonResponse({
      status: 'ok',
      message: `Đã cập nhật ngày ${data.date} tại ${tabName}!${colLetter}${foundRow} (${statusInfo.label}).`,
      tab_name: tabName,
      cell: `${colLetter}${foundRow}`,
      sleep_status: statusInfo.label,
    });
  } catch (err) {
    return createJsonResponse({
      status: 'error',
      message: `Lỗi xử lý Apps Script: ${err && err.message ? err.message : String(err)}`,
    });
  }
}

/**
 * Tìm tọa độ ô ngày (dd/MM) nằm trong các block tuần bắt đầu bằng "Lịch Ngủ Từ ..." (cột B:H).
 */
function findDateCellInWeeklyBlocks(sheet, targetDay, targetMonth) {
  const lastRow = sheet.getLastRow();
  if (lastRow < 2) return null;

  const numCols = Math.min(8, Math.max(8, sheet.getLastColumn()));
  const range = sheet.getRange(1, 1, lastRow, numCols);
  const rawValues = range.getValues();
  const displayValues = range.getDisplayValues();

  const targetPadded = `${pad2(targetDay)}/${pad2(targetMonth)}`;
  const targetShort = `${targetDay}/${targetMonth}`;

  for (let r = 0; r < lastRow; r++) {
    const colAText = String(displayValues[r][0] || '').trim();
    if (!colAText.toLowerCase().startsWith('lịch ngủ từ')) {
      continue;
    }

    // Dòng Ngày nằm ngay dưới dòng "Lịch Ngủ Từ ..." (kiểm tra r + 1, dự phòng r + 2)
    const candidateRows = [r + 1, r + 2].filter((idx) => idx < lastRow);
    for (let i = 0; i < candidateRows.length; i++) {
      const dateRowIdx = candidateRows[i];
      for (let c = 1; c <= 7; c++) {
        // Cột B..H tương ứng chỉ số 1..7
        const rawVal = rawValues[dateRowIdx][c];
        const dispVal = String(displayValues[dateRowIdx][c] || '').trim();

        if (isMatchingDayMonth(rawVal, dispVal, targetDay, targetMonth, targetPadded, targetShort)) {
          return { row: dateRowIdx + 1, col: c + 1 };
        }
      }
    }
  }

  return null;
}

/**
 * So khớp ô ngày dù lưu dạng chuỗi (dd/MM, d/M) hay đối tượng Date của Google Sheets.
 */
function isMatchingDayMonth(rawVal, dispVal, targetDay, targetMonth, targetPadded, targetShort) {
  if (dispVal === targetPadded || dispVal === targetShort) {
    return true;
  }

  if (rawVal instanceof Date && !isNaN(rawVal.getTime())) {
    const tz = Session.getScriptTimeZone() || 'Asia/Ho_Chi_Minh';
    const formatted = Utilities.formatDate(rawVal, tz, 'dd/MM');
    if (formatted === targetPadded) {
      return true;
    }
  }

  // Kiểm tra chuỗi có dạng dd/MM/yyyy hoặc dd-MM
  const match = dispVal.match(/^(\d{1,2})[\/\-](\d{1,2})(?:[\/\-]\d{2,4})?$/);
  if (match) {
    const d = parseInt(match[1], 10);
    const m = parseInt(match[2], 10);
    if (d === targetDay && m === targetMonth) {
      return true;
    }
  }

  return false;
}

/**
 * Phân loại TRẠNG THÁI giấc ngủ và trả về màu nền/chữ chuẩn bảng màu.
 */
function evaluateSleepStatus(score, totalHours) {
  if (score >= 80 || totalHours >= 7) {
    return {
      label: 'Đủ giấc',
      bg: COLORS.VOLT_LIME,
      fg: COLORS.ELITE_BLUE,
    };
  }
  if (score >= 60 || totalHours >= 5.5) {
    return {
      label: 'Tạm ổn',
      bg: COLORS.COOL_BLUE,
      fg: COLORS.ELITE_BLUE,
    };
  }
  return {
    label: 'Thiếu ngủ',
    bg: COLORS.ALERT_BG,
    fg: COLORS.ALERT_TEXT,
  };
}

function parseIsoDate(dateStr) {
  if (!dateStr) return null;
  const match = String(dateStr).trim().match(/^(\d{4})-(\d{2})-(\d{2})$/);
  if (!match) return null;
  return {
    year: parseInt(match[1], 10),
    month: parseInt(match[2], 10),
    day: parseInt(match[3], 10),
  };
}

function toNumberOrBlank(val) {
  if (val === null || val === undefined || val === '' || isNaN(Number(val))) {
    return '';
  }
  return Number(val);
}

function pad2(num) {
  return num < 10 ? `0${num}` : `${num}`;
}

function columnToLetter(col) {
  let temp;
  let letter = '';
  while (col > 0) {
    temp = (col - 1) % 26;
    letter = String.fromCharCode(temp + 65) + letter;
    col = (col - temp - 1) / 26;
  }
  return letter;
}

function createJsonResponse(obj) {
  return ContentService.createTextOutput(JSON.stringify(obj)).setMimeType(
    ContentService.MimeType.JSON
  );
}
