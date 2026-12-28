# -*- coding: utf-8 -*-
"""
סוכן אזרחי לניטור התרעות מזון בינלאומיות — שלב 1 (קוד דטרמיניסטי ללא מודל בתשלום).
אוסף התרעות פומביות מ-6 מקורות רשמיים, מסווג חומרה ומפגע לפי כללים קבועים,
מתרגם לעברית עם מטמון מתמשך, ומייצר פיד JSON מובנה + קובץ JS לתצוגה מקומית.
מידע פומבי בלבד — אפס גישה לש.ה.מ או לפרטי יבואנים.
"""

from __future__ import annotations

import hashlib
import html
import json
import os
import re
import sys
import time
import xml.etree.ElementTree as ET
from datetime import datetime, timezone, timedelta
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any

import requests

sys.stdout.reconfigure(encoding="utf-8")

ROOT_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT_DIR / "docs" / "data"
DATA_DIR.mkdir(parents=True, exist_ok=True)

ALERTS_JSON = DATA_DIR / "alerts.json"
ALERTS_JS = DATA_DIR / "alerts_inline.js"
CACHE_JSON = DATA_DIR / "translations_cache.json"
NOTIFIED_JSON = DATA_DIR / "notified_ids.json"
RUNS_HISTORY_JSON = DATA_DIR / "runs_history.json"


def request_with_retry(method: str, url: str, retries: int = 3, backoff: tuple[int, ...] = (3, 8, 15), **kwargs) -> requests.Response:
    last_exc: Exception | None = None
    for attempt in range(retries):
        try:
            resp = requests.request(method, url, **kwargs)
            resp.raise_for_status()
            return resp
        except Exception as exc:
            last_exc = exc
            if attempt < retries - 1:
                time.sleep(backoff[min(attempt, len(backoff) - 1)])
    assert last_exc is not None
    raise last_exc


