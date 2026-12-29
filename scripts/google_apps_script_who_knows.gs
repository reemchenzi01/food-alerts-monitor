/**
 * סנכרון משותף חי של לוח "מי יודע" + אימות קוד אישי (PIN) + טלמטריה ותצוגת על למנהל טכני.
 * Google Apps Script + Google Sheets (גרסה 6 — חינם לחלוטין).
 *
 * לשונית 1: "מי יודע"      — עמודות: alert_id | role | status | note | updated_at | confirmed_by | recommendation
 * לשונית 2: "הרשאות"       — עמודות: role | name | pin | email | digest_mode
 * לשונית 3: "יומן פעילות"  — עמודות: timestamp | event_type | role | alert_id | detail | device
 */

const WHO_SHEET = "מי יודע";
const WHO_HEADERS = ["alert_id", "role", "status", "note", "updated_at", "confirmed_by", "recommendation"];
const AUTH_SHEET = "הרשאות";
const AUTH_HEADERS = ["role", "name", "pin", "email", "digest_mode"];
const LOG_SHEET = "יומן פעילות";
const LOG_HEADERS = ["timestamp", "event_type", "role", "alert_id", "detail", "device"];
const ALERTS_JSON_URL = "https://reemchenzi01.github.io/food-alerts-monitor/data/alerts.json";
const DASHBOARD_URL = "https://reemchenzi01.github.io/food-alerts-monitor/";
const ALLOWED_SENDER_EMAIL = "ayelet.hen96@gmail.com";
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

