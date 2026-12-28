/**
 * סנכרון משותף חי של לוח "מי יודע" (חינם לחלוטין) — Google Apps Script + Google Sheets.
 *
 * הוראות הפעלה (3 דקות, פעם אחת בלבד):
 * 1. פתח גיליון גוגל חדש -> הרחבות (Extensions) -> Apps Script.
 * 2. הדבק את הקוד הזה ושמור.
 * 3. לחץ Deploy -> New deployment -> Web app:
 *    - Execute as: Me
 *    - Who has access: Anyone (או רק דומיין ארגוני אם עובדים ב-Google Workspace)
 *    העתק את כתובת ה-Web App והדבק בכפתור ההגדרות (גלגל שיניים) בלוח ההתרעות!
 *
 * כלל אבטחה: הגיליון מיועד לסטטוס תפעולי בלבד (אישור קריאה / בבדיקה פנימית / לא רלוונטי).
 * חל איסור להזין בו שמות יבואנים, ח.פ או מספרי תיקים מש.ה.מ.
 */

const SHEET_NAME = "מי יודע";
const HEADERS = ["alert_id", "role", "status", "note", "updated_at"];

function getOrCreateSheet() {
  const ss = SpreadsheetApp.getActiveSpreadsheet();
  let sh = ss.getSheetByName(SHEET_NAME);
  if (!sh) {
    sh = ss.insertSheet(SHEET_NAME);
    sh.appendRow(HEADERS);
    sh.setFrozenRows(1);
    sh.setRightToLeft(true);
  }
  return sh;
}

function doGet() {
  const sh = getOrCreateSheet();
  const values = sh.getDataRange().getValues();
  const state = {};
  for (let i = 1; i < values.length; i++) {
    const [alertId, role, status, note, updatedAt] = values[i];
    if (!alertId || !role) continue;
    if (!state[alertId]) state[alertId] = {};
    state[alertId][role] = {
      status: String(status || ""),
      note: String(note || ""),
      updated_at: String(updatedAt || "")
    };
  }
  return ContentService
    .createTextOutput(JSON.stringify({ ok: true, state }))
    .setMimeType(ContentService.MimeType.JSON);
}

function doPost(e) {
  const lock = LockService.getScriptLock();
  lock.waitLock(10000);
  try {
    const body = JSON.parse(e.postData.contents || "{}");
    const alertId = String(body.alert_id || "").trim();
    const role = String(body.role || "").trim();
    const status = String(body.status || "").trim();
    const note = String(body.note || "").trim().slice(0, 200);
    if (!alertId || !role || !status) {
      return ContentService
        .createTextOutput(JSON.stringify({ ok: false, error: "missing fields" }))
        .setMimeType(ContentService.MimeType.JSON);
    }

    const sh = getOrCreateSheet();
    const values = sh.getDataRange().getValues();
    const now = Utilities.formatDate(new Date(), "Asia/Jerusalem", "dd/MM/yyyy HH:mm");

    let updatedRow = -1;
    for (let i = 1; i < values.length; i++) {
      if (String(values[i][0]) === alertId && String(values[i][1]) === role) {
        updatedRow = i + 1;
        break;
      }
    }

    if (updatedRow > 0) {
      sh.getRange(updatedRow, 3, 1, 3).setValues([[status, note, now]]);
    } else {
      sh.appendRow([alertId, role, status, note, now]);
    }

    return ContentService
      .createTextOutput(JSON.stringify({ ok: true, updated_at: now }))
      .setMimeType(ContentService.MimeType.JSON);
  } finally {
    lock.releaseLock();
  }
}
