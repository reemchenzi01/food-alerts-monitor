/**
 * סנכרון משותף חי של לוח "מי יודע" + אימות קוד אישי (PIN) + טלמטריה ותצוגת על למנהל טכני.
 * Google Apps Script + Google Sheets (גרסה 5 — חינם לחלוטין).
 *
 * לשונית 1: "מי יודע"      — עמודות: alert_id | role | status | note | updated_at | confirmed_by | recommendation
 * לשונית 2: "הרשאות"       — עמודות: role | name | pin
 * לשונית 3: "יומן פעילות"  — עמודות: timestamp | event_type | role | alert_id | detail | device
 */

const WHO_SHEET = "מי יודע";
const WHO_HEADERS = ["alert_id", "role", "status", "note", "updated_at", "confirmed_by", "recommendation"];
const AUTH_SHEET = "הרשאות";
const AUTH_HEADERS = ["role", "name", "pin"];
const LOG_SHEET = "יומן פעילות";
const LOG_HEADERS = ["timestamp", "event_type", "role", "alert_id", "detail", "device"];
const ALLOWED_EVENTS = {
  page_view: true,
  role_change: true,
  filter_click: true,
  source_link_click: true,
  export_click: true,
  system_error: true
};

function nowIL() {
  return Utilities.formatDate(new Date(), "Asia/Jerusalem", "dd/MM/yyyy HH:mm");
}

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