function escapeHtmlGas(str) {
  return String(str || "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function setupDailyDigestTrigger() {
  const eff = String(Session.getEffectiveUser().getEmail() || "").trim().toLowerCase();
  if (eff && eff !== ALLOWED_SENDER_EMAIL) {
    throw new Error("חסימת אבטחה: מותר להתקין ולהריץ מייל יומי אך ורק מחשבון " + ALLOWED_SENDER_EMAIL + " (חשבון פעיל כרגע: " + eff + ")");
  }
  const existing = ScriptApp.getProjectTriggers();
  for (let i = 0; i < existing.length; i++) {
    if (existing[i].getHandlerFunction() === "sendDailyDigest") {
      ScriptApp.deleteTrigger(existing[i]);
    }
  }
  ScriptApp.newTrigger("sendDailyDigest")
    .timeBased()
    .everyDays(1)
    .atHour(7)
    .inTimezone("Asia/Jerusalem")
    .create();
  Logger.log("Daily digest trigger installed (07:00-08:00 Asia/Jerusalem)");
}

function buildDigestHtml(payload, role, name, pendingRedCount, redAlerts, recentAlerts, isTest) {
  const meta = payload.meta || {};
  const counts = meta.counts || {};
  const alerts = payload.alerts || [];
  const todayStr = Utilities.formatDate(new Date(), "Asia/Jerusalem", "dd/MM/yyyy");
  const srcList = (meta.sources || []).map(s => {
    const icon = s.status === "ok" ? "●" : "◐";
    const col = s.status === "ok" ? "#15803D" : "#B45309";
    return `<span style="display:inline-block;margin:2px 0 2px 10px;font-size:12px;color:#334155;"><span style="color:${col};">${icon}</span> ${escapeHtmlGas(s.name_he)} (${s.count})</span>`;
  }).join("");

  const pickList = [];
  const seenIds = {};
  for (let i = 0; i < recentAlerts.length && pickList.length < 8; i++) {
    const a = recentAlerts[i];
    if (a.severity === 1 && !seenIds[a.id]) {
      pickList.push(a);
      seenIds[a.id] = true;
    }
  }
  for (let i = 0; i < redAlerts.length && pickList.length < 8; i++) {
    const a = redAlerts[i];
    if (!seenIds[a.id]) {
      pickList.push(a);
      seenIds[a.id] = true;
    }
  }

  const rowsHtml = pickList.map(a => {
    const sevColor = a.severity === 1 ? "#B91C1C" : (a.severity === 2 ? "#B45309" : "#475569");
    const sevBg = a.severity === 1 ? "#FDECEA" : (a.severity === 2 ? "#FFF8E1" : "#F1F5F9");
    const title = escapeHtmlGas(a.title_he || a.title_orig || "");
    const pGroup = escapeHtmlGas(a.priority_group_he || "");
    const rec = escapeHtmlGas(a.recommendation_he || "בדיקה והערכת מצב בלוח");
    const url = escapeHtmlGas(a.source_url || DASHBOARD_URL);
    return `<tr>
      <td style="padding:8px;border:1px solid #D5DFEA;font-size:12px;white-space:nowrap;vertical-align:top;">${escapeHtmlGas(a.date || "")}</td>
      <td style="padding:8px;border:1px solid #D5DFEA;font-size:11px;font-weight:bold;color:${sevColor};background:${sevBg};white-space:nowrap;vertical-align:top;">רמה ${a.severity}${pGroup ? `<br/><span style="color:#334155;font-weight:normal;">${pGroup}</span>` : ""}</td>
      <td style="padding:8px;border:1px solid #D5DFEA;font-size:12px;vertical-align:top;">${escapeHtmlGas(a.source_name_he || "")}</td>
      <td style="padding:8px;border:1px solid #D5DFEA;font-size:12.5px;vertical-align:top;"><b>${title}</b><br/><span style="color:#475569;font-size:11.5px;">${escapeHtmlGas(a.hazard_he || a.hazard_orig || "")}</span></td>
      <td style="padding:8px;border:1px solid #D5DFEA;font-size:11.5px;color:#1E3A5F;vertical-align:top;">${rec}</td>
      <td style="padding:8px;border:1px solid #D5DFEA;font-size:12px;text-align:center;vertical-align:top;"><a href="${url}" style="color:#0563C1;text-decoration:none;font-weight:bold;">מקור ↗</a></td>
    </tr>`;
  }).join("");

  const roleLine = role === "מנהל טכני"
    ? `סה"כ <b>${redAlerts.length}</b> התרעות אדומות פעילות במעקב (מתוך ${alerts.length} התרעות פתוחות).`
    : `ממתינות לאישורך <b>${pendingRedCount}</b> התרעות אדומות פעילות בלוח "מי יודע".`;

  const testBanner = isTest
    ? `<div style="background:#FFF8E1;border:1px solid #FDE68A;border-radius:8px;padding:8px 12px;margin-bottom:14px;font-size:12.5px;color:#78350F;"><b>מייל ניסיון יזום:</b> בדיקת תקינות לתפוצת הבוקר האוטומטית (07:00–08:00 שעון ישראל).</div>`
    : "";

  return `<div dir="rtl" style="direction:rtl;text-align:right;font-family:Arial,sans-serif;background:#F3F6FA;padding:18px;color:#0F172A;">
    <div style="max-width:760px;margin:0 auto;background:#FFFFFF;border:1px solid #D5DFEA;border-radius:12px;overflow:hidden;">
      <div style="background:#1B365D;color:#FFFFFF;padding:16px 20px;border-bottom:3px solid #3B82F6;">
        <div style="font-size:11.5px;opacity:0.88;">מערך רגולציה משקית מזון ותמרוקים • סוכן אזרחי שלב 1</div>
        <div style="font-size:19px;font-weight:bold;margin-top:4px;">סיכום בוקר — התרעות מזון בינלאומיות (${todayStr})</div>
        <div style="font-size:11.5px;opacity:0.85;margin-top:4px;">עודכן לאחרונה בענן: ${escapeHtmlGas(meta.generated_at_il || "")} (שעון ישראל)</div>
      </div>
      <div style="padding:18px 20px;">
        ${testBanner}
        <p style="margin:0 0 12px 0;font-size:13.5px;">שלום ${escapeHtmlGas(name || role)},<br/>${roleLine}</p>
        <table cellpadding="0" cellspacing="0" border="0" style="width:100%;border-collapse:separate;border-spacing:8px 0;margin:0 -8px 14px -8px;">
          <tr>
            <td style="width:25%;background:#F8FAFC;border:1px solid #CBD5E1;border-radius:10px;padding:10px;text-align:center;">
              <div style="font-size:11px;color:#475569;font-weight:bold;">סה"כ פעילות</div>
              <div style="font-size:22px;font-weight:bold;color:#1B365D;">${counts.total || alerts.length}</div>
            </td>
            <td style="width:25%;background:#FFF9F8;border:1px solid #F5C2C0;border-radius:10px;padding:10px;text-align:center;">
              <div style="font-size:11px;color:#B91C1C;font-weight:bold;">רמה 1 — אדום</div>
              <div style="font-size:22px;font-weight:bold;color:#B91C1C;">${counts.severity_1 || redAlerts.length}</div>
            </td>
            <td style="width:25%;background:#FFFDF5;border:1px solid #FDE68A;border-radius:10px;padding:10px;text-align:center;">
              <div style="font-size:11px;color:#B45309;font-weight:bold;">רמה 2 — כתום</div>
              <div style="font-size:22px;font-weight:bold;color:#B45309;">${counts.severity_2 || 0}</div>
            </td>
            <td style="width:25%;background:#FBF8FF;border:1px solid #DDD6FE;border-radius:10px;padding:10px;text-align:center;">
              <div style="font-size:11px;color:#6D28D9;font-weight:bold;">חשיפה ציבורית</div>
              <div style="font-size:22px;font-weight:bold;color:#6D28D9;">${counts.public_exposure || 0}</div>
            </td>
          </tr>
        </table>
        <div style="background:#F8FAFC;border:1px solid #E2E8F0;border-radius:8px;padding:8px 12px;margin-bottom:14px;">
          <b style="font-size:12px;color:#1B365D;">סטטוס מקורות:</b> ${srcList}
        </div>
        <div style="font-size:13.5px;font-weight:bold;color:#1B365D;margin:0 0 8px 0;">התרעות אדומות מובילות וחדשות (עד 8):</div>
        <table cellpadding="0" cellspacing="0" style="width:100%;border-collapse:collapse;margin-bottom:16px;">
          <thead>
            <tr style="background:#1B365D;color:#FFFFFF;">
              <th style="padding:7px 8px;border:1px solid #1B365D;font-size:11.5px;text-align:right;">תאריך</th>
              <th style="padding:7px 8px;border:1px solid #1B365D;font-size:11.5px;text-align:right;">רמה</th>
              <th style="padding:7px 8px;border:1px solid #1B365D;font-size:11.5px;text-align:right;">מקור</th>
              <th style="padding:7px 8px;border:1px solid #1B365D;font-size:11.5px;text-align:right;">מוצר ומפגע</th>
              <th style="padding:7px 8px;border:1px solid #1B365D;font-size:11.5px;text-align:right;">המלצה מוצעת</th>
              <th style="padding:7px 8px;border:1px solid #1B365D;font-size:11.5px;text-align:center;">קישור</th>
            </tr>
          </thead>
          <tbody>${rowsHtml}</tbody>
        </table>
        <div style="text-align:center;margin:16px 0 8px 0;">
          <a href="${DASHBOARD_URL}" style="display:inline-block;background:#1B365D;color:#FFFFFF;text-decoration:none;font-weight:bold;font-size:14px;padding:10px 22px;border-radius:8px;">פתיחת לוח ההתרעות המלא ואישור קריאה</a>
        </div>
        <div style="border-top:1px solid #E2E8F0;margin-top:16px;padding-top:10px;font-size:11px;color:#64748B;text-align:center;">
          סוכן אזרחי שלב 1 • מידע פומבי בלבד (אפס גישה לש.ה.מ או לפרטי יבואנים) • ניתן לשנות העדפת תפוצה בגיליון "הרשאות"
        </div>
      </div>
    </div>
  </div>`;
}

function sendDailyDigest(isTest) {
  const eff = String(Session.getEffectiveUser().getEmail() || "").trim().toLowerCase();
  if (eff && eff !== ALLOWED_SENDER_EMAIL) {
    return { ok: false, error: "must_run_as_ayelet", active_email: eff };
  }
  const fetchRes = UrlFetchApp.fetch(ALERTS_JSON_URL + "?t=" + Date.now(), { muteHttpExceptions: true });
  if (fetchRes.getResponseCode() !== 200) {
    appendLog("system_error", "מנהל טכני", "", "כשל במשיכת alerts.json למייל סיכום (" + fetchRes.getResponseCode() + ")", "ענן");
    return { ok: false, error: "fetch_failed_" + fetchRes.getResponseCode() };
  }
  const payload = JSON.parse(fetchRes.getContentText("UTF-8"));
  const alerts = payload.alerts || [];
  const redAlerts = alerts.filter(a => Number(a.severity) === 1).sort((a, b) => (Number(a.priority_group || 7) - Number(b.priority_group || 7)) || String(b.date).localeCompare(String(a.date)));

  const nowMs = Date.now();
  const ms48h = 48 * 60 * 60 * 1000;
  const ms24h = 24 * 60 * 60 * 1000;
  const recentAlerts = alerts.filter(a => {
    const m = String(a.date || "").match(/^(\d{4})-(\d{2})-(\d{2})/);
    if (!m) return false;
    const dt = new Date(Number(m[1]), Number(m[2]) - 1, Number(m[3])).getTime();
    return (nowMs - dt) <= ms48h;
  });
  const red24h = redAlerts.filter(a => {
    const m = String(a.date || "").match(/^(\d{4})-(\d{2})-(\d{2})/);
    if (!m) return false;
    const dt = new Date(Number(m[1]), Number(m[2]) - 1, Number(m[3])).getTime();
    return (nowMs - dt) <= ms24h;
  });

  const whoSh = getOrCreateSheet(WHO_SHEET, WHO_HEADERS);
  const whoVals = whoSh.getDataRange().getValues();
  const confirmedByRole = {};
  for (let i = 1; i < whoVals.length; i++) {
    const aid = String(whoVals[i][0] || "");
    const rl = String(whoVals[i][1] || "");
    if (!aid || !rl) continue;
    if (!confirmedByRole[rl]) confirmedByRole[rl] = {};
    confirmedByRole[rl][aid] = true;
  }

  const authSh = getOrCreateSheet(AUTH_SHEET, AUTH_HEADERS);
  const authVals = authSh.getDataRange().getValues();
  const todayStr = Utilities.formatDate(new Date(), "Asia/Jerusalem", "dd/MM/yyyy");
  const sentTo = [];

  for (let i = 1; i < authVals.length; i++) {
    const role = String(authVals[i][0] || "").trim();
    const name = String(authVals[i][1] || "").trim() || role;
    const email = String(authVals[i][3] || "").trim();
    const mode = String(authVals[i][4] || "off").trim().toLowerCase();
    if (!email || email.indexOf("@") === -1) continue;
    if (mode !== "daily" && mode !== "red_only") continue;
    if (mode === "red_only" && !isTest && red24h.length === 0) continue;

    const confMap = confirmedByRole[role] || {};
    const pendingRedCount = redAlerts.filter(a => !confMap[a.id]).length;
    const subjectPrefix = isTest ? "[ניסיון] " : "";
    const subject = subjectPrefix + "סיכום בוקר מערך התרעות מזון (" + todayStr + ") — " + redAlerts.length + " אדומות פעילות";
    const htmlBody = buildDigestHtml(payload, role, name, pendingRedCount, redAlerts, recentAlerts, !!isTest);

    MailApp.sendEmail({
      to: email,
      subject: subject,
      htmlBody: htmlBody,
      name: "מערכת התרעות מזון בינלאומיות"
    });
    sentTo.push(email);
    appendLog(isTest ? "test_digest_sent" : "daily_digest_sent", role, "", "נשלח אל " + email, "ענן");
  }

  return { ok: true, sent_to: sentTo, total_alerts: alerts.length, red_count: redAlerts.length };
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

    if (action === "admin_test_digest") {
      const auth = verifyPin("מנהל טכני", body.pin);
      if (!auth.valid) {
        appendLog("pin_fail", "מנהל טכני", "", "ניסיון שליחת מייל ניסיון עם קוד שגוי", body.device || "");
        return jsonOut({ ok: false, error: "invalid_pin" });
      }
      return jsonOut(sendDailyDigest(true));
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