def clean_fr_lot(text: str) -> str:
    if not text:
        return "ראה קישור מקור"
    s = str(text)
    s = s.replace("tous les lots", "כל האצוות").replace("Tous les lots", "כל האצוות")
    s = s.replace("date limite de consommation", "תאריך תפוגה")
    s = s.replace("date de durabilité minimale", "עדיף להשתמש לפני")
    s = re.sub(r"\$+", " | ", s)
    s = re.sub(r"\s*\|\s*\|+\s*", " | ", s)
    s = s.strip(" |,-")
    return s[:180] if s else "ראה קישור מקור"

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json, application/xml, text/xml, */*",
}

MAX_NEW_TRANSLATIONS = 280
MAX_TOTAL_ALERTS = 160

COUNTRY_HE = {
    "united states": "ארצות הברית",
    "usa": "ארצות הברית",
    "us": "ארצות הברית",
    "france": "צרפת",
    "netherlands": "הולנד",
    "belgium": "בלגיה",
    "germany": "גרמניה",
    "italy": "איטליה",
    "spain": "ספרד",
    "poland": "פולין",
    "turkey": "טורקיה",
    "türkiye": "טורקיה",
    "turkiye": "טורקיה",
    "india": "הודו",
    "china": "סין",
    "united kingdom": "בריטניה",
    "uk": "בריטניה",
    "great britain": "בריטניה",
    "canada": "קנדה",
    "brazil": "ברזיל",
    "greece": "יוון",
    "portugal": "פורטוגל",
    "austria": "אוסטריה",
    "switzerland": "שוויץ",
    "sweden": "שוודיה",
    "denmark": "דנמרק",
    "norway": "נורווגיה",
    "finland": "פינלנד",
    "ireland": "אירלנד",
    "czechia": "צ'כיה",
    "czech republic": "צ'כיה",
    "hungary": "הונגריה",
    "romania": "רומניה",
    "bulgaria": "בולגריה",
    "croatia": "קרואטיה",
    "slovakia": "סלובקיה",
    "slovenia": "סלובניה",
    "lithuania": "ליטא",
    "latvia": "לטביה",
    "estonia": "אסטוניה",
    "cyprus": "קפריסין",
    "malta": "מלטה",
    "luxembourg": "לוקסמבורג",
    "ukraine": "אוקראינה",
    "israel": "ישראל",
    "egypt": "מצרים",
    "morocco": "מרוקו",
    "tunisia": "תוניסיה",
    "south africa": "דרום אפריקה",
    "thailand": "תאילנד",
    "vietnam": "וייטנאם",
    "viet nam": "וייטנאם",
    "japan": "יפן",
    "south korea": "דרום קוריאה",
    "korea, republic of": "דרום קוריאה",
    "taiwan": "טאיוואן",
    "indonesia": "אינדונזיה",
    "malaysia": "מלזיה",
    "philippines": "הפיליפינים",
    "pakistan": "פקיסטן",
    "sri lanka": "סרי לנקה",
    "mexico": "מקסיקו",
    "argentina": "ארגנטינה",
    "chile": "צ'ילה",
    "peru": "פרו",
    "colombia": "קולומביה",
    "ecuador": "אקוודור",
    "australia": "אוסטרליה",
    "new zealand": "ניו זילנד",
    "unknown": "לא צוין",
    "not specified": "לא צוין",
}

BIOLOGICAL_KW = (
    "salmonella", "listeria", "botulin", "e. coli", "e.coli", "escherichia",
    "cronobacter", "hepatitis", "norovirus", "vibrio", "campylobacter",
    "bacillus", "mold", "mould", "paecilomyces", "shigella", "staphylococc",
    "clostridium", "bacteria", "pathogen", "microbial", "moisissure",
    "bactérie", "parasite", "anisakis", "trichinella", "fung", "yeast",
)

SEVERE_PATHOGEN_KW = (
    "salmonella", "listeria", "botulin", "e. coli", "e.coli", "escherichia coli",
    "cronobacter", "hepatitis", "shigella", "clostridium", "vibrio",
)

ALLERGEN_KW = (
    "allergen", "undeclared", "unlabelled", "unlabeled", "milk", "dairy",
    "peanut", "tree nut", "almond", "hazelnut", "walnut", "cashew", "pecan",
    "pistachio", "sesame", "soy", "soya", "gluten", "wheat", "barley", "egg",
    "sulfite", "sulphite", "mustard", "celery", "lupin", "shellfish",
    "crustacean", "mollusc", "lait", "arachide", "noix", "noisette",
    "allergène", "non déclaré", "sésame", "soja", "oeuf", "œuf", "moutarde",
    "céleri", "sulfite",
)

CHEMICAL_KW = (
    "pesticide", "aflatoxin", "mycotoxin", "ochratoxin", "patulin", "lead",
    "cadmium", "mercury", "arsenic", "heavy metal", "ethylene oxide",
    "chlorpyrifos", "histamine", "unauthorized", "unauthorised", "additive",
    "dioxin", "pfas", "toxin", "chemical", "plomb", "mercure", "résidu",
    "pesticide", "métaux lourds", "nitrofuran", "formaldehyde", "melamine",
    "cyanide", "solanine", "alkaloid", "pyrro", "polycyclic", "pah",
    "drug residue", "antibiotic", "veterinary", "phthalate", "bisphenol",
    "migration", "sulfites", "excess", "non-authorized", "banned", "novel food",
)

PHYSICAL_KW = (
    "glass", "metal", "plastic", "foreign", "bone", "stone", "wood",
    "choking", "rubber", "insect", "rodent", "verre", "métal", "plastique",
    "corps étranger", "fragment", "wire", "needle", "sharp", "shard",
)

SHARP_FOREIGN_KW = ("glass", "metal", "verre", "métal", "wire", "needle", "shard", "sharp")

INFANT_KW = (
    "infant", "baby", "toddler", "formula", "bébé", "nourrisson",
    "lait infantile", "petit pot", "infantile", "newborn", "child",
)

KNOWN_BRANDS_KW = (
    "nestle", "nestlé", "ferrero", "kinder", "mars", "snickers", "twix",
    "mondelez", "milka", "oreo", "toblerone", "lindt", "danone", "coca-cola",
    "pepsi", "kellogg", "heinz", "barilla", "unilever", "ben & jerry",
    "haribo", "pringles", "lotus", "alpro", "lavazza", "nespresso",
    "similac", "aptamil", "nutrilon", "gerber", "hipp", "starbucks",
    "haagen", "häagen", "magnum", "nutella", "bonduelle", "president",
    "président", "kiri", "babybel", "actimel", "activia", "kitkat",
    "kit kat", "lays", "lay's", "doritos", "quaker", "cadbury", "lipton",
)


def strip_html(text: Any) -> str:
    if not text:
        return ""
    if isinstance(text, list):
        text = ", ".join(str(x) for x in text if x is not None)
    elif not isinstance(text, str):
        text = str(text)
    cleaned = re.sub(r"<[^>]+>", " ", text)
    cleaned = html.unescape(cleaned)
    return re.sub(r"\s+", " ", cleaned).strip()


def translate_country(name: str) -> str:
    if not name:
        return "לא צוין"
    key = name.strip().lower()
    if key in COUNTRY_HE:
        return COUNTRY_HE[key]
    return name.strip()


def parse_date_iso(raw: str) -> str:
    if not raw:
        return datetime.now(timezone.utc).strftime("%Y-%m-%d")
    s = raw.strip()
    # YYYYMMDD (openFDA)
    if re.fullmatch(r"\d{8}", s):
        return f"{s[:4]}-{s[4:6]}-{s[6:8]}"
    # DD-MM-YYYY HH:MM:SS (RASFF)
    m = re.match(r"^(\d{2})-(\d{2})-(\d{4})", s)
    if m:
        return f"{m.group(3)}-{m.group(2)}-{m.group(1)}"
    # ISO YYYY-MM-DD...
    m = re.match(r"^(\d{4})-(\d{2})-(\d{2})", s)
    if m:
        return f"{m.group(1)}-{m.group(2)}-{m.group(3)}"
    # RFC 2822 (RSS)
    try:
        dt = parsedate_to_datetime(s)
        return dt.astimezone(timezone.utc).strftime("%Y-%m-%d")
    except Exception:
        return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def classify_alert(
    combined_text: str,
    source_code: str,
    source_class: str = "",
    risk_decision: str = "",
    notif_class: str = "",
) -> dict[str, Any]:
    low = combined_text.lower()
    sc_low = (source_class or "").lower()
    rd_low = (risk_decision or "").lower()
    nc_low = (notif_class or "").lower()

    # Hazard type
    if any(k in low for k in ALLERGEN_KW) and (
        "undeclared" in low or "allergen" in low or "non déclaré" in low
        or "allergène" in low or "unlabelled" in low or "unlabeled" in low
        or sc_low == "aa"
    ):
        hazard = "אלרגני"
    elif any(k in low for k in BIOLOGICAL_KW):
        hazard = "ביולוגי"
    elif any(k in low for k in PHYSICAL_KW):
        hazard = "פיזיקלי"
    elif any(k in low for k in CHEMICAL_KW):
        hazard = "כימי"
    elif any(k in low for k in ALLERGEN_KW):
        hazard = "אלרגני"
    else:
        hazard = "סימון ואיכות"

    sensitive_pop = any(k in low for k in INFANT_KW)
    public_exposure = sensitive_pop or any(k in low for k in KNOWN_BRANDS_KW)

    # Severity 1 (Red), 2 (Orange), 3 (Yellow)
    is_red = (
        "class i" in sc_low and "class ii" not in sc_low and "class iii" not in sc_low
        or "class 1" in sc_low
        or (source_code == "EU_RASFF" and "alert" in nc_low and "serious" in rd_low)
        or (source_code == "UK_FSA" and sc_low in ("aa", "prin", "fafa"))
        or any(k in low for k in SEVERE_PATHOGEN_KW)
        or (hazard == "אלרגני" and ("undeclared" in low or "allergen" in low or "non déclaré" in low or "unlabelled" in low or "unlabeled" in low))
        or any(k in low for k in SHARP_FOREIGN_KW)
        or sensitive_pop
    )

    is_orange = (
        "class ii" in sc_low and "class iii" not in sc_low
        or "class 2" in sc_low
        or (source_code == "EU_RASFF" and (
            "border" in nc_low or "follow-up" in nc_low
            or "potential" in rd_low or "serious" in rd_low
        ))
        or hazard in ("כימי", "פיזיקלי", "ביולוגי")
    )

    if is_red:
        severity = 1
        severity_he = "אדום — קריטי"
        severity_reason = "סיכון חמור / פתוגן / אלרגן / גוף זר חד / מזון תינוקות"
    elif is_orange:
        severity = 2
        severity_he = "כתום — בינוני"
        severity_reason = "סיכון פוטנציאלי / חריגה כימית או דחייה בגבול"
    else:
        severity = 3
        severity_he = "צהוב — אופק"
        severity_reason = "תקלת סימון, איכות או מידע למעקב"

    return {
        "hazard_type_he": hazard,
        "severity": severity,
        "severity_he": severity_he,
        "severity_reason": severity_reason,
        "sensitive_pop": sensitive_pop,
        "public_exposure": public_exposure,
    }


def load_cache() -> dict[str, str]:
    if CACHE_JSON.exists():
        try:
            return json.loads(CACHE_JSON.read_text(encoding="utf-8"))
        except Exception:
            return {}
    return {}


def save_cache(cache: dict[str, str]) -> None:
    CACHE_JSON.write_text(json.dumps(cache, ensure_ascii=False, indent=2), encoding="utf-8")


class Translator:
    def __init__(self) -> None:
        self.cache = load_cache()
        self.new_calls = 0
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": HEADERS["User-Agent"]})

    def to_he(self, text: str) -> str:
        clean = (text or "").strip()
        if not clean:
            return ""
        # Skip if already mostly Hebrew
        he_chars = sum(1 for ch in clean if "\u0590" <= ch <= "\u05FF")
        if he_chars > len(clean) * 0.4:
            return clean
        clean_short = clean[:480]
        h = hashlib.sha256(clean_short.encode("utf-8")).hexdigest()[:16]
        if h in self.cache:
            return self.cache[h]
        if self.new_calls >= MAX_NEW_TRANSLATIONS:
            return clean_short
        try:
            resp = self.session.get(
                "https://translate.googleapis.com/translate_a/single",
                params={
                    "client": "gtx",
                    "sl": "auto",
                    "tl": "iw",
                    "dt": "t",
                    "q": clean_short,
                },
                timeout=6,
            )
            self.new_calls += 1
            if resp.status_code == 200:
                data = resp.json()
                translated = "".join(seg[0] for seg in data[0] if seg and seg[0]).strip()
                if translated:
                    self.cache[h] = translated
                    time.sleep(0.12)
                    return translated
        except Exception:
            pass
        return clean_short

    def save(self) -> None:
        save_cache(self.cache)


# ----------------------------------------------------------------------
# Source fetchers
# ----------------------------------------------------------------------

def fetch_eu_rasff() -> tuple[list[dict[str, Any]], dict[str, Any]]:
    url = "https://webgate.ec.europa.eu/rasff-window/backend/public/notification/search/consolidated/"
    resp = request_with_retry(
        "POST",
        url,
        headers={**HEADERS, "Content-Type": "application/json"},
        json={"parameters": {"pageNumber": 1, "itemsPerPage": 40}},
        timeout=18,
    )
    items = resp.json().get("notifications", [])
    alerts = []
    for it in items:
        ptype = ((it.get("productType") or {}).get("description") or "").lower()
        if ptype and ptype not in ("food", "food contact material"):
            continue
        notif_id = str(it.get("notifId", ""))
        ref = str(it.get("reference") or notif_id)
        subj = (it.get("subject") or "").strip()
        notify_c = (it.get("notifyingCountry") or {}).get("organizationName") or ""
        origins = [
            o.get("organizationName", "")
            for o in (it.get("originCountries") or [])
            if o.get("organizationName")
        ]
        cat = (it.get("productCategory") or {}).get("description") or ""
        nclass = (it.get("notificationClassification") or {}).get("description") or ""
        rdec = (it.get("riskDecision") or {}).get("description") or ""
        date_iso = parse_date_iso(it.get("ecValidationDate", ""))
        cls = classify_alert(f"{subj} {cat}", "EU_RASFF", nclass, rdec, nclass)

        origin_he = ", ".join(translate_country(c) for c in origins) if origins else "לא צוין"
        alerts.append({
            "id": f"EU_RASFF:{ref}",
            "source_code": "EU_RASFF",
            "source_name_he": "האיחוד האירופי",
            "source_ref": ref,
            "date": date_iso,
            "title_orig": subj,
            "hazard_orig": f"{nclass} | {rdec}".strip(" |"),
            "brand": "מושחר בפורטל האירופי",
            "manufacturer": "מושחר בפורטל האירופי",
            "category_orig": cat,
            "reporting_country_he": translate_country(notify_c),
            "origin_country_he": origin_he,
            "origin_countries_orig": origins,
            "lot_info": "ראה פרטים במקור הרשמי",
            "gtin": "",
            "image_url": "",
            "source_url": f"https://webgate.ec.europa.eu/rasff-window/screen/notification/{notif_id}",
            "raw_class": f"{nclass} / {rdec}",
            **cls,
        })
    return alerts, {"code": "EU_RASFF", "name_he": "האיחוד האירופי", "status": "ok", "count": len(alerts)}


def fetch_rappelconso() -> tuple[list[dict[str, Any]], dict[str, Any]]:
    url = (
        "https://data.economie.gouv.fr/api/explore/v2.1/catalog/datasets/"
        "rappelconso-v2-gtin-espaces/records"
        "?where=categorie_produit%3D%22alimentation%22"
        "&order_by=date_publication%20desc&limit=30"
    )
    resp = request_with_retry("GET", url, headers=HEADERS, timeout=18)
    items = resp.json().get("results", [])
    alerts = []
    for it in items:
        ref = str(it.get("numero_fiche") or it.get("id") or "")
        if not ref:
            continue
        brand_raw = it.get("marque_produit")
        brand = (strip_html(brand_raw) if brand_raw else "") or "לא צוין"
        libelle = strip_html(it.get("libelle") or it.get("modeles_ou_references") or "")
        subcat = strip_html(it.get("sous_categorie_produit") or "")
        motif = strip_html(it.get("motif_rappel") or "")
        risques = strip_html(it.get("risques_encourus") or "")
        ident = strip_html(it.get("identification_produits") or "")
        gtin_match = re.search(r"\b(\d{13}|\d{12}|\d{8})\b", ident)
        gtin = gtin_match.group(1) if gtin_match else ""
        imgs_val = it.get("liens_vers_les_images")
        if isinstance(imgs_val, list):
            imgs_raw = str(imgs_val[0] or "").strip() if imgs_val else ""
        else:
            imgs_raw = str(imgs_val or "").strip()
        image_url = imgs_raw.split("|")[0].strip().split(" ")[0] if imgs_raw.startswith("http") else ""
        src_url = (str(it.get("lien_vers_la_fiche_rappel") or "").strip()) or "https://rappel.conso.gouv.fr/"
        title_orig = f"{brand} — {libelle}" if brand != "לא צוין" and brand.lower() not in libelle.lower() else (libelle or subcat)
        hazard_orig = f"{motif}. {risques}".strip(". ")
        cls = classify_alert(f"{title_orig} {subcat} {hazard_orig}", "FR_RAPPELCONSO")

        alerts.append({
            "id": f"FR_RAPPELCONSO:{ref}",
            "source_code": "FR_RAPPELCONSO",
            "source_name_he": "צרפת",
            "source_ref": ref,
            "date": parse_date_iso(it.get("date_publication", "")),
            "title_orig": title_orig,
            "hazard_orig": hazard_orig or "ריקול מזון (ראה מקור)",
            "brand": brand,
            "manufacturer": brand,
            "category_orig": subcat,
            "reporting_country_he": "צרפת",
            "origin_country_he": "צרפת (או מופץ בצרפת)",
            "origin_countries_orig": ["France"],
            "lot_info": clean_fr_lot(ident),
            "gtin": gtin,
            "image_url": image_url,
            "source_url": src_url,
            "raw_class": (it.get("nature_juridique_rappel") or "החזרה"),
            **cls,
        })
    return alerts, {"code": "FR_RAPPELCONSO", "name_he": "צרפת", "status": "ok", "count": len(alerts)}


def build_recommendation_he(alert: dict[str, Any]) -> str:
    sev = int(alert.get("severity") or 3)
    haz = str(alert.get("hazard_type_he") or "")
    brand = str(alert.get("brand") or "")
    raw_class = str(alert.get("raw_class") or "").lower()
    sensitive = bool(alert.get("sensitive_pop"))
    public_exp = bool(alert.get("public_exposure"))

    if sensitive:
        return "עדיפות עליונה (אוכלוסייה רגישה / מזון תינוקות): בדיקה מיידית בש.ה.מ, היערכות דוברות ובחינת עצירת שחרור בהסגר."
    if sev == 1 and "מושחר" in brand:
        return "התרעה אדומה עם מותג מושחר: פנייה לנקודת קשר בינלאומית (INFOSAN / RASFF) לקבלת פרטים מלאים והשוואה קטגוריאלית בש.ה.מ."
    if sev == 1 and haz == "ביולוגי":
        return "בדיקה דחופה בש.ה.מ לאיתור משלוחים פעילים ומסוכנות מוצר-מדינה; במקרה זיקה — עצירת שחרור בהסגר ושקילת דיגום."
    if sev == 1 and haz == "אלרגני":
        return "בדיקה דחופה בש.ה.מ לאיתור יבוא של המוצר/מותג והבטחת סימון אלרגנים או איסוף מהשוק במידה וישנה זיקה."
    if sev == 1 and haz == "פיזיקלי":
        return "בדיקת אצוות דחופה בש.ה.מ בגין סכנת גוף זר חד; במקרה זיקה — עצירת שחרור בהסגר ובקרת תלונות ציבור."
    if sev == 1 and public_exp:
        return "מותג מוכר עם חשיפה ציבורית גבוהה: בדיקה מיידית בש.ה.מ והכנת התייחסות מוקדמת מול הדוברות."
    if sev == 1:
        return "אירוע חמור: בדיקה דחופה בש.ה.מ והחלטה על פעולה מונעת בתחנות ההסגר."
    if sev == 2 and "border" in raw_class:
        return "דחיית גבול באירופה: הגברת ערנות ודיגום יזום בקבוצת המוצר/מדינת המקור במסלולי הייבוא."
    if sev == 2 and haz == "כימי":
        return "בחינת חריגה כימית/מזהמים מול תדירות הדיגום ודרישות המעבדה הקיימות בש.ה.מ."
    if sev == 2:
        return "מעקב פעיל ובדיקה ממוקדת האם קיימים אישורים מוקדמים או משלוחים צפויים בקטגוריה."
    return "מעקב שוטף בלבד — שמירת המידע לבקרת סימון ואיכות ותיעוד בהערכת הסיכונים."


def fetch_fda_live() -> tuple[list[dict[str, Any]], dict[str, Any]]:
    skip_non_food = (
        "pet food", "dog food", "cat food", "tablets", "capsules", "injection",
        "medical device", "syringe", "ophthalmic", "drug", "smart sock",
        "catheter", "surgical", "wheelchair", "pacemaker", "blood", "lotion",
        "cream", "ointment", "shampoo", "cosmetic", "hand sanitizer", "vape",
    )
    food_keep = (
        "food", "sauce", "milk", "cheese", "chocolate", "snack", "juice",
        "flour", "bread", "coffee", "spice", "fruit", "vegetable", "salad",
        "seafood", "fish", "honey", "nut", "cookie", "ice cream", "hummus",
        "relish", "soup", "pasta", "cereal", "yogurt", "butter", "oil", "tea",
        "meat", "chicken", "beef", "pork", "egg", "nutrition", "infant formula",
        "recalled food", "allergen", "undeclared", "salmonella", "listeria",
    )

    def _is_food_item(text: str) -> bool:
        low = text.lower()
        if any(k in low for k in skip_non_food) and not any(w in low for w in food_keep):
            return False
        return True

    def _parse_rss(content: bytes, limit: int, strip_suffix: bool, strict_food: bool, tier_label: str) -> list[dict[str, Any]]:
        root = ET.fromstring(content)
        out: list[dict[str, Any]] = []
        for item in root.findall(".//item"):
            title = strip_html(item.findtext("title") or "")
            if strip_suffix:
                title = re.sub(r"\s*-\s*U\.S\. Food and Drug Administration\s*(\(\.gov\))?\s*$", "", title, flags=re.I)
                title = re.sub(r"\s*-\s*FDA\s*$", "", title, flags=re.I)
            desc = strip_html(item.findtext("description") or "")
            link = (item.findtext("link") or "").strip()
            guid = (item.findtext("guid") or link or title).strip()
            pub = (item.findtext("pubDate") or "").strip()
            low_td = f"{title} {desc}".lower()
            if strict_food and not _is_food_item(low_td):
                continue
            ref = hashlib.sha1(guid.encode("utf-8")).hexdigest()[:12]
            brand = title.split("Issues")[0].split("Voluntarily Recalls")[0].split("Recalls")[0].strip()[:60] or "לא צוין"
            cls = classify_alert(low_td, "US_FDA_LIVE")
            out.append({
                "id": f"US_FDA_LIVE:{ref}",
                "source_code": "US_FDA_LIVE",
                "source_name_he": "FDA — פרסומים שוטפים",
                "source_ref": ref,
                "date": parse_date_iso(pub),
                "title_orig": title,
                "hazard_orig": (desc[:260] if desc else title[:240]),
                "brand": brand,
                "manufacturer": brand,
                "category_orig": "food recall (live)",
                "reporting_country_he": "ארצות הברית",
                "origin_country_he": "ארצות הברית",
                "origin_countries_orig": ["United States"],
                "lot_info": "ראה פירוט אצוות בקישור",
                "gtin": "",
                "image_url": "",
                "source_url": link or "https://www.fda.gov/safety/recalls-market-withdrawals-safety-alerts",
                "raw_class": f"FDA Live ({tier_label})",
                **cls,
            })
            if len(out) >= limit:
                break
        return out

    tiers = [
        (
            "RSS מזון",
            "https://www.fda.gov/about-fda/contact-fda/stay-informed/rss-feeds/food-safety-recalls/rss.xml",
            20,
            False,
            True,
        ),
        (
            "RSS כללי",
            "https://www.fda.gov/about-fda/contact-fda/stay-informed/rss-feeds/recalls/rss.xml",
            25,
            False,
            True,
        ),
        (
            "אינדקס שוטף",
            "https://news.google.com/rss/search?q=site:fda.gov/safety/recalls-market-withdrawals-safety-alerts+when:30d&hl=en-US&gl=US&ceid=US:en",
            20,
            True,
            True,
        ),
    ]

    last_err = ""
    for tier_label, url, lim, strip_suf, strict_food in tiers:
        try:
            resp = request_with_retry("GET", url, retries=2, backoff=(2, 5), headers=HEADERS, timeout=14)
            parsed = _parse_rss(resp.content, lim, strip_suf, strict_food, tier_label)
            if parsed:
                return parsed, {
                    "code": "US_FDA_LIVE",
                    "name_he": "FDA — פרסומים שוטפים",
                    "status": "ok",
                    "count": len(parsed),
                }
        except Exception as exc:
            last_err = f"{tier_label}: {exc}"
    raise RuntimeError(last_err or "כל שלוש שכבות המשיכה של FDA לא החזירו נתונים")


def fetch_openfda() -> tuple[list[dict[str, Any]], dict[str, Any]]:
    url = "https://api.fda.gov/food/enforcement.json?sort=report_date:desc&limit=25"
    resp = request_with_retry("GET", url, headers=HEADERS, timeout=18)
    items = resp.json().get("results", [])
    alerts = []
    for it in items:
        ref = str(it.get("recall_number") or it.get("event_id") or "")
        if not ref:
            continue
        firm = (it.get("recalling_firm") or "לא צוין").strip()
        prod = strip_html(it.get("product_description") or "")[:200]
        reason = strip_html(it.get("reason_for_recall") or "")[:240]
        classification = (it.get("classification") or "").strip()
        country = (it.get("country") or "United States").strip()
        event_id = str(it.get("event_id") or "").strip()
        code_info = strip_html(it.get("code_info") or "")[:180]
        src_url = (
            f"https://www.accessdata.fda.gov/scripts/ires/?Event={event_id}"
            if event_id else "https://open.fda.gov/apis/food/enforcement/"
        )
        cls = classify_alert(f"{prod} {reason}", "US_OPENFDA", source_class=classification)
        alerts.append({
            "id": f"US_OPENFDA:{ref}",
            "source_code": "US_OPENFDA",
            "source_name_he": "FDA — דוחות אכיפה",
            "source_ref": ref,
            "date": parse_date_iso(it.get("report_date", "")),
            "title_orig": f"{firm} — {prod[:110]}",
            "hazard_orig": reason,
            "brand": firm,
            "manufacturer": firm,
            "category_orig": "food enforcement",
            "reporting_country_he": "ארצות הברית",
            "origin_country_he": translate_country(country),
            "origin_countries_orig": [country],
            "lot_info": code_info or "לא צוין",
            "gtin": "",
            "image_url": "",
            "source_url": src_url,
            "raw_class": classification,
            **cls,
        })
    return alerts, {"code": "US_OPENFDA", "name_he": "FDA — דוחות אכיפה", "status": "ok", "count": len(alerts)}


def fetch_cfia_rss() -> tuple[list[dict[str, Any]], dict[str, Any]]:
    url = "https://recalls-rappels.canada.ca/en/feed/cfia-alerts-recalls"
    resp = request_with_retry("GET", url, headers=HEADERS, timeout=18)
    root = ET.fromstring(resp.content)
    alerts = []
    for item in root.findall(".//item")[:20]:
        title = strip_html(item.findtext("title") or "")
        desc = strip_html(item.findtext("description") or "")
        link = (item.findtext("link") or "").strip()
        guid = (item.findtext("guid") or link or title).strip()
        pub = (item.findtext("pubDate") or "").strip()
        brand_m = re.match(r"^(.+?)\s+brand\s+", title, re.I)
        brand = brand_m.group(1).strip() if brand_m else "ראה כותרת"
        cls = classify_alert(f"{title} {desc}", "CA_CFIA")
        alerts.append({
            "id": f"CA_CFIA:{guid}",
            "source_code": "CA_CFIA",
            "source_name_he": "קנדה",
            "source_ref": str(guid),
            "date": parse_date_iso(pub),
            "title_orig": title,
            "hazard_orig": desc[:240],
            "brand": brand,
            "manufacturer": brand,
            "category_orig": "food recall",
            "reporting_country_he": "קנדה",
            "origin_country_he": "קנדה (או מופץ בקנדה)",
            "origin_countries_orig": ["Canada"],
            "lot_info": "ראה קישור מקור",
            "gtin": "",
            "image_url": "",
            "source_url": link or "https://recalls-rappels.canada.ca",
            "raw_class": "CFIA Recall",
            **cls,
        })
    return alerts, {"code": "CA_CFIA", "name_he": "קנדה", "status": "ok", "count": len(alerts)}


def fetch_uk_fsa() -> tuple[list[dict[str, Any]], dict[str, Any]]:
    url = "https://data.food.gov.uk/food-alerts/id?_limit=20&_sort=-created"
    resp = request_with_retry("GET", url, headers=HEADERS, timeout=15)
    items = resp.json().get("items", [])
    alerts = []
    for it in items:
        ref = str(it.get("notation") or "")
        if not ref:
            continue
        title = (it.get("title") or it.get("shortTitle") or "").strip()
        types = it.get("type") or []
        tcode = ""
        for t in types:
            ts = str(t)
            if "AllergyAlert" in ts or ts == "AA":
                tcode = "AA"
            elif "PRIN" in ts:
                tcode = "PRIN"
            elif "FAFA" in ts:
                tcode = "FAFA"
        probs = it.get("problem") or []
        prob_txt = "; ".join(p.get("riskStatement", "") for p in probs if isinstance(p, dict) and p.get("riskStatement"))
        cls = classify_alert(f"{title} {prob_txt}", "UK_FSA", source_class=tcode)
        alerts.append({
            "id": f"UK_FSA:{ref}",
            "source_code": "UK_FSA",
            "source_name_he": "בריטניה",
            "source_ref": ref,
            "date": parse_date_iso(it.get("created", "")),
            "title_orig": title,
            "hazard_orig": prob_txt[:240] or title,
            "brand": "ראה כותרת",
            "manufacturer": "ראה מקור",
            "category_orig": "food alert",
            "reporting_country_he": "בריטניה",
            "origin_country_he": "בריטניה (או מופץ בבריטניה)",
            "origin_countries_orig": ["United Kingdom"],
            "lot_info": "ראה קישור מקור",
            "gtin": "",
            "image_url": "",
            "source_url": it.get("alertURL") or "https://www.food.gov.uk/news-alerts/search/alerts",
            "raw_class": tcode or "FSA Alert",
            **cls,
        })
    return alerts, {"code": "UK_FSA", "name_he": "בריטניה", "status": "ok", "count": len(alerts)}


def main() -> None:
    t_start = time.time()
    fetchers = [
        ("EU_RASFF", "האיחוד האירופי", fetch_eu_rasff),
        ("FR_RAPPELCONSO", "צרפת", fetch_rappelconso),
        ("US_FDA_LIVE", "FDA — פרסומים שוטפים", fetch_fda_live),
        ("US_OPENFDA", "FDA — דוחות אכיפה", fetch_openfda),
        ("CA_CFIA", "קנדה", fetch_cfia_rss),
        ("UK_FSA", "בריטניה", fetch_uk_fsa),
    ]

    # Load previous alerts as fallback cache if any single source fails temporarily
    prev_by_source: dict[str, list[dict[str, Any]]] = {}
    if ALERTS_JSON.exists():
        try:
            prev_payload = json.loads(ALERTS_JSON.read_text(encoding="utf-8"))
            for pa in prev_payload.get("alerts", []):
                sc = pa.get("source_code", "")
                if sc:
                    prev_by_source.setdefault(sc, []).append(pa)
        except Exception:
            prev_by_source = {}

    all_alerts: list[dict[str, Any]] = []
    sources_meta: list[dict[str, Any]] = []
    ok_sources = 0

    for code, name_he, fn in fetchers:
        try:
            items, meta = fn()
            all_alerts.extend(items)
            sources_meta.append(meta)
            ok_sources += 1
            print(f"[OK] {code}: {len(items)} alerts", flush=True)
        except Exception as exc:
            err_msg = str(exc)[:140]
            fallback_items = prev_by_source.get(code, [])
            if fallback_items:
                all_alerts.extend(fallback_items)
                sources_meta.append({
                    "code": code,
                    "name_he": name_he,
                    "status": "stale",
                    "count": len(fallback_items),
                    "error": f"שמור מריצה קודמת: {err_msg}",
                })
                print(f"[STALE] {code} failed ({err_msg}) — kept {len(fallback_items)} previous alerts", flush=True)
            else:
                sources_meta.append({
                    "code": code,
                    "name_he": name_he,
                    "status": "error",
                    "count": 0,
                    "error": err_msg,
                })
                print(f"[WARN] {code} failed: {err_msg}", flush=True)

    # Load run history
    runs_history: list[dict[str, Any]] = []
    if RUNS_HISTORY_JSON.exists():
        try:
            runs_history = json.loads(RUNS_HISTORY_JSON.read_text(encoding="utf-8"))
            if not isinstance(runs_history, list):
                runs_history = []
        except Exception:
            runs_history = []

    il_now = datetime.now(timezone(timedelta(hours=2))).strftime("%d/%m/%Y %H:%M")
    utc_now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    # If majority of sources failed (<3 OK), record failed run and exit non-zero so GitHub Actions retries & alerts
    if ok_sources < 3:
        dur = round(time.time() - t_start, 1)
        runs_history.append({
            "run_at_il": il_now,
            "run_at_utc": utc_now,
            "duration_sec": dur,
            "status": "error",
            "total_alerts": 0,
            "ok_sources": ok_sources,
            "total_sources": len(fetchers),
            "new_translations": 0,
            "sources": [{"code": s["code"], "status": s["status"], "count": s["count"]} for s in sources_meta],
        })
        runs_history = runs_history[-30:]
        RUNS_HISTORY_JSON.write_text(json.dumps(runs_history, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"ERROR: Only {ok_sources}/{len(fetchers)} sources succeeded — exiting with code 2 for retry.", flush=True)
        sys.exit(2)

    # Deduplicate by id
    seen: set[str] = set()
    unique_alerts: list[dict[str, Any]] = []
    for a in all_alerts:
        if a["id"] in seen:
            continue
        seen.add(a["id"])
        unique_alerts.append(a)

    # Sort newest first, then red -> orange -> yellow
    unique_alerts.sort(key=lambda x: (x["date"], -x["severity"]), reverse=True)
    unique_alerts = unique_alerts[:MAX_TOTAL_ALERTS]

    # Translate title & hazard_summary into Hebrew with persistent cache (parallel for speed)
    from concurrent.futures import ThreadPoolExecutor, as_completed
    tr = Translator()
    pending_texts: list[str] = []
    seen_txt: set[str] = set()
    for a in unique_alerts:
        for field in ("title_orig", "hazard_orig"):
            txt = (a.get(field) or "").strip()
            if not txt:
                continue
            he_chars = sum(1 for ch in txt if "\u0590" <= ch <= "\u05FF")
            if he_chars > len(txt) * 0.4:
                continue
            short_t = txt[:480]
            h = hashlib.sha256(short_t.encode("utf-8")).hexdigest()[:16]
            if h not in tr.cache and h not in seen_txt:
                seen_txt.add(h)
                pending_texts.append(short_t)

    to_fetch = pending_texts[:MAX_NEW_TRANSLATIONS]
    if to_fetch:
        print(f"Translating {len(to_fetch)} unique text(s) to Hebrew...", flush=True)

        def _translate_one(t: str) -> tuple[str, str | None]:
            h_key = hashlib.sha256(t.encode("utf-8")).hexdigest()[:16]
            try:
                r = requests.get(
                    "https://translate.googleapis.com/translate_a/single",
                    params={"client": "gtx", "sl": "auto", "tl": "iw", "dt": "t", "q": t},
                    headers={"User-Agent": HEADERS["User-Agent"]},
                    timeout=6,
                )
                if r.status_code == 200:
                    data = r.json()
                    out = "".join(seg[0] for seg in data[0] if seg and seg[0]).strip()
                    if out:
                        return h_key, out
            except Exception:
                pass
            return h_key, None

        done = 0
        with ThreadPoolExecutor(max_workers=6) as pool:
            futs = [pool.submit(_translate_one, t) for t in to_fetch]
            for fut in as_completed(futs):
                hk, val = fut.result()
                done += 1
                if val:
                    tr.cache[hk] = val
                if done % 50 == 0 or done == len(to_fetch):
                    print(f"  Translated {done}/{len(to_fetch)}", flush=True)
                    tr.save()
        tr.new_calls = len(to_fetch)

    for a in unique_alerts:
        for src_f, dst_f in (("title_orig", "title_he"), ("hazard_orig", "hazard_he")):
            txt = (a.get(src_f) or "").strip()
            short_t = txt[:480]
            h = hashlib.sha256(short_t.encode("utf-8")).hexdigest()[:16]
            a[dst_f] = tr.cache.get(h, short_t)
        a["recommendation_he"] = build_recommendation_he(a)

    tr.save()
    print(f"Translations: {tr.new_calls} new API call(s), cache size={len(tr.cache)}", flush=True)

    # Build run history entry and embed in metadata
    dur = round(time.time() - t_start, 1)
    runs_history.append({
        "run_at_il": il_now,
        "run_at_utc": utc_now,
        "duration_sec": dur,
        "status": "ok" if ok_sources == len(fetchers) else "partial",
        "total_alerts": len(unique_alerts),
        "ok_sources": ok_sources,
        "total_sources": len(fetchers),
        "new_translations": tr.new_calls,
        "sources": [{"code": s["code"], "status": s["status"], "count": s["count"]} for s in sources_meta],
    })
    runs_history = runs_history[-30:]
    RUNS_HISTORY_JSON.write_text(json.dumps(runs_history, ensure_ascii=False, indent=2), encoding="utf-8")

    # Summary counts
    counts = {
        "total": len(unique_alerts),
        "severity_1": sum(1 for a in unique_alerts if a["severity"] == 1),
        "severity_2": sum(1 for a in unique_alerts if a["severity"] == 2),
        "severity_3": sum(1 for a in unique_alerts if a["severity"] == 3),
        "public_exposure": sum(1 for a in unique_alerts if a["public_exposure"]),
        "sensitive_pop": sum(1 for a in unique_alerts if a["sensitive_pop"]),
    }

    payload = {
        "meta": {
            "generated_at_utc": utc_now,
            "generated_at_il": il_now,
            "mode": "phase1_deterministic",
            "classification_note": "סיווג אוטומטי מבוסס כללים (שלב 1 — ללא מודל שפה בתשלום)",
            "security_scope": "מידע פומבי בלבד — אפס גישה לש.ה.מ או נתוני יבואנים",
            "counts": counts,
            "sources": sources_meta,
            "runs_history": list(reversed(runs_history)),
        },
        "alerts": unique_alerts,
    }

    ALERTS_JSON.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    ALERTS_JS.write_text(
        "window.ALERTS_DATA = " + json.dumps(payload, ensure_ascii=False) + ";\n",
        encoding="utf-8",
    )
    if not NOTIFIED_JSON.exists():
        NOTIFIED_JSON.write_text("[]", encoding="utf-8")

    print(f"Saved {len(unique_alerts)} alerts -> {ALERTS_JSON}", flush=True)
    print(f"Counts: {counts}", flush=True)


if __name__ == "__main__":
    main()
