# -*- coding: utf-8 -*-
"""
שליחת התרעות אדומות מיידיות, תקציר יומי בעברית, והתרעת תקלה טכנית (health_alert).
במצב health_alert רושם גם אירוע system_error ישירות ליומן הפעילות בגיליון (ללא צורך בסודות SMTP).
"""

from __future__ import annotations

import json
import os
import smtplib
import sys
from datetime import datetime, timezone, timedelta
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from pathlib import Path

import requests

sys.stdout.reconfigure(encoding="utf-8")

ROOT_DIR = Path(__file__).resolve().parent.parent
ALERTS_JSON = ROOT_DIR / "docs" / "data" / "alerts.json"
NOTIFIED_JSON = ROOT_DIR / "docs" / "data" / "notified_ids.json"
SYNC_URL = os.getenv(
    "WHO_KNOWS_SYNC_URL",
    "https://script.google.com/macros/s/AKfycbyZoEqRH8XLJXZxqyyAOYVhJQMCPAAl8LDROW7nI_poke9YRepGQ1H2to96JRG5OsQ3Ow/exec",
).strip()


def log_system_error_to_sheet(detail: str) -> None:
    if not SYNC_URL:
        return
    try:
        r = requests.post(
            SYNC_URL,
            data=json.dumps({
                "action": "log_event",
                "event_type": "system_error",
                "role": "אוטומציה בגיטהאב",
                "alert_id": "",
                "detail": detail[:180],
                "device": "ענן",
            }),
            headers={"Content-Type": "text/plain;charset=utf-8"},
            timeout=12,
        )
        print(f"Logged system_error to Sheet (HTTP {r.status_code}).", flush=True)
    except Exception as exc:
        print(f"Failed logging system_error to Sheet: {exc}", flush=True)


def build_html_email(subject: str, alerts: list[dict], dashboard_url: str, mode_label: str) -> str:
    rows_html = []
    for a in alerts[:25]:
        bg = "#FDECEA" if a["severity"] == 1 else ("#FFF8E1" if a["severity"] == 2 else "#F8FAFC")
        badge_color = "#B91C1C" if a["severity"] == 1 else ("#B45309" if a["severity"] == 2 else "#475569")
        rows_html.append(f"""
        <tr>
          <td style="padding:10px;border-bottom:1px solid #E2E8F0;background:{bg};white-space:nowrap;">
            <span style="display:inline-block;padding:3px 8px;border-radius:999px;background:{badge_color};color:#fff;font-size:12px;font-weight:bold;">
              {a['severity_he']}
            </span>
          </td>
          <td style="padding:10px;border-bottom:1px solid #E2E8F0;font-size:13px;">
            <div style="font-weight:bold;color:#1B365D;">{a.get('title_he') or a.get('title_orig')}</div>
            <div style="color:#475569;font-size:12px;margin-top:3px;">
              מקור: {a['source_name_he']} | מפגע: {a['hazard_type_he']} | ארץ מקור: {a['origin_country_he']} | תאריך: {a['date']}
            </div>
            <div style="margin-top:4px;font-size:12px;">
              <a href="{a['source_url']}" style="color:#0563C1;text-decoration:none;">למקור הרשמי ↗</a>
            </div>
          </td>
        </tr>""")

    dash_btn = (
        f'<p style="margin:16px 0;"><a href="{dashboard_url}" '
        f'style="display:inline-block;padding:10px 18px;background:#1B365D;color:#ffffff;'
        f'text-decoration:none;border-radius:8px;font-weight:bold;font-size:14px;">'
        f'פתיחת לוח ההתרעות ו\"מי יודע\"</a></p>'
        if dashboard_url else ""
    )

    return f"""<!DOCTYPE html>
<html lang="he" dir="rtl">
<head><meta charset="utf-8"></head>
<body style="direction:rtl;text-align:right;font-family:Arial,sans-serif;background:#F4F7FA;padding:20px;color:#0F172A;">
  <div style="max-width:720px;margin:0 auto;background:#ffffff;border:1px solid #CBD5E1;border-radius:12px;overflow:hidden;">
    <div style="background:#1B365D;color:#ffffff;padding:16px 20px;">
      <div style="font-size:12px;opacity:0.9;">מדינת ישראל — משרד הבריאות | מערך רגולציה משקית מזון ותמרוקים</div>
      <div style="font-size:18px;font-weight:bold;margin-top:4px;">{subject}</div>
      <div style="font-size:12px;opacity:0.85;margin-top:2px;">{mode_label} • מידע פומבי בלבד</div>
    </div>
    <div style="padding:18px 20px;">
      <p style="font-size:13px;color:#334155;margin-top:0;">
        אותרו {len(alerts)} התרעות רלוונטיות בדיגום האחרון. יש לאשר קריאה בכרטיס האירוע בלוח הניהול.
        אין להזין שמות יבואנים או תיקי ש.ה.מ בלוח האזרחי.
      </p>
      {dash_btn}
      <table style="width:100%;border-collapse:collapse;margin-top:12px;" dir="rtl">
        {"".join(rows_html)}
      </table>
    </div>
  </div>
</body>
</html>"""


