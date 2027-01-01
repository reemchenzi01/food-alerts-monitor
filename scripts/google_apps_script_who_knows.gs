/**
 * סנכרון משותף חי של לוח "מי יודע" + אימות קוד אישי (PIN) + מעקב אורחים קבועים +
 * סטטוסים מדורגים סגורים + מייל בוקר חכם ואישי + תצוגת על למנהל טכני.
 * Google Apps Script + Google Sheets (גרסה 10 — חינם לחלוטין).
 *
 * לשונית 1: "מי יודע"        — alert_id | role | status | note | updated_at | confirmed_by | recommendation (legacy) | sub_status
 * לשונית 2: "הרשאות"         — role | name | pin | email | digest_mode | last_seen_at
 * לשונית 3: "יומן פעילות"    — timestamp | event_type | role | alert_id | detail | device
 * לשונית 4: "אורחים קבועים"  — email | name | last_seen_at | digest_mode | created_at
 * לשונית 5: "מעקב אורחים"    — email | alert_id | seen_at
 */

const WHO_SHEET = "מי יודע";
const WHO_HEADERS = ["alert_id", "role", "status", "note", "updated_at", "confirmed_by", "recommendation", "sub_status"];
const AUTH_SHEET = "הרשאות";
const AUTH_HEADERS = ["role", "name", "pin", "email", "digest_mode", "last_seen_at"];
const LOG_SHEET = "יומן פעילות";
const LOG_HEADERS = ["timestamp", "event_type", "role", "alert_id", "detail", "device"];
const GUEST_USERS_SHEET = "אורחים קבועים";
const GUEST_USERS_HEADERS = ["email", "name", "last_seen_at", "digest_mode", "created_at"];
const GUEST_SEEN_SHEET = "מעקב אורחים";
const GUEST_SEEN_HEADERS = ["email", "alert_id", "seen_at"];

const ALERTS_JSON_URL = "https://reemchenzi01.github.io/food-alerts-monitor/data/alerts.json";
const DASHBOARD_URL = "https://reemchenzi01.github.io/food-alerts-monitor/";
const ALLOWED_SENDER_EMAIL = "ayelet.hen96@gmail.com";

const ALLOWED_STATUSES = {
  checked_not_il: true,
  checked_il: true,
  in_check: true,
  waiting: true,
  monitoring: true,
  closed_irrel: true,
  // Legacy compatibility
  read: true,
  check: true,
  irrel: true
};

const ALLOWED_EVENTS = {
  page_view: true,
  role_change: true,
  filter_click: true,
  source_link_click: true,
  export_click: true,
  system_error: true,
  guest_visit: true
};

function nowIL() {
  return Utilities.formatDate(new Date(), "Asia/Jerusalem", "dd/MM/yyyy HH:mm");
}

function isValidEmail(email) {
  return /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(String(email || "").trim().toLowerCase());
}

function ensureHeaders(sh, headers) {
  const curLastCol = Math.max(sh.getLastColumn(), 0);
  if (curLastCol === 0) {
    sh.appendRow(headers);
    sh.setFrozenRows(1);
    sh.setRightToLeft(true);
    return;
  }
  const row1 = sh.getRange(1, 1, 1, Math.max(curLastCol, headers.length)).getValues()[0];
  let changed = false;
  for (let i = 0; i < headers.length; i++) {
    if (!String(row1[i] || "").trim()) {
      sh.getRange(1, i + 1).setValue(headers[i]);
      changed = true;
    }
  }
  if (changed) {
    sh.setFrozenRows(1);
  }
}

function getOrCreateSheet(name, headers) {
  const ss = SpreadsheetApp.getActiveSpreadsheet();
  let sh = ss.getSheetByName(name);
  if (!sh) {
    sh = ss.insertSheet(name);
    sh.appendRow(headers);
    sh.setFrozenRows(1);
    sh.setRightToLeft(true);
  } else {
    ensureHeaders(sh, headers);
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
      return { valid: true, name: rowName || rowRole, rowIdx: i + 1, lastSeen: String(values[i][5] || "") };
    }
  }
  return { valid: false };
}