function appendLog(eventType, role, alertId, detail, device) {
  try {
    const sh = getOrCreateSheet(LOG_SHEET, LOG_HEADERS);
    sh.appendRow([
      nowIL(),
      String(eventType || "").slice(0, 40),
      String(role || "").slice(0, 60),
      String(alertId || "").slice(0, 80),
      String(detail || "").slice(0, 180),
      String(device || "").slice(0, 40)
    ]);
    // Keep sheet lean & fast forever
    const lastRow = sh.getLastRow();
    if (lastRow > 2500) {
      sh.deleteRows(2, 500);
    }
  } catch (e) {
    // Non-blocking telemetry
  }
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

function parseILDate(str) {
  // Format: dd/MM/yyyy HH:mm
  const s = String(str || "").trim();
  const m = s.match(/^(\d{2})\/(\d{2})\/(\d{4})\s+(\d{2}):(\d{2})/);
  if (!m) return null;
  return new Date(Number(m[3]), Number(m[2]) - 1, Number(m[1]), Number(m[4]), Number(m[5]));
}

function buildAdminStats() {
  const whoSh = getOrCreateSheet(WHO_SHEET, WHO_HEADERS);
  const authSh = getOrCreateSheet(AUTH_SHEET, AUTH_HEADERS);
  const logSh = getOrCreateSheet(LOG_SHEET, LOG_HEADERS);

  const authVals = authSh.getDataRange().getValues();
  const configuredRoles = [];
  const byRole = {
    "אורח": { visits: 0, read: 0, check: 0, irrel: 0, source_clicks: 0 }
  };
  for (let i = 1; i < authVals.length; i++) {
    const r = String(authVals[i][0] || "").trim();
    const n = String(authVals[i][1] || "").trim();
    if (!r) continue;
    configuredRoles.push({ role: r, name: n || r });
    if (r !== "מנהל טכני") {
      byRole[r] = { visits: 0, read: 0, check: 0, irrel: 0, source_clicks: 0 };
    }
  }

  const whoVals = whoSh.getDataRange().getValues();
  const whoRows = [];
  for (let i = 1; i < whoVals.length; i++) {
    const [alertId, role, status, note, updatedAt, confirmedBy, recommendation] = whoVals[i];
    if (!alertId || !role) continue;
    const rStr = String(role);
    const sStr = String(status || "");
    whoRows.push({
      alert_id: String(alertId),
      role: rStr,
      status: sStr,
      note: String(note || ""),
      updated_at: String(updatedAt || ""),
      confirmed_by: String(confirmedBy || rStr),
      recommendation: String(recommendation || "")
    });
    if (!byRole[rStr]) byRole[rStr] = { visits: 0, read: 0, check: 0, irrel: 0, source_clicks: 0 };
    if (sStr === "read") byRole[rStr].read++;
    else if (sStr === "check") byRole[rStr].check++;
    else if (sStr === "irrel") byRole[rStr].irrel++;
  }

  const logVals = logSh.getDataRange().getValues();
  const now = new Date();
  const ms24h = 24 * 60 * 60 * 1000;
  const ms7d = 7 * ms24h;

  let totalVisits = 0;
  let visits24h = 0;
  let visits7d = 0;
  let totalSourceClicks = 0;
  let totalExports = 0;
  let pinFails = 0;
  let systemErrors = 0;
  let mobileCount = 0;
  let desktopCount = 0;

  const recentLogs = [];
  for (let i = logVals.length - 1; i >= 1; i--) {
    const [ts, evType, role, alertId, detail, device] = logVals[i];
    const tsStr = String(ts || "");
    const evStr = String(evType || "");
    const rStr = String(role || "");
    const devStr = String(device || "");

    const dt = ts instanceof Date ? ts : parseILDate(tsStr);
    const age = dt ? (now.getTime() - dt.getTime()) : null;

    if (evStr === "page_view") {
      totalVisits++;
      if (age !== null && age <= ms24h) visits24h++;
      if (age !== null && age <= ms7d) visits7d++;
      if (devStr === "מובייל") mobileCount++;
      else desktopCount++;
      if (byRole[rStr]) byRole[rStr].visits++;
    } else if (evStr === "source_link_click") {
      totalSourceClicks++;
      if (byRole[rStr]) byRole[rStr].source_clicks++;
    } else if (evStr === "export_click") {
      totalExports++;
    } else if (evStr === "pin_fail") {
      pinFails++;
    } else if (evStr === "system_error") {
      systemErrors++;
    }

    if (recentLogs.length < 35) {
      recentLogs.push({
        timestamp: ts instanceof Date ? Utilities.formatDate(ts, "Asia/Jerusalem", "dd/MM/yyyy HH:mm") : tsStr,
        event_type: evStr,
        role: rStr,
        alert_id: String(alertId || ""),
        detail: String(detail || ""),
        device: devStr
      });
    }
  }

  return {
    total_visits: totalVisits,
    visits_24h: visits24h,
    visits_7d: visits7d,
    total_source_clicks: totalSourceClicks,
    total_exports: totalExports,
    pin_fails: pinFails,
    system_errors: systemErrors,
    by_device: { mobile: mobileCount, desktop: desktopCount },
    by_role: byRole,
    configured_roles: configuredRoles,
    who_rows: whoRows.reverse(),
    recent_logs: recentLogs
  };
}

function doGet() {
  const sh = getOrCreateSheet(WHO_SHEET, WHO_HEADERS);
  const values = sh.getDataRange().getValues();
  const state = {};
  for (let i = 1; i < values.length; i++) {
    const [alertId, role, status, note, updatedAt, confirmedBy, recommendation] = values[i];
    if (!alertId || !role) continue;
    if (!state[alertId]) state[alertId] = {};
    state[alertId][role] = {
      status: String(status || ""),
      note: String(note || ""),
      updated_at: String(updatedAt || ""),
      confirmed_by: String(confirmedBy || role),
      recommendation: String(recommendation || "")
    };
  }
  return jsonOut({ ok: true, state });
}

function doPost(e) {
  const lock = LockService.getScriptLock();
  lock.waitLock(10000);
  try {
    const body = JSON.parse((e && e.postData && e.postData.contents) || "{}");
    const action = String(body.action || "update_status").trim();

    if (action === "log_event") {
      const evType = String(body.event_type || "").trim();
      if (!ALLOWED_EVENTS[evType]) {
        return jsonOut({ ok: false, error: "disallowed_event" });
      }
      appendLog(evType, body.role || "", body.alert_id || "", body.detail || "", body.device || "");
      return jsonOut({ ok: true });
    }

    if (action === "verify_pin") {
      const role = String(body.role || "").trim();
      const pin = String(body.pin || "").trim();
      const auth = verifyPin(role, pin);
      if (!auth.valid) {
        appendLog("pin_fail", role, "", "כניסה עם קוד שגוי", body.device || "");
        return jsonOut({ ok: false, error: "invalid_pin" });
      }
      appendLog("page_view", role, "", "כניסה מאומתת ללוח ההתרעות", body.device || "");
      return jsonOut({ ok: true, role, name: auth.name });
    }

    if (action === "admin_stats") {
      const auth = verifyPin("מנהל טכני", body.pin);
      if (!auth.valid) {
        appendLog("pin_fail", "מנהל טכני", "", "ניסיון כניסה שגוי לתצוגת על", body.device || "");
        return jsonOut({ ok: false, error: "invalid_pin" });
      }
      return jsonOut({ ok: true, stats: buildAdminStats() });
    }

    if (action === "admin_clear_row") {
      const auth = verifyPin("מנהל טכני", body.pin);
      if (!auth.valid) {
        appendLog("pin_fail", "מנהל טכני", body.alert_id || "", "ניסיון מחיקה עם קוד שגוי", body.device || "");
        return jsonOut({ ok: false, error: "invalid_pin" });
      }
      const targetId = String(body.alert_id || "").trim();
      const targetRole = String(body.role || "").trim();
      const sh = getOrCreateSheet(WHO_SHEET, WHO_HEADERS);
      const values = sh.getDataRange().getValues();
      let deleted = false;
      for (let i = values.length - 1; i >= 1; i--) {
        if (String(values[i][0]) === targetId && String(values[i][1]) === targetRole) {
          sh.deleteRow(i + 1);
          deleted = true;
        }
      }
      if (deleted) {
        appendLog("admin_clear_row", "מנהל טכני", targetId, "נמחקה שורת " + targetRole, body.device || "");
      }
      return jsonOut({ ok: true, deleted });
    }

    if (action === "save_recommendation") {
      const alertId = String(body.alert_id || "").trim();
      const role = String(body.role || "").trim();
      const pin = String(body.pin || "").trim();
      const recommendation = String(body.recommendation || "").trim().slice(0, 260);
      if (!alertId || !role || !recommendation) {
        return jsonOut({ ok: false, error: "missing_fields" });
      }
      const auth = verifyPin(role, pin);
      if (!auth.valid) {
        appendLog("pin_fail", role, alertId, "קוד אישי שגוי בשמירת המלצה", body.device || "");
        return jsonOut({ ok: false, error: "invalid_pin" });
      }
      const sh = getOrCreateSheet(WHO_SHEET, WHO_HEADERS);
      const values = sh.getDataRange().getValues();
      const stamp = nowIL();
      let updatedRow = -1;
      let existingStatus = "read";
      let existingNote = "";
      for (let i = 1; i < values.length; i++) {
        if (String(values[i][0]) === alertId && String(values[i][1]) === role) {
          updatedRow = i + 1;
          existingStatus = String(values[i][2] || "read");
          existingNote = String(values[i][3] || "");
          break;
        }
      }
      if (updatedRow > 0) {
        sh.getRange(updatedRow, 3, 1, 5).setValues([[existingStatus, existingNote, stamp, auth.name, recommendation]]);
      } else {
        sh.appendRow([alertId, role, "read", "", stamp, auth.name, recommendation]);
      }
      appendLog("recommendation_added", role, alertId, recommendation, body.device || "");
      return jsonOut({ ok: true, status: existingStatus, note: existingNote, recommendation, updated_at: stamp, confirmed_by: auth.name });
    }

    // Default: update_status
    const alertId = String(body.alert_id || "").trim();
    const role = String(body.role || "").trim();
    const pin = String(body.pin || "").trim();
    const status = String(body.status || "").trim();
    const note = String(body.note || "").trim().slice(0, 200);
    const hasRec = body.recommendation !== undefined;
    const incomingRec = hasRec ? String(body.recommendation || "").trim().slice(0, 260) : "";

    if (!alertId || !role || !status) {
      return jsonOut({ ok: false, error: "missing_fields" });
    }

    const auth = verifyPin(role, pin);
    if (!auth.valid) {
      appendLog("pin_fail", role, alertId, "קוד אישי שגוי", body.device || "");
      return jsonOut({ ok: false, error: "invalid_pin" });
    }

    const sh = getOrCreateSheet(WHO_SHEET, WHO_HEADERS);
    const values = sh.getDataRange().getValues();
    const stamp = nowIL();

    let updatedRow = -1;
    let existingRec = "";
    for (let i = 1; i < values.length; i++) {
      if (String(values[i][0]) === alertId && String(values[i][1]) === role) {
        updatedRow = i + 1;
        existingRec = String(values[i][6] || "");
        break;
      }
    }
    const finalRec = hasRec ? incomingRec : existingRec;

    if (updatedRow > 0) {
      sh.getRange(updatedRow, 3, 1, 5).setValues([[status, note, stamp, auth.name, finalRec]]);
    } else {
      sh.appendRow([alertId, role, status, note, stamp, auth.name, finalRec]);
    }

    appendLog("status_update", role, alertId, status + (note ? " | " + note : ""), body.device || "");
    return jsonOut({ ok: true, updated_at: stamp, confirmed_by: auth.name, recommendation: finalRec });
  } catch (err) {
    return jsonOut({ ok: false, error: String(err) });
  } finally {
    lock.releaseLock();
  }
}