def send_smtp_html(subject: str, html_body: str, recipients: list[str], smtp_host: str, smtp_port: int, smtp_user: str, smtp_pass: str) -> None:
    msg = MIMEMultipart("alternative")
    msg["Subject"] = subject
    msg["From"] = smtp_user
    msg["To"] = ", ".join(recipients)
    msg.attach(MIMEText(html_body, "html", "utf-8"))
    with smtplib.SMTP(smtp_host, smtp_port, timeout=20) as server:
        server.starttls()
        server.login(smtp_user, smtp_pass)
        server.sendmail(smtp_user, recipients, msg.as_string())


def main() -> None:
    mode = (os.getenv("DIGEST_MODE") or "immediate").strip().lower()
    smtp_host = (os.getenv("SMTP_HOST") or "smtp.gmail.com").strip()
    smtp_port = int((os.getenv("SMTP_PORT") or "587").strip())
    smtp_user = (os.getenv("SMTP_USER") or "").strip()
    smtp_pass = (os.getenv("SMTP_PASS") or "").strip()
    dashboard_url = (os.getenv("DASHBOARD_URL") or "").strip()

    if mode == "health_alert":
        now_il = datetime.now(timezone(timedelta(hours=2))).strftime("%d/%m/%Y %H:%M")
        detail = f"כשל ב-3 ניסיונות איסוף בגיטהאב ({now_il})"
        log_system_error_to_sheet(detail)
        admin_raw = (os.getenv("ADMIN_ALERT_EMAIL", "") or os.getenv("ALERT_RECIPIENTS", "")).strip()
        if smtp_user and smtp_pass and admin_raw:
            recipients = [r.strip() for r in admin_raw.split(",") if r.strip()]
            subject = "תקלה טכנית — כשל בעדכון לוח התרעות המזון"
            body = f"""<!DOCTYPE html><html lang="he" dir="rtl"><body style="font-family:Arial;direction:rtl;text-align:right;padding:18px;">
            <h3 style="color:#B91C1C;">תקלה בעדכון האוטומטי של מערכת התרעות המזון</h3>
            <p>שלושה ניסיונות איסוף עוקבים נכשלו ({now_il}).</p>
            <p>הנתונים הקודמים ממשיכים להיות מוצגים באתר (ללא מחיקה).</p>
            <p>יש לבדוק את יומן הריצות בגיטהאב או בתצוגת המנהל הטכני.</p>
            </body></html>"""
            send_smtp_html(subject, body, recipients, smtp_host, smtp_port, smtp_user, smtp_pass)
            print(f"Health alert email sent to {len(recipients)} recipient(s).")
        else:
            print("SMTP not configured — health alert logged to Sheet only.")
        return

    recipients_raw = os.getenv("ALERT_RECIPIENTS", "").strip()
    if not (smtp_user and smtp_pass and recipients_raw):
        print("SMTP secrets not configured — skipping email dispatch.")
        return

    if not ALERTS_JSON.exists():
        print("alerts.json missing — skipping email dispatch.")
        return

    data = json.loads(ALERTS_JSON.read_text(encoding="utf-8"))
    alerts = data.get("alerts", [])
    notified = set(json.loads(NOTIFIED_JSON.read_text(encoding="utf-8"))) if NOTIFIED_JSON.exists() else set()

    if mode == "daily":
        cutoff = (datetime.now(timezone.utc) - timedelta(hours=36)).strftime("%Y-%m-%d")
        selected = [a for a in alerts if a["severity"] in (1, 2) and a["date"] >= cutoff]
        subject = f"תקציר יומי — התרעות מזון בינלאומיות ({len(selected)} אירועים)"
        mode_label = "תקציר בוקר יומי (אדום + כתום)"
    else:
        selected = [a for a in alerts if a["severity"] == 1 and a["id"] not in notified]
        subject = f"התרעה אדומה — {len(selected)} ריקולים קריטיים חדשים בעולם"
        mode_label = "התרעה מיידית — רמה 1 (אדום)"

    if not selected:
        print(f"No matching alerts for mode='{mode}' — skipping email.")
        return

    recipients = [r.strip() for r in recipients_raw.split(",") if r.strip()]
    send_smtp_html(
        subject,
        build_html_email(subject, selected, dashboard_url, mode_label),
        recipients,
        smtp_host,
        smtp_port,
        smtp_user,
        smtp_pass,
    )

    if mode != "daily":
        notified.update(a["id"] for a in selected)
        NOTIFIED_JSON.write_text(json.dumps(sorted(notified), ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"Email sent ({mode}) to {len(recipients)} recipient(s) with {len(selected)} alert(s).")


if __name__ == "__main__":
    main()