function touchRoleLastSeen(role) {
  const targetRole = String(role || "").trim();
  if (!targetRole) return;
  try {
    const sh = getOrCreateSheet(AUTH_SHEET, AUTH_HEADERS);
    const values = sh.getDataRange().getValues();
    for (let i = 1; i < values.length; i++) {
      if (String(values[i][0] || "").trim() === targetRole) {
        sh.getRange(i + 1, 6).setValue(nowIL());
        break;
      }
    }
  } catch (e) {
    // Non-blocking
  }
}

function jsonOut(obj) {
  return ContentService
    .createTextOutput(JSON.stringify(obj))
    .setMimeType(ContentService.MimeType.JSON);
}

function parseILDate(str) {
  if (str instanceof Date) return str;
  const s = String(str || "").trim();
  const m = s.match(/^(\d{2})\/(\d{2})\/(\d{4})\s+(\d{2}):(\d{2})/);
  if (!m) return null;
  return new Date(Number(m[3]), Number(m[2]) - 1, Number(m[1]), Number(m[4]), Number(m[5]));
}

function parseAlertDateStart(dateStr) {
  const m = String(dateStr || "").match(/^(\d{4})-(\d{2})-(\d{2})/);
  if (!m) return null;
  return new Date(Number(m[1]), Number(m[2]) - 1, Number(m[3]), 23, 59, 59);
}

function dateOnlyKey(dt) {
  if (!dt) return 0;
  return dt.getFullYear() * 10000 + (dt.getMonth() + 1) * 100 + dt.getDate();
}

