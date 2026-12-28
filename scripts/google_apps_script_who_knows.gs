/**
 * סנכרון משותף חי של לוח "מי יודע" + אימות קוד אישי (PIN) בצד השרת.
 * Google Apps Script + Google Sheets (חינם לחלוטין).
 *
 * לשונית 1: "מי יודע" — עמודות: alert_id | role | status | note | updated_at | confirmed_by
 * לשונית 2: "הרשאות"  — עמודות: role | name | pin
 *
 * כלל אבטחה: הגיליון מיועד לסטטוס תפעולי בלבד (אישור קריאה / בבדיקה פנימית / לא רלוונטי).
 * חל איסור להזין בו שמות יבואנים, ח.פ או מספרי תיקים מש.ה.מ.
 */

const WHO_SHEET = "מי יודע";
const WHO_HEADERS = ["alert_id", "role", "status", "note", "updated_at", "confirmed_by"];
const AUTH_SHEET = "הרשאות";
const AUTH_HEADERS = ["role", "name", "pin"];

function getOrCreateSheet(name, headers) {
  const ss = SpreadsheetApp.getActiveSpreadsheet();
  let sh = ss.getSheetByName(name);
  if (!sh) {
    sh = ss.insertSheet(name);
    sh.appendRow(headers);
    sh.setFrozenRows(1);
    sh.setRightToLeft(true);
  }
  return sh;
}

function verifyPin(role, pin) {
  const targetRole = String(role || "").trim();
  const inputPin = String(pin || "").trim();
  if (!targetRole || !inputPin) return { valid: false };

  const sh = getOrCreateSheet(AUTH_SHEET, AUTH_HEADERS);
  const values = sh.getDataRange().getValues();
  for (let i = 1; i < values.length; i++) {
    const rowRole = String(values[i][0] || "").trim();
    const rowName = String(values[i][1] || "").trim();
    const rowPin = String(values[i][2] || "").trim();
    if (rowRole === targetRole && rowPin && rowPin === inputPin) {
      return { valid: true, name: rowName || rowRole };
    }
  }
  return { valid: false };
}

function jsonOut(obj) {
  return ContentService
    .createTextOutput(JSON.stringify(obj))
    .setMimeType(ContentService.MimeType.JSON);
}

function doGet() {
  const sh = getOrCreateSheet(WHO_SHEET, WHO_HEADERS);
  const values = sh.getDataRange().getValues();
  const state = {};
  for (let i = 1; i < values.length; i++) {
    const [alertId, role, status, note, updatedAt, confirmedBy] = values[i];
    if (!alertId || !role) continue;
    if (!state[alertId]) state[alertId] = {};
    state[alertId][role] = {
      status: String(status || ""),
      note: String(note || ""),
      updated_at: String(updatedAt || ""),
      confirmed_by: String(confirmedBy || role)
    };
  }
  // Never return PIN codes!
  return jsonOut({ ok: true, state });
}

function doPost(e) {
  const lock = LockService.getScriptLock();
  lock.waitLock(10000);
  try {
    const body = JSON.parse((e && e.postData && e.postData.contents) || "{}");
    const alertId = String(body.alert_id || "").trim();
    const role = String(body.role || "").trim();
    const pin = String(body.pin || "").trim();
    const status = String(body.status || "").trim();
    const note = String(body.note || "").trim().slice(0, 200);

    if (!alertId || !role || !status) {
      return jsonOut({ ok: false, error: "missing_fields" });
    }

    const auth = verifyPin(role, pin);
    if (!auth.valid) {
      return jsonOut({ ok: false, error: "invalid_pin" });
    }

    const sh = getOrCreateSheet(WHO_SHEET, WHO_HEADERS);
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
      sh.getRange(updatedRow, 3, 1, 4).setValues([[status, note, now, auth.name]]);
    } else {
      sh.appendRow([alertId, role, status, note, now, auth.name]);
    }

    return jsonOut({ ok: true, updated_at: now, confirmed_by: auth.name });
  } catch (err) {
    return jsonOut({ ok: false, error: String(err) });
  } finally {
    lock.releaseLock();
  }
}