function escapeHtmlGas(str) {
  return String(str || "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function getGuestSeenIds(email) {
  const cleanEmail = String(email || "").trim().toLowerCase();
  if (!cleanEmail) return [];
  const sh = getOrCreateSheet(GUEST_SEEN_SHEET, GUEST_SEEN_HEADERS);
  const values = sh.getDataRange().getValues();
  const seen = {};
  for (let i = 1; i < values.length; i++) {
    if (String(values[i][0] || "").trim().toLowerCase() === cleanEmail) {
      const aid = String(values[i][1] || "").trim();
      if (aid) seen[aid] = true;
    }
  }
  return Object.keys(seen);
}

function buildAdminStats() {
  const whoSh = getOrCreateSheet(WHO_SHEET, WHO_HEADERS);
  const authSh = getOrCreateSheet(AUTH_SHEET, AUTH_HEADERS);
  const logSh = getOrCreateSheet(LOG_SHEET, LOG_HEADERS);
  const guestSh = getOrCreateSheet(GUEST_USERS_SHEET, GUEST_USERS_HEADERS);

  const authVals = authSh.getDataRange().getValues();
  const configuredRoles = [];
  const emptyRoleBucket = () => ({
    visits: 0,
    checked_il: 0,
    checked_not_il: 0,
    in_check: 0,
    waiting: 0,
    monitoring: 0,
    closed_irrel: 0,
    source_clicks: 0
  });
  const byRole = {
    "אורח": emptyRoleBucket(),
    "אורח קבוע": emptyRoleBucket()
  };
  for (let i = 1; i < authVals.length; i++) {
    const r = String(authVals[i][0] || "").trim();
    const n = String(authVals[i][1] || "").trim();
    if (!r) continue;
    configuredRoles.push({ role: r, name: n || r });
    byRole[r] = emptyRoleBucket();
  }

  const whoVals = whoSh.getDataRange().getValues();
  const whoRows = [];
  for (let i = 1; i < whoVals.length; i++) {
    const [alertId, role, status, note, updatedAt, confirmedBy, legacyRec, subStatus] = whoVals[i];
    if (!alertId || !role) continue;
    const rStr = String(role);
    const sStr = String(status || "");
    const subStr = String(subStatus || "");
    whoRows.push({
      alert_id: String(alertId),
      role: rStr,
      status: sStr,
      sub_status: subStr,
      note: String(note || ""),
      updated_at: String(updatedAt || ""),
      confirmed_by: String(confirmedBy || rStr)
    });
    if (!byRole[rStr]) byRole[rStr] = emptyRoleBucket();
    if (sStr === "checked_il") byRole[rStr].checked_il++;
    else if (sStr === "checked_not_il" || sStr === "read") byRole[rStr].checked_not_il++;
    else if (sStr === "in_check" || sStr === "check") byRole[rStr].in_check++;
    else if (sStr === "waiting") byRole[rStr].waiting++;
    else if (sStr === "monitoring") byRole[rStr].monitoring++;
    else if (sStr === "closed_irrel" || sStr === "irrel") byRole[rStr].closed_irrel++;
  }

  const guestVals = guestSh.getDataRange().getValues();
  let regularGuestsCount = 0;
  for (let i = 1; i < guestVals.length; i++) {
    if (String(guestVals[i][0] || "").trim()) regularGuestsCount++;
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

    const dt = parseILDate(ts);
    const age = dt ? (now.getTime() - dt.getTime()) : null;

    if (evStr === "page_view" || evStr === "guest_visit") {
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

    if (recentLogs.length < 250) {
      recentLogs.push({
        timestamp: ts instanceof Date ? Utilities.formatDate(ts, "Asia/Jerusalem", "dd/MM/yyyy HH:mm") : tsStr,
        ts_ms: dt ? dt.getTime() : 0,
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
    regular_guests_count: regularGuestsCount,
    by_device: { mobile: mobileCount, desktop: desktopCount },
    by_role: byRole,
    configured_roles: configuredRoles,
    who_rows: whoRows.reverse(),
    recent_logs: recentLogs
  };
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

function buildDigestHtml(payload, recipient, newSinceLast, pendingFocus, isTest) {
  const meta = payload.meta || {};
  const counts = meta.counts || {};
  const alerts = payload.alerts || [];
  const todayStr = Utilities.formatDate(new Date(), "Asia/Jerusalem", "dd/MM/yyyy");

  const srcList = (meta.sources || []).map(s => {
    const icon = s.status === "ok" ? "●" : "◐";
    const col = s.status === "ok" ? "#15803D" : "#B45309";
    return `<span style="display:inline-block;margin:2px 0 2px 10px;font-size:12px;color:#334155;"><span style="color:${col};">${icon}</span> ${escapeHtmlGas(s.name_he)} (${s.count})</span>`;
  }).join("");

  const baseLink = recipient.isGuest
    ? (DASHBOARD_URL + "?guest_email=" + encodeURIComponent(recipient.email))
    : (DASHBOARD_URL + "?role=" + encodeURIComponent(recipient.role));

  const newIds = {};
  for (let i = 0; i < newSinceLast.length; i++) newIds[newSinceLast[i].id] = true;

  const pickList = [];
  const seenPick = {};
  for (let i = 0; i < newSinceLast.length && pickList.length < 10; i++) {
    const a = newSinceLast[i];
    if (!seenPick[a.id]) { pickList.push(a); seenPick[a.id] = true; }
  }
  for (let i = 0; i < pendingFocus.length && pickList.length < 10; i++) {
    const a = pendingFocus[i];
    if (!seenPick[a.id]) { pickList.push(a); seenPick[a.id] = true; }
  }

  const rowsHtml = pickList.length
    ? pickList.map(a => {
        const pg = Number(a.priority_group || 7);
        const pgColor = pg === 1 ? "#9D174D" : (pg === 2 ? "#6D28D9" : (pg === 3 ? "#065F46" : "#1E40AF"));
        const pgBg = pg === 1 ? "#FCE7F3" : (pg === 2 ? "#F3E8FF" : (pg === 3 ? "#ECFDF5" : "#EFF6FF"));
        const isNew = !!newIds[a.id];
        const newTag = isNew
          ? `<span style="display:inline-block;background:#1B365D;color:#FFFFFF;font-size:10px;padding:1px 6px;border-radius:999px;margin-left:4px;">חדש</span>`
          : "";
        const title = escapeHtmlGas(a.title_he || a.title_orig || "");
        const pGroup = escapeHtmlGas(a.priority_group_he || "כל היתר");
        const alertLink = baseLink + "&alert=" + encodeURIComponent(a.id);
        return `<tr>
          <td style="padding:8px;border:1px solid #D5DFEA;font-size:12px;white-space:nowrap;vertical-align:top;">${escapeHtmlGas(a.date || "")}</td>
          <td style="padding:8px;border:1px solid #D5DFEA;font-size:11.5px;font-weight:bold;color:${pgColor};background:${pgBg};vertical-align:top;">${pGroup}</td>
          <td style="padding:8px;border:1px solid #D5DFEA;font-size:12px;vertical-align:top;">${escapeHtmlGas(a.source_name_he || "")}</td>
          <td style="padding:8px;border:1px solid #D5DFEA;font-size:12.5px;vertical-align:top;">${newTag}<b>${title}</b><br/><span style="color:#475569;font-size:11.5px;">${escapeHtmlGas(a.hazard_he || a.hazard_orig || "")}</span></td>
          <td style="padding:8px;border:1px solid #D5DFEA;font-size:12px;text-align:center;vertical-align:top;white-space:nowrap;"><a href="${escapeHtmlGas(alertLink)}" style="color:#0563C1;text-decoration:none;font-weight:bold;">פתח בלוח ↗</a></td>
        </tr>`;
      }).join("")
    : `<tr><td colspan="5" style="padding:14px;border:1px solid #D5DFEA;text-align:center;color:#475569;font-size:13px;">אין התרעות חדשות או ממתינות בקטגוריות המיקוד מאז הכניסה האחרונה שלך.</td></tr>`;

  const lastSeenText = recipient.lastSeenStr
    ? `מאז הכניסה האחרונה שלך (${escapeHtmlGas(recipient.lastSeenStr)})`
    : `ב־48 השעות האחרונות`;

  const roleLine = recipient.isGuest
    ? `זוהי תמונת המצב האישית שלך כאורח קבוע (לפי כתובת המייל) ${lastSeenText}: <b>${newSinceLast.length}</b> התרעות חדשות שטרם צפית בהן, וסה"כ <b>${pendingFocus.length}</b> התרעות בקטגוריות המיקוד שטרם נצפו על ידך.`
    : `${lastSeenText}: <b>${newSinceLast.length}</b> התרעות חדשות שטרם טופלו, וסה"כ <b>${pendingFocus.length}</b> התרעות בקטגוריות המיקוד הממתינות לסטטוס שלך בלוח "מי יודע".`;

  const testBanner = isTest
    ? `<div style="background:#EEF2FF;border:1px solid #C7D2FE;border-radius:8px;padding:8px 12px;margin-bottom:14px;font-size:12.5px;color:#1E3A5F;"><b>מייל ניסיון יזום:</b> בדיקת תקינות לתפוצת הבוקר האוטומטית (07:00–08:00 שעון ישראל).</div>`
    : "";

  const ctaLabel = recipient.isGuest
    ? "פתיחת הלוח האישי שלי (מעקב נצפה)"
    : "פתיחת הלוח האישי שלי (" + escapeHtmlGas(recipient.role) + ")";

  return `<div dir="rtl" style="direction:rtl;text-align:right;font-family:Arial,sans-serif;background:#F3F6FA;padding:18px;color:#0F172A;">
    <div style="max-width:760px;margin:0 auto;background:#FFFFFF;border:1px solid #D5DFEA;border-radius:12px;overflow:hidden;">
      <div style="background:#1B365D;color:#FFFFFF;padding:16px 20px;border-bottom:3px solid #3B82F6;">
        <div style="font-size:11.5px;opacity:0.88;">מערך רגולציה משקית מזון ותמרוקים • סוכן אזרחי שלב 1</div>
        <div style="font-size:19px;font-weight:bold;margin-top:4px;">סיכום בוקר אישי — התרעות מזון בינלאומיות (${todayStr})</div>
        <div style="font-size:11.5px;opacity:0.85;margin-top:4px;">עודכן לאחרונה בענן: ${escapeHtmlGas(meta.generated_at_il || "")} (שעון ישראל)</div>
      </div>
      <div style="padding:18px 20px;">
        ${testBanner}
        <p style="margin:0 0 12px 0;font-size:13.5px;">שלום ${escapeHtmlGas(recipient.name)},<br/>${roleLine}</p>
        <table cellpadding="0" cellspacing="0" border="0" style="width:100%;border-collapse:separate;border-spacing:8px 0;margin:0 -8px 14px -8px;">
          <tr>
            <td style="width:33.3%;background:#F8FAFC;border:1px solid #CBD5E1;border-radius:10px;padding:10px;text-align:center;">
              <div style="font-size:11px;color:#475569;font-weight:bold;">סה"כ התרעות פעילות</div>
              <div style="font-size:22px;font-weight:bold;color:#1B365D;">${counts.total || alerts.length}</div>
            </td>
            <td style="width:33.3%;background:#EFF6FF;border:1px solid #BFDBFE;border-radius:10px;padding:10px;text-align:center;">
              <div style="font-size:11px;color:#1E40AF;font-weight:bold;">חדשות מאז כניסתך</div>
              <div style="font-size:22px;font-weight:bold;color:#1E40AF;">${newSinceLast.length}</div>
            </td>
            <td style="width:33.3%;background:#FBF8FF;border:1px solid #DDD6FE;border-radius:10px;padding:10px;text-align:center;">
              <div style="font-size:11px;color:#6D28D9;font-weight:bold;">ממתינות במיקוד (1–6)</div>
              <div style="font-size:22px;font-weight:bold;color:#6D28D9;">${pendingFocus.length}</div>
            </td>
          </tr>
        </table>
        <div style="background:#F8FAFC;border:1px solid #E2E8F0;border-radius:8px;padding:8px 12px;margin-bottom:14px;">
          <b style="font-size:12px;color:#1B365D;">סטטוס מקורות:</b> ${srcList}
        </div>
        <div style="font-size:13.5px;font-weight:bold;color:#1B365D;margin:0 0 8px 0;">התרעות חדשות וממתינות לטיפול / צפייה (עד 10):</div>
        <table cellpadding="0" cellspacing="0" style="width:100%;border-collapse:collapse;margin-bottom:16px;">
          <thead>
            <tr style="background:#1B365D;color:#FFFFFF;">
              <th style="padding:7px 8px;border:1px solid #1B365D;font-size:11.5px;text-align:right;">תאריך</th>
              <th style="padding:7px 8px;border:1px solid #1B365D;font-size:11.5px;text-align:right;">קטגוריה</th>
              <th style="padding:7px 8px;border:1px solid #1B365D;font-size:11.5px;text-align:right;">מקור</th>
              <th style="padding:7px 8px;border:1px solid #1B365D;font-size:11.5px;text-align:right;">מוצר ומפגע</th>
              <th style="padding:7px 8px;border:1px solid #1B365D;font-size:11.5px;text-align:center;">פתיחה</th>
            </tr>
          </thead>
          <tbody>${rowsHtml}</tbody>
        </table>
        <div style="text-align:center;margin:16px 0 8px 0;">
          <a href="${escapeHtmlGas(baseLink)}" style="display:inline-block;background:#1B365D;color:#FFFFFF;text-decoration:none;font-weight:bold;font-size:14px;padding:10px 22px;border-radius:8px;">${ctaLabel}</a>
        </div>
        <div style="border-top:1px solid #E2E8F0;margin-top:16px;padding-top:10px;font-size:11px;color:#64748B;text-align:center;">
          סוכן אזרחי שלב 1 • מידע פומבי בלבד (אפס גישה לש.ה.מ או לפרטי יבואנים) • ${recipient.isGuest ? "לשינוי קבלת מייל היכנס ללוח האישי" : "ניתן לשנות העדפת תפוצה בגיליון \"הרשאות\""}
        </div>
      </div>
    </div>
  </div>`;
}

function sendDailyDigest(arg) {
  // IMPORTANT: Google Apps Script passes a trigger event object on scheduled runs!
  // Only treat as test when explicitly called as sendDailyDigest(true).
  const isTest = (arg === true);

  const eff = String(Session.getEffectiveUser().getEmail() || "").trim().toLowerCase();
  if (eff && eff !== ALLOWED_SENDER_EMAIL) {
    return { ok: false, error: "must_run_as_ayelet", active_email: eff };
  }
  const ilDay = Utilities.formatDate(new Date(), "Asia/Jerusalem", "EEE"); // Sun..Sat
  if (!isTest && ilDay === "Sat") {
    return { ok: true, skipped: "shabbat", sent_to: [] };
  }
  const fetchRes = UrlFetchApp.fetch(ALERTS_JSON_URL + "?t=" + Date.now(), { muteHttpExceptions: true });
  if (fetchRes.getResponseCode() !== 200) {
    appendLog("system_error", "מנהל טכני", "", "כשל במשיכת alerts.json למייל סיכום (" + fetchRes.getResponseCode() + ")", "ענן");
    return { ok: false, error: "fetch_failed_" + fetchRes.getResponseCode() };
  }
  const payload = JSON.parse(fetchRes.getContentText("UTF-8"));
  const alerts = payload.alerts || [];
  const focusAlerts = alerts
    .filter(a => Number(a.priority_group || 7) <= 6)
    .sort((a, b) => (Number(a.priority_group || 7) - Number(b.priority_group || 7)) || String(b.date).localeCompare(String(a.date)));

  // Build maps of handled/seen alerts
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

  const seenSh = getOrCreateSheet(GUEST_SEEN_SHEET, GUEST_SEEN_HEADERS);
  const seenVals = seenSh.getDataRange().getValues();
  const guestSeenMap = {};
  for (let i = 1; i < seenVals.length; i++) {
    const em = String(seenVals[i][0] || "").trim().toLowerCase();
    const aid = String(seenVals[i][1] || "").trim();
    if (!em || !aid) continue;
    if (!guestSeenMap[em]) guestSeenMap[em] = {};
    guestSeenMap[em][aid] = true;
  }

  const recipients = [];
  const authSh = getOrCreateSheet(AUTH_SHEET, AUTH_HEADERS);
  const authVals = authSh.getDataRange().getValues();
  for (let i = 1; i < authVals.length; i++) {
    const role = String(authVals[i][0] || "").trim();
    const name = String(authVals[i][1] || "").trim() || role;
    const email = String(authVals[i][3] || "").trim();
    const mode = String(authVals[i][4] || "off").trim().toLowerCase();
    const lastSeenStr = String(authVals[i][5] || "").trim();
    if (!isValidEmail(email)) continue;
    if (mode !== "daily" && mode !== "sun_thu" && mode !== "focus_only" && mode !== "red_only") continue;
    if (isTest && role !== "מנהל טכני") continue;
    if (!isTest && mode === "sun_thu" && (ilDay === "Fri" || ilDay === "Sat")) continue;
    recipients.push({ isGuest: false, role, name, email, mode, lastSeenStr });
  }

  if (!isTest) {
    const guestSh = getOrCreateSheet(GUEST_USERS_SHEET, GUEST_USERS_HEADERS);
    const guestVals = guestSh.getDataRange().getValues();
    for (let i = 1; i < guestVals.length; i++) {
      const email = String(guestVals[i][0] || "").trim().toLowerCase();
      const name = String(guestVals[i][1] || "").trim() || email;
      const lastSeenStr = String(guestVals[i][2] || "").trim();
      const mode = String(guestVals[i][3] || "off").trim().toLowerCase();
      if (!isValidEmail(email)) continue;
      if (mode !== "daily" && mode !== "sun_thu" && mode !== "focus_only") continue;
      if (mode === "sun_thu" && (ilDay === "Fri" || ilDay === "Sat")) continue;
      recipients.push({ isGuest: true, role: "אורח קבוע", name, email, mode, lastSeenStr });
    }
  }

  const todayStr = Utilities.formatDate(new Date(), "Asia/Jerusalem", "dd/MM/yyyy");
  const fallbackCutoff = new Date(Date.now() - 48 * 60 * 60 * 1000);
  const sentTo = [];

  for (let i = 0; i < recipients.length; i++) {
    const rec = recipients[i];
    const doneMap = rec.isGuest
      ? (guestSeenMap[rec.email.toLowerCase()] || {})
      : (confirmedByRole[rec.role] || {});
    const lastDt = parseILDate(rec.lastSeenStr);
    const cutoffKey = dateOnlyKey(lastDt || fallbackCutoff);

    const pendingFocus = focusAlerts.filter(a => !doneMap[a.id]);
    const newSinceLast = pendingFocus.filter(a => {
      const ad = parseAlertDateStart(a.date);
      return ad && dateOnlyKey(ad) >= cutoffKey;
    });

    if ((rec.mode === "focus_only" || rec.mode === "red_only") && !isTest && newSinceLast.length === 0) {
      continue;
    }

    const subjectPrefix = isTest ? "[ניסיון] " : "";
    const subjectTail = (newSinceLast.length === 0 && pendingFocus.length === 0)
      ? "אין התרעות חדשות"
      : (newSinceLast.length + " חדשות, " + pendingFocus.length + " ממתינות");
    const subject = subjectPrefix + "סיכום בוקר מערך התרעות מזון (" + todayStr + ") — " + subjectTail;
    const htmlBody = buildDigestHtml(payload, rec, newSinceLast, pendingFocus, isTest);

    MailApp.sendEmail({
      to: rec.email,
      subject: subject,
      htmlBody: htmlBody,
      name: "מערכת התרעות מזון בינלאומיות"
    });
    sentTo.push(rec.email);
    appendLog(isTest ? "test_digest_sent" : "daily_digest_sent", rec.role, "", "נשלח אל " + rec.email + " (" + newSinceLast.length + " חדשות)", "ענן");
  }

  return { ok: true, sent_to: sentTo, total_alerts: alerts.length, focus_count: focusAlerts.length };
}

function doGet() {
  const sh = getOrCreateSheet(WHO_SHEET, WHO_HEADERS);
  const values = sh.getDataRange().getValues();
  const state = {};
  for (let i = 1; i < values.length; i++) {
    const [alertId, role, status, note, updatedAt, confirmedBy, legacyRec, subStatus] = values[i];
    if (!alertId || !role) continue;
    if (!state[alertId]) state[alertId] = {};
    state[alertId][role] = {
      status: String(status || ""),
      sub_status: String(subStatus || ""),
      note: String(note || ""),
      updated_at: String(updatedAt || ""),
      confirmed_by: String(confirmedBy || role)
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
      touchRoleLastSeen(role);
      appendLog("page_view", role, "", "כניסה מאומתת ללוח ההתרעות", body.device || "");
      return jsonOut({ ok: true, role, name: auth.name, prev_seen_at: auth.lastSeen || "" });
    }

    // ---- Regular Guest ("אורח קבוע") — email only, isolated from "מי יודע" ----
    if (action === "guest_login") {
      const email = String(body.email || "").trim().toLowerCase();
      if (!isValidEmail(email)) {
        return jsonOut({ ok: false, error: "invalid_email" });
      }
      const inName = String(body.name || "").trim().slice(0, 60);
      const hasDigestPref = body.digest_mode !== undefined;
      const inMode = String(body.digest_mode || "off").trim().toLowerCase() === "daily" ? "daily" : "off";

      const sh = getOrCreateSheet(GUEST_USERS_SHEET, GUEST_USERS_HEADERS);
      const values = sh.getDataRange().getValues();
      const stamp = nowIL();
      let foundRow = -1;
      let prevSeen = "";
      let savedName = inName;
      let savedMode = inMode;
      let createdAt = stamp;

      for (let i = 1; i < values.length; i++) {
        if (String(values[i][0] || "").trim().toLowerCase() === email) {
          foundRow = i + 1;
          savedName = inName || String(values[i][1] || "").trim();
          prevSeen = String(values[i][2] || "").trim();
          savedMode = hasDigestPref ? inMode : (String(values[i][3] || "off").trim().toLowerCase() === "daily" ? "daily" : "off");
          createdAt = String(values[i][4] || stamp);
          break;
        }
      }
      if (foundRow > 0) {
        sh.getRange(foundRow, 1, 1, 5).setValues([[email, savedName, stamp, savedMode, createdAt]]);
      } else {
        sh.appendRow([email, savedName, stamp, savedMode, stamp]);
      }

      const seenIds = getGuestSeenIds(email);
      appendLog("guest_visit", "אורח קבוע", "", email, body.device || "");
      return jsonOut({
        ok: true,
        email,
        name: savedName,
        digest_mode: savedMode,
        prev_seen_at: prevSeen,
        seen_ids: seenIds
      });
    }

    if (action === "guest_mark_seen") {
      const email = String(body.email || "").trim().toLowerCase();
      const alertId = String(body.alert_id || "").trim();
      if (!isValidEmail(email) || !alertId) {
        return jsonOut({ ok: false, error: "missing_fields" });
      }
      const seenSh = getOrCreateSheet(GUEST_SEEN_SHEET, GUEST_SEEN_HEADERS);
      const values = seenSh.getDataRange().getValues();
      let exists = false;
      for (let i = 1; i < values.length; i++) {
        if (String(values[i][0] || "").trim().toLowerCase() === email && String(values[i][1] || "").trim() === alertId) {
          exists = true;
          break;
        }
      }
      const stamp = nowIL();
      if (!exists) {
        seenSh.appendRow([email, alertId, stamp]);
      }
      // Touch guest last_seen_at
      const gSh = getOrCreateSheet(GUEST_USERS_SHEET, GUEST_USERS_HEADERS);
      const gVals = gSh.getDataRange().getValues();
      for (let i = 1; i < gVals.length; i++) {
        if (String(gVals[i][0] || "").trim().toLowerCase() === email) {
          gSh.getRange(i + 1, 3).setValue(stamp);
          break;
        }
      }
      return jsonOut({ ok: true, already_seen: exists, seen_at: stamp });
    }

    if (action === "guest_update_digest") {
      const email = String(body.email || "").trim().toLowerCase();
      if (!isValidEmail(email)) {
        return jsonOut({ ok: false, error: "invalid_email" });
      }
      const mode = String(body.digest_mode || "off").trim().toLowerCase() === "daily" ? "daily" : "off";
      const gSh = getOrCreateSheet(GUEST_USERS_SHEET, GUEST_USERS_HEADERS);
      const gVals = gSh.getDataRange().getValues();
      let updated = false;
      for (let i = 1; i < gVals.length; i++) {
        if (String(gVals[i][0] || "").trim().toLowerCase() === email) {
          gSh.getRange(i + 1, 4).setValue(mode);
          updated = true;
          break;
        }
      }
      return jsonOut({ ok: true, updated, digest_mode: mode });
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

    // Default: update_status (strictly closed primary status list!)
    const alertId = String(body.alert_id || "").trim();
    const role = String(body.role || "").trim();
    const pin = String(body.pin || "").trim();
    const status = String(body.status || "").trim();
    const subStatus = String(body.sub_status || "").trim().slice(0, 120);
    const note = String(body.note || "").trim().slice(0, 200);

    if (!alertId || !role || !status) {
      return jsonOut({ ok: false, error: "missing_fields" });
    }
    if (!ALLOWED_STATUSES[status]) {
      return jsonOut({ ok: false, error: "invalid_status" });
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

    if (updatedRow > 0) {
      sh.getRange(updatedRow, 3, 1, 6).setValues([[status, note, stamp, auth.name, existingRec, subStatus]]);
    } else {
      sh.appendRow([alertId, role, status, note, stamp, auth.name, existingRec, subStatus]);
    }

    touchRoleLastSeen(role);
    appendLog("status_update", role, alertId, status + (subStatus ? " | " + subStatus : "") + (note ? " | " + note : ""), body.device || "");
    return jsonOut({
      ok: true,
      status,
      sub_status: subStatus,
      note,
      updated_at: stamp,
      confirmed_by: auth.name
    });
  } catch (err) {
    return jsonOut({ ok: false, error: String(err) });
  } finally {
    lock.releaseLock();
  }
}
