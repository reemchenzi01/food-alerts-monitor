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
import unicodedata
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

MAX_NEW_TRANSLATIONS = 460
MAX_TOTAL_ALERTS = 280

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
    "singapore": "סינגפור",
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

INFANT_SPECIAL_KW = (
    "similac", "aptamil", "nutrilon", "materna", "enfamil", "gerber", "hipp",
    "abbott", "nutricia", "pediasure", "ensure", "neocate", "kendamil", "holle",
    "milupa", "althera", "alfamino", "elecare", "peptamen", "modulen", "fresubin",
    "fortisip", "therapeutic nutrition", "medical food", "medical nutrition",
    "infant", "baby", "toddler", "formula", "bébé", "nourrisson",
    "lait infantile", "petit pot", "infantile", "newborn", "분유", "영유아",
    "special medical purpose", "infant food", "baby puree", "baby cereal",
)

# Backwards alias kept for any legacy reference
INFANT_KW = INFANT_SPECIAL_KW

PRIVATE_LABEL_EXCLUDE = (
    "tesco", "lidl", "aldi", "carrefour", "auchan", "leclerc", "e.leclerc",
    "monoprix", "sainsbury", "asda", "waitrose", "marks & spencer", "m&s",
    "iceland", "intermarché", "intermarche", "morrisons", "supervalu", "dunnes",
    "coop ", "co-op ", "u ", "système u", "casino", "picard", "rewe", "edeka",
)

GLOBAL_BRANDS_KW = (
    "nestle", "nestlé", "ferrero", "kinder", "nutella", "mars", "snickers",
    "twix", "m&m", "bounty", "mondelez", "milka", "oreo", "toblerone",
    "cadbury", "philadelphia", "lindt", "danone", "actimel", "activia",
    "alpro", "evian", "coca-cola", "coca cola", "fanta", "sprite", "pepsi",
    "lays", "lay's", "doritos", "cheetos", "quaker", "tropicana", "kellogg",
    "pringles", "heinz", "kraft", "barilla", "unilever", "ben & jerry",
    "magnum", "knorr", "hellmann", "lipton", "haribo", "lotus", "biscoff",
    "lavazza", "nespresso", "illy", "starbucks", "haagen", "häagen",
    "bonduelle", "president", "président", "kiri", "babybel", "laughing cow",
    "la vache qui rit", "arla", "lurpak", "lactalis", "galbani", "parmalat",
    "kitkat", "kit kat", "ritter sport", "ulker", "ülker", "eti", "dr. oetker",
    "dr oetker", "bahlsen", "loacker", "mentos", "chupa chups", "red bull",
    "monster", "schweppes", "san pellegrino", "perrier", "kikkoman", "tabasco",
    "mccormick", "schwartz", "old el paso", "mutti", "de cecco", "garofalo",
    "twinings", "ahmad tea", "jacobs", "tchibo", "general mills",
    "nature valley", "cheerios", "campbell", "del monte", "dole", "chiquita",
    "zespri", "driscoll", "mccain", "iglo", "birds eye", "findus", "oikos",
    "chobani", "fage", "hershey", "reese", "godiva", "ghirardelli", "guylian",
    "jif", "skippy", "smucker", "weetabix", "nesquik", "maggi", "buitoni",
    "yoplait", "oatly", "beyond meat", "la molisana", "bertolli", "borges",
    "monini", "wasa", "schar", "schär", "gullon", "gullón", "mcvitie",
    "pukka", "yogi tea", "alnatura", "rapunzel", "kirkland",
)

KNOWN_BRANDS_KW = GLOBAL_BRANDS_KW

FROZEN_KW = (
    "frozen", "deep frozen", "deep-frozen", "iqf", "surgelé", "surgele",
    "congelé", "congele", "tiefkühl", "냉동",
)
VEG_FRUIT_WORDS = (
    "vegetable", "veg ", "veggie", "peas", "corn", "spinach", "edamame",
    "broccoli", "cauliflower", "bean", "carrot", "pepper", "berry", "berries",
    "strawberry", "raspberry", "blueberry", "blackberry", "mango", "fruit",
    "légume", "legume", "épinard", "haricot", "framboise", "myrtille",
)
PRODUCE_KW = (
    "apple", "pear", "berry", "berries", "strawberry", "strawberries",
    "raspberry", "raspberries", "blueberry", "blueberries", "tomato",
    "cucumber", "lettuce", "salad", "spinach", "mushroom", "grape", "citrus",
    "orange", "lemon", "lime", "melon", "watermelon", "avocado", "mango",
    "banana", "potato", "onion", "garlic", "carrot", "broccoli", "cauliflower",
    "cabbage", "celery", "peach", "plum", "cherry", "kiwi", "pomegranate",
    "fig", "medjool date", "dried dates", "fresh dates", "deglet", "fresh herb", "fruit", "vegetable", "fresh produce", "légume",
    "legume", "fruits", "salade", "tomate", "pomme", "poire", "fraise",
    "농산물", "과일", "채소",
)
DAIRY_CHEESE_KW = (
    "cheese", "milk", "yogurt", "yoghurt", "butter", "cream", "dairy",
    "ice cream", "brie", "camembert", "mozzarella", "cheddar", "parmesan",
    "ricotta", "feta", "gouda", "emmental", "comté", "roquefort", "fromage",
    "lait", "crème", "beurre", "yaourt", "glace", "치즈", "우유", "버터", "요거트",
)
SPICES_KW = (
    "spice", "black pepper", "pink pepper", "white pepper", "red pepper",
    "green pepper", "paprika", "cumin", "turmeric", "cinnamon", "nutmeg",
    "curry", "oregano", "basil", "thyme", "rosemary", "ginger", "garlic powder",
    "chili", "chilli", "saffron", "cardamom", "clove", "coriander", "sumac",
    "za'atar", "zaatar", "pimienta", "poivre", "épice", "epice", "curcuma",
    "cannelle", "coriandre", "seasoning", "herbs and spices", "향신료", "고춧가루",
    "후추", "계피",
)

PRIORITY_GROUP_LABELS = {
    1: "מזון לתינוקות ומזון ייעודי",
    2: "מותגים בינלאומיים גלובליים",
    3: "פירות וירקות טריים",
    4: "גבינות ומוצרי חלב",
    5: "ירקות ופירות קפואים",
    6: "תבלינים ועשבי תיבול",
    7: "כל היתר",
}

REGION_HINTS = {
    "california": "קליפורניה",
    "florida": "פלורידה",
    "texas": "טקסס",
    "washington": "וושינגטון",
    "michigan": "מישיגן",
    "salinas": "עמק סלינס",
    "andalusia": "אנדלוסיה",
    "andalucía": "אנדלוסיה",
    "murcia": "מורסיה",
    "valencia": "ולנסיה",
    "sicily": "סיציליה",
    "sicilia": "סיציליה",
    "brittany": "ברטאן",
    "bretagne": "ברטאן",
    "provence": "פרובנס",
    "bavaria": "בוואריה",
    "antalya": "אנטליה",
    "izmir": "איזמיר",
    "sinaloa": "סינלואה",
    "sonora": "סונורה",
    "chile": "צ'ילה",
    "peru": "פרו",
    "guatemala": "גואטמלה",
    "ecuador": "אקוודור",
}

DORIT_CORE_SOURCES = {"EU_RASFF", "US_FDA_LIVE", "US_OPENFDA", "IE_FSAI", "HK_CFS", "SG_SFA"}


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
    # DD Mon YYYY ... (Singapore SFA RSS: "29 Dec 2026 05:31 PM")
    m = re.match(r"^(\d{1,2}\s+[A-Za-z]{3}\s+\d{4})", s)
    if m:
        try:
            return datetime.strptime(m.group(1), "%d %b %Y").strftime("%Y-%m-%d")
        except Exception:
            pass
    # RFC 2822 (RSS)
    try:
        dt = parsedate_to_datetime(s)
        return dt.astimezone(timezone.utc).strftime("%Y-%m-%d")
    except Exception:
        return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def match_global_brand(text: str, brand: str = "") -> str:
    combined = f" {brand} {text} ".lower()
    if brand and any(pl in brand.lower() for pl in PRIVATE_LABEL_EXCLUDE):
        b_check = brand.lower()
        for gb in GLOBAL_BRANDS_KW:
            if re.search(rf"(?<![a-z0-9]){re.escape(gb)}(?![a-z0-9])", b_check):
                return gb
        return ""
    for gb in GLOBAL_BRANDS_KW:
        if re.search(rf"(?<![a-z0-9]){re.escape(gb)}(?![a-z0-9])", combined):
            return gb
    return ""


def is_infant_or_special_food(text: str) -> bool:
    low = (text or "").lower()
    # Remove known false-positive substrings (Salmonella infantis, baby vegetables/greens, HK boilerplate)
    cleaned = re.sub(r"\bsalmonella\s+infantis\b", " ", low)
    cleaned = re.sub(
        r"\bbaby\s+(?:spring|spinach|leaf|leaves|kale|arugula|carrot|carrots|corn|potato|potatoes|tomato|tomatoes|pepper|peppers|lettuce|greens|bamboo|gem|gems|bok|broccoli|cabbage|onion|beet|beets|squash|pea|peas|salad|mix|chard|courgette|marrow)\b",
        " ",
        cleaned,
    )
    cleaned = re.sub(r"\bin\s+breach\s+of\s+food\s+labelling\s+regulation\b", " ", cleaned)
    strong_terms = (
        "similac", "aptamil", "nutrilon", "materna", "enfamil", "gerber", "hipp",
        "abbott", "nutricia", "pediasure", "ensure", "neocate", "kendamil", "holle",
        "milupa", "althera", "alfamino", "elecare", "peptamen", "modulen", "fresubin",
        "fortisip", "therapeutic nutrition", "medical food", "medical nutrition",
        "infant formula", "baby formula", "baby food", "baby puree", "baby cereal",
        "toddler milk", "follow-on milk", "follow on milk", "lait infantile",
        "petit pot", "nourrisson", "special medical purpose", "분유", "영유아",
    )
    if any(t in cleaned for t in strong_terms):
        return True
    if re.search(r"(?<![a-z])(?:infant|infants|newborn|toddler|bébé|infantile)(?![a-z])", cleaned):
        # Ignore generic nutrition-label disclaimers mentioning "children" or "infant" only in regulatory boilerplate
        if "labelling regulation" not in cleaned and "nutrition label" not in cleaned:
            return True
    return False


def extract_growing_region(text: str, origin_country_he: str) -> str:
    low = (text or "").lower()
    found = []
    for k, v in REGION_HINTS.items():
        if k in low and v not in found:
            found.append(v)
    if found and origin_country_he and origin_country_he != "לא צוין":
        return f"{origin_country_he} — {', '.join(found[:2])}"
    if found:
        return ", ".join(found[:2])
    return origin_country_he or "לא צוין"


def classify_priority_group(combined_text: str, brand: str = "", category_orig: str = "", origin_country_he: str = "") -> dict[str, Any]:
    low = f"{combined_text} {category_orig}".lower()
    is_infant = is_infant_or_special_food(f"{combined_text} {brand} {category_orig}")
    matched_gb = match_global_brand(combined_text, brand)
    is_global = bool(matched_gb)

    if is_infant:
        pg = 1
    elif is_global:
        pg = 2
    elif any(fk in low for fk in FROZEN_KW) and any(vw in low for vw in VEG_FRUIT_WORDS):
        pg = 5
    elif (
        any(x in low for x in ("spice", "paprika", "cumin", "turmeric", "cinnamon", "nutmeg", "curry", "oregano", "ginger", "garlic powder", "chili", "chilli", "saffron", "cardamom", "clove", "coriander", "sumac", "za'atar", "pimienta", "poivre", "épice", "epice", "curcuma", "cannelle", "black pepper", "pink pepper", "white pepper", "peppercorn", "seasoning", "향신료", "고춧가루", "후추", "계피"))
        and "sweet pepper" not in low
        and "bell pepper" not in low
        and "pepperoni" not in low
    ):
        pg = 6
    elif any(re.search(rf"(?<![a-z]){re.escape(pk)}(?![a-z])", low) if pk.isascii() else pk in low for pk in PRODUCE_KW):
        pg = 3
    elif any(dk in low for dk in DAIRY_CHEESE_KW):
        pg = 4
    else:
        pg = 7

    return {
        "priority_group": pg,
        "priority_group_he": PRIORITY_GROUP_LABELS[pg],
        "is_global_brand": is_global,
        "matched_global_brand": matched_gb,
        "is_dorit_focus": pg <= 6,
        "growing_region_he": extract_growing_region(combined_text, origin_country_he),
        "sensitive_pop": is_infant,
        "public_exposure": is_infant or is_global,
    }


def classify_alert(
    combined_text: str,
    source_code: str,
    source_class: str = "",
    risk_decision: str = "",
    notif_class: str = "",
    brand: str = "",
    category_orig: str = "",
    origin_country_he: str = "",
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
    elif any(k in low for k in BIOLOGICAL_KW) or "살모넬라" in low or "리스테리아" in low or "대장균" in low:
        hazard = "ביולוגי"
    elif any(k in low for k in PHYSICAL_KW) or "이물" in low:
        hazard = "פיזיקלי"
    elif any(k in low for k in CHEMICAL_KW) or "중금속" in low or "잔류농약" in low or "아플라톡신" in low:
        hazard = "כימי"
    elif any(k in low for k in ALLERGEN_KW):
        hazard = "אלרגני"
    else:
        hazard = "סימון ואיכות"

    prio = classify_priority_group(combined_text, brand, category_orig, origin_country_he)
    pg = prio["priority_group"]
    sensitive_pop = prio["sensitive_pop"]
    is_global = prio["is_global_brand"]

    is_eu_alert_serious = (source_code == "EU_RASFF" and "alert" in nc_low and "serious" in rd_low)
    is_class_1 = (
        ("class i" in sc_low and "class ii" not in sc_low and "class iii" not in sc_low)
        or "class 1" in sc_low
    )
    is_extreme_pathogen = any(k in low for k in ("botulin", "cronobacter", "listeria", "보툴리눔", "크로노박터", "리스테리아"))
    is_sharp_foreign = any(k in low for k in SHARP_FOREIGN_KW)
    is_severe_pathogen = any(k in low for k in SEVERE_PATHOGEN_KW) or any(k in low for k in ("살모넬라", "리스테리아", "대장균"))

    # Tightened Red calibration (target ~15-30 truly critical alerts instead of ~76!)
    is_red = (
        pg == 1  # Infant & specialized medical nutrition — ALWAYS Red
        or (pg == 2 and (hazard in ("ביולוגי", "אלרגני", "פיזיקלי", "כימי") or is_class_1 or "serious" in rd_low))
        or is_sharp_foreign
        or is_extreme_pathogen and (is_class_1 or is_eu_alert_serious or source_code in ("US_FDA_LIVE", "IE_FSAI", "HK_CFS", "KR_MFDS"))
        or (is_severe_pathogen and (is_class_1 or is_eu_alert_serious))
    )

    # Orange: active allergens, border rejections, chemical/heavy-metal/mycotoxin, non-sharp foreign body, other biological
    is_orange = (
        "class ii" in sc_low and "class iii" not in sc_low
        or "class 2" in sc_low
        or sc_low in ("aa", "prin", "fafa")
        or (source_code == "EU_RASFF" and (
            "border" in nc_low or "follow-up" in nc_low
            or "potential" in rd_low or "serious" in rd_low or "information" in nc_low
        ))
        or hazard in ("אלרגני", "כימי", "פיזיקלי", "ביולוגי")
    )

    if is_red:
        severity = 1
        severity_he = "אדום — קריטי"
        if pg == 1:
            severity_reason = "מזון לתינוקות / מזון ייעודי"
        elif pg == 2:
            severity_reason = "מותג בינלאומי גלובלי במפגע בטיחות"
        elif is_sharp_foreign:
            severity_reason = "גוף זר חד (זכוכית/מתכת)"
        else:
            severity_reason = "התרעת שוק פעילה לפתוגן מסוכן"
    elif is_orange:
        severity = 2
        severity_he = "כתום — בינוני"
        severity_reason = "אלרגן מקומי / חריגה כימית / דחיית גבול / פתוגן ללא התרעת שוק חמורה"
    else:
        severity = 3
        severity_he = "צהוב — אופק"
        severity_reason = "תקלת סימון, איכות או מידע למעקב"

    return {
        "hazard_type_he": hazard,
        "severity": severity,
        "severity_he": severity_he,
        "severity_reason": severity_reason,
        **prio,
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


SOURCE_LANG_MAP = {
    "FR_RAPPELCONSO": "fr",
    "KR_MFDS": "ko",
}

_PROTECT_TERMS = (
    "Walnut Whip",
    "KitKat",
    "Kit Kat",
    "Kinder",
    "Toblerone",
    "Milka",
    "Haribo",
    "Biscoff",
    "Nutella",
    "Pringles",
    "Doritos",
    "Cheetos",
    "Snickers",
    "Twix",
    "Oreo",
    "Cheerios",
)


def prepare_text_for_translation(text: str, sl: str) -> tuple[str, dict[str, str]]:
    s = (text or "").strip()
    placeholders: dict[str, str] = {}
    if sl == "en":
        for idx, term in enumerate(_PROTECT_TERMS):
            pat = re.compile(rf"(?<![A-Za-z0-9]){re.escape(term)}(?![A-Za-z0-9])", re.I)
            if pat.search(s):
                token = f"ZXQPT{idx}QXZ"
                placeholders[token] = term
                s = pat.sub(token, s)
        s = re.sub(r"\bvoluntarily\s+recalls\b", "issues voluntary food recall for", s, flags=re.I)
        s = re.sub(r"\brecalls\b", "issues food recall for", s, flags=re.I)
        s = re.sub(r"\brecalling\b", "issuing food recall for", s, flags=re.I)
        s = re.sub(r"\brecalled\b", "subject to food recall", s, flags=re.I)
        s = re.sub(r"\bBest\s+by\s+Date\b", "Best before", s, flags=re.I)
        s = re.sub(r"\b(\d+)\s*CT\b", r"\1 units", s, flags=re.I)
        s = re.sub(r"\bBulk\s+(\d+)\s*units\b", r"pack of \1 units", s, flags=re.I)
    return s, placeholders


def postprocess_hebrew(text: str, placeholders: dict[str, str]) -> str:
    s = (text or "").strip()
    for token, orig in placeholders.items():
        s = re.sub(re.escape(token), orig, s, flags=re.I)
    repls = (
        (r"נזכרת\s+ב(?=\S)", "מבצעת ריקול של "),
        (r"נזכר\s+ב(?=\S)", "מבצעת ריקול של "),
        (r"מנפיקה\s+החזרת\s+מזון\s+מרצון\s+עבור", "מבצעת ריקול יזום של "),
        (r"מנפיק\s+החזרת\s+מזון\s+מרצון\s+עבור", "מבצעת ריקול יזום של "),
        (r"מנפיקה\s+זכירת\s+מזון\s+מרצון\s+ל", "מבצעת ריקול יזום של "),
        (r"מנפיקה\s+החזרה\s+מרצון\s+על", "מבצעת ריקול יזום של "),
        (r"מנפיקה\s+ריקול\s+מרצון\s+של", "מבצעת ריקול יזום של "),
        (r"מנפיקה\s+החזרת\s+מזון\s+עבור", "מבצעת ריקול של "),
        (r"מנפיק\s+החזרת\s+מזון\s+עבור", "מבצעת ריקול של "),
        (r"מנפיקה\s+ריקול\s+מזון\s+עבור", "מבצעת ריקול של "),
        (r"מנפיק\s+ריקול\s+מזון\s+עבור", "מבצעת ריקול של "),
        (r"מנפיקים\s+ריקול\s+מזון\s+עבור", "מבצעים ריקול של "),
        (r"מבצעת\s+ריקול\s+ל(?:\s+|(?=\S))", "מבצעת ריקול של "),
        (r"זכירת\s+מזון", "ריקול מזון"),
        (r"זכירה\s+של", "ריקול של"),
        (r"בכפוף\s+להחזרת\s+מזון", "בהחזרה יזומה (ריקול)"),
        (r"הנתונים\s+להחזרת\s+מזון", "בהחזרה יזומה (ריקול)"),
        (r"הכפופות\s+להחזרת\s+מזון", "שבהחזרה יזומה"),
        (r"הכפוף\s+להחזרת\s+מזון", "שבהחזרה יזומה"),
        (r"ביסקוויטים\s+נזכרים", "ביסקוויטים בהחזרה יזומה"),
        (r"מוצרים\s+נזכרים", "מוצרים בהחזרה יזומה"),
        (r"נוצר\s+כריך\s+טרי,\s*ארוחת\s+בוקר", "כריך ארוחת בוקר (Created Fresh)"),
        (r"שוטי\s+אגוז", "חטיף Walnut Whip"),
        (r"שוט\s+אגוז", "חטיף Walnut Whip"),
        (r"לא\s+מוכרזת", "לא מסומנת"),
        (r"לא\s+מוכרזים", "לא מסומנים"),
        (r"לא\s+מוכרז", "לא מסומן"),
        (r"(\d+)\s*קראט", r"\1 יח'"),
        (r"הכי\s+טוב\s+לפי\s+תאריך", "עדיף לפני"),
        (r"הכי\s+טוב\s+עד\s+תאריך", "עדיף לפני"),
        (r"הטוב\s+ביותר\s+לפי\s+תאריך", "עדיף לפני"),
        (r"יריות\s+במבוק", "נצרי במבוק"),
    )
    for pat, repl in repls:
        s = re.sub(pat, repl, s)
    s = re.sub(r"\bWalnut Whip\s+Walnut Whip\b", "Walnut Whip", s, flags=re.I)
    s = re.sub(r"\s{2,}", " ", s).strip()
    return s


def _translation_cache_key(sl: str, short_t: str) -> str:
    return hashlib.sha256(f"v2|{sl}|{short_t}".encode("utf-8")).hexdigest()[:16]


def _norm_ascii(s: str) -> str:
    if not s:
        return ""
    decomposed = unicodedata.normalize("NFKD", str(s))
    stripped = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    return re.sub(r"\s+", " ", stripped).strip().lower()


_STOPWORDS = {
    "recall", "recalls", "recalled", "undeclared", "unlabelled", "unlabeled",
    "presence", "pack", "packs", "product", "products", "food", "foods",
    "alert", "alerts", "due", "because", "possible", "potential",
    "contamination", "contaminated", "contains", "batch", "batches", "certain",
    "allergy", "allergen", "issues", "voluntarily", "company", "inc", "ltd",
    "llc", "corp", "brand", "with", "from", "the", "and", "for", "not", "may",
    "contain", "update", "extension", "notice", "warning", "market",
    "withdrawal", "safety", "public", "health", "risk", "number", "item",
    "items", "various", "selected", "affected", "issue", "issuing",
}

_GENERIC_BRAND_PLACEHOLDERS = {
    "", "ראה כותרת", "לא צוין", "מושחר בפורטל האירופי", "ראה מקור",
}


def _content_tokens(text: str) -> set[str]:
    norm = _norm_ascii(text)
    words = re.findall(r"[a-z0-9]{3,}", norm)
    return {w for w in words if w not in _STOPWORDS and not w.isdigit()}


def _parse_iso_dt(date_str: str) -> datetime | None:
    try:
        return datetime.strptime((date_str or "")[:10], "%Y-%m-%d")
    except Exception:
        return None


_GENERIC_OVERLAP_IGNORE = {
    "salmonella", "listeria", "infantis", "monocytogenes", "coli", "botulinum",
    "aflatoxin", "ochratoxin", "histamine", "pesticide", "pesticides",
    "chicken", "beef", "pork", "meat", "fish", "egg", "eggs", "milk", "cheese",
    "frozen", "fresh", "raw", "dried", "organic", "sauce", "cream", "butter",
    "cat", "dog", "pet", "poultry", "water", "juice", "oil", "flour", "sugar",
}


def _alerts_match_cross_source(a: dict[str, Any], b: dict[str, Any]) -> bool:
    if a.get("source_code") == b.get("source_code"):
        return False
    if a.get("hazard_type_he") != b.get("hazard_type_he"):
        return False
    da, db = _parse_iso_dt(a.get("date", "")), _parse_iso_dt(b.get("date", ""))
    if da and db and abs((da - db).days) > 21:
        return False

    ta = _content_tokens(a.get("title_orig", ""))
    tb = _content_tokens(b.get("title_orig", ""))
    inter = ta & tb

    gba = _norm_ascii(a.get("matched_global_brand", ""))
    gbb = _norm_ascii(b.get("matched_global_brand", ""))
    if gba and gba == gbb and len(inter) >= 1:
        # Exclude trivial match where the only shared token IS the brand name itself
        non_brand_inter = {tok for tok in inter if tok not in gba}
        if non_brand_inter:
            return True

    ba = str(a.get("brand") or "").strip()
    bb = str(b.get("brand") or "").strip()
    if ba not in _GENERIC_BRAND_PLACEHOLDERS and bb not in _GENERIC_BRAND_PLACEHOLDERS:
        if _norm_ascii(ba) == _norm_ascii(bb) and len(inter) >= 2:
            return True

    specific_inter = {tok for tok in inter if tok not in _GENERIC_OVERLAP_IGNORE}
    if ta and tb and len(inter) >= 3 and len(specific_inter) >= 2:
        overlap = len(inter) / min(len(ta), len(tb))
        if overlap >= 0.65:
            return True
    return False


def merge_cross_source_alerts(alerts: list[dict[str, Any]]) -> list[dict[str, Any]]:
    n = len(alerts)
    parent = list(range(n))

    def find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(x: int, y: int) -> None:
        rx, ry = find(x), find(y)
        if rx != ry:
            parent[ry] = rx

    for i in range(n):
        for j in range(i + 1, n):
            if _alerts_match_cross_source(alerts[i], alerts[j]):
                union(i, j)

    groups: dict[int, list[dict[str, Any]]] = {}
    for idx, a in enumerate(alerts):
        groups.setdefault(find(idx), []).append(a)

    merged: list[dict[str, Any]] = []
    for cluster in groups.values():
        if len(cluster) == 1:
            one = dict(cluster[0])
            one["also_reported_by"] = []
            one["all_source_codes"] = [one["source_code"]]
            merged.append(one)
            continue

        cluster.sort(
            key=lambda x: (
                0 if x.get("source_code") in DORIT_CORE_SOURCES else 1,
                0 if x.get("image_url") else 1,
                int(x.get("severity") or 3),
                int(x.get("priority_group") or 7),
                -len(str(x.get("title_orig") or "")),
            )
        )
        primary = dict(cluster[0])
        min_sev = min(int(x.get("severity") or 3) for x in cluster)
        if min_sev < int(primary.get("severity") or 3):
            primary["severity"] = min_sev
            primary["severity_he"] = (
                "אדום — קריטי" if min_sev == 1 else ("כתום — בינוני" if min_sev == 2 else "צהוב — אופק")
            )
        min_pg = min(int(x.get("priority_group") or 7) for x in cluster)
        if min_pg < int(primary.get("priority_group") or 7):
            primary["priority_group"] = min_pg
            primary["priority_group_he"] = PRIORITY_GROUP_LABELS[min_pg]

        also: list[dict[str, Any]] = []
        seen_src_codes = {primary["source_code"]}
        for sib in cluster[1:]:
            if not primary.get("image_url") and sib.get("image_url"):
                primary["image_url"] = sib["image_url"]
            if not primary.get("gtin") and sib.get("gtin"):
                primary["gtin"] = sib["gtin"]
            sc = sib.get("source_code", "")
            if sc and sc not in seen_src_codes:
                seen_src_codes.add(sc)
                also.append({
                    "source_code": sc,
                    "source_name_he": sib.get("source_name_he", sc),
                    "source_url": sib.get("source_url", ""),
                    "date": sib.get("date", ""),
                    "title_orig": sib.get("title_orig", ""),
                })
        primary["also_reported_by"] = also
        primary["all_source_codes"] = [primary["source_code"], *[s["source_code"] for s in also]]
        merged.append(primary)
    return merged


def clean_openfda_product(prod: str) -> str:
    raw = strip_html(prod or "")
    s = raw
    s = re.sub(r"\bItem\s*#?\s*[\w\-]+", " ", s, flags=re.I)
    s = re.sub(r"\b\d+/\d+\s*(?:CT|CS|PK|OZ|LB)\b", " ", s, flags=re.I)
    s = re.sub(r"\bBulk\s+\d+\s*(?:CT|CS|PK)\b", " ", s, flags=re.I)
    s = re.sub(r"\b(?:Best\s+by|Use\s+by|Sell\s+by|Exp(?:iration)?)\s*(?:Date)?[:\s].*$", " ", s, flags=re.I)
    s = re.sub(r"\bUPC[:\s#]*[\d\-\s]+", " ", s, flags=re.I)
    s = re.sub(r"\bCase\s+\d+.*$", " ", s, flags=re.I)
    s = re.sub(r"\bNet\s+Wt\.?.*$", " ", s, flags=re.I)
    s = re.sub(r"\bKeep\s+(?:refrigerated|frozen).*$", " ", s, flags=re.I)
    s = re.sub(r"\bDistributed\s+by.*$", " ", s, flags=re.I)
    s = re.sub(r"\bPackaged\s+in.*$", " ", s, flags=re.I)
    s = re.sub(r"\bManufactured\s+(?:by|for).*$", " ", s, flags=re.I)
    s = re.sub(r"[,;:\-\s]+$", "", s)
    s = re.sub(r"^\s*[,;:\-]+", "", s)
    s = re.sub(r"\s*,\s*,+", ", ", s)
    s = re.sub(r"\s{2,}", " ", s).strip(" ,;:-")
    if len(s) < 6:
        return raw[:100].strip()
    return s


def _summarize_openfda_group_title(clean_prods: list[str]) -> str:
    unique_p: list[str] = []
    seen_p: set[str] = set()
    for p in clean_prods:
        k = p.lower()
        if k not in seen_p:
            seen_p.add(k)
            unique_p.append(p)
    if not unique_p:
        return "מוצר מזון"
    if len(unique_p) == 1:
        return unique_p[0][:100]
    split_words = [p.split() for p in unique_p]
    prefix_words: list[str] = []
    for col in zip(*split_words):
        if len({w.lower() for w in col}) == 1:
            prefix_words.append(col[0])
        else:
            break
    if len(prefix_words) >= 3:
        plen = len(prefix_words)
        suffixes = [" ".join(ws[plen:]) for ws in split_words if len(ws) > plen]
        prefix = " ".join(prefix_words).strip(" ,;:-")
        if suffixes:
            joined = f"{prefix} ({', '.join(suffixes[:3])})"
            if len(joined) <= 105:
                return joined
        return prefix[:95]
    return unique_p[0][:95]


class Translator:
    def __init__(self) -> None:
        self.cache = load_cache()
        self.new_calls = 0
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": HEADERS["User-Agent"]})

    def to_he(self, text: str, sl: str = "en") -> str:
        clean = (text or "").strip()
        if not clean:
            return ""
        # Skip if already mostly Hebrew
        he_chars = sum(1 for ch in clean if "\u0590" <= ch <= "\u05FF")
        if he_chars > len(clean) * 0.4:
            return clean
        clean_short = clean[:480]
        h = _translation_cache_key(sl, clean_short)
        if h in self.cache:
            return self.cache[h]
        if self.new_calls >= MAX_NEW_TRANSLATIONS:
            return clean_short
        prep, placeholders = prepare_text_for_translation(clean_short, sl)
        try:
            resp = self.session.get(
                "https://translate.googleapis.com/translate_a/single",
                params={
                    "client": "gtx",
                    "sl": sl,
                    "tl": "he",
                    "dt": "t",
                    "q": prep,
                },
                timeout=6,
            )
            self.new_calls += 1
            if resp.status_code == 200:
                data = resp.json()
                translated = "".join(seg[0] for seg in data[0] if seg and seg[0]).strip()
                if translated:
                    polished = postprocess_hebrew(translated, placeholders)
                    self.cache[h] = polished
                    time.sleep(0.12)
                    return polished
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
        origin_he = ", ".join(translate_country(c) for c in origins) if origins else "לא צוין"
        cls = classify_alert(f"{subj} {cat}", "EU_RASFF", nclass, rdec, nclass, category_orig=cat, origin_country_he=origin_he)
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
        cls = classify_alert(f"{title_orig} {subcat} {hazard_orig}", "FR_RAPPELCONSO", brand=brand, category_orig=subcat, origin_country_he="צרפת")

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
        return "התרעה עם מותג מושחר: פנייה לנקודת קשר בינלאומית (INFOSAN / RASFF) לקבלת פרטים מלאים והשוואה קטגוריאלית בש.ה.מ."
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
        if any(pk in low for pk in ("pet food", "dog food", "cat food", "animal feed")):
            return False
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
            cls = classify_alert(low_td, "US_FDA_LIVE", brand=brand, origin_country_he="ארצות הברית")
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
    url = "https://api.fda.gov/food/enforcement.json?sort=report_date:desc&limit=40"
    resp = request_with_retry("GET", url, headers=HEADERS, timeout=18)
    items = resp.json().get("results", [])

    def _class_rank(cls_str: str) -> int:
        c = (cls_str or "").lower()
        if "class i" in c and "class ii" not in c and "class iii" not in c:
            return 1
        if "class ii" in c and "class iii" not in c:
            return 2
        if "class iii" in c:
            return 3
        return 4

    grouped: dict[str, list[dict[str, Any]]] = {}
    for it in items:
        ref = str(it.get("recall_number") or it.get("event_id") or "").strip()
        if not ref:
            continue
        event_id = str(it.get("event_id") or "").strip()
        firm = (it.get("recalling_firm") or "לא צוין").strip()
        reason = strip_html(it.get("reason_for_recall") or "")[:240]
        rdate = parse_date_iso(it.get("report_date", ""))
        gkey = f"EV:{event_id}" if event_id else f"FB:{firm.lower()}|{reason[:80].lower()}|{rdate}"
        grouped.setdefault(gkey, []).append(it)

    alerts = []
    for gkey, rows in grouped.items():
        first = rows[0]
        firm = (first.get("recalling_firm") or "לא צוין").strip()
        event_id = str(first.get("event_id") or "").strip()
        ref = str(event_id or first.get("recall_number") or "")
        if len(rows) == 1:
            ref = str(first.get("recall_number") or event_id)
        reason = strip_html(first.get("reason_for_recall") or "")[:240]
        country = (first.get("country") or "United States").strip()
        rdate = max(parse_date_iso(r.get("report_date", "")) for r in rows)
        best_cls_str = min((str(r.get("classification") or "").strip() for r in rows), key=_class_rank)

        clean_prods = [clean_openfda_product(r.get("product_description") or "") for r in rows]
        summary_prod = _summarize_openfda_group_title(clean_prods)
        title_orig = f"{firm} — {summary_prod}"

        lot_parts: list[str] = []
        seen_lots: set[str] = set()
        for r, cp in zip(rows, clean_prods):
            rnum = str(r.get("recall_number") or "").strip()
            ci = strip_html(r.get("code_info") or "")[:100]
            part = f"{rnum}: {cp[:45]}" if len(rows) > 1 else (ci or "לא צוין")
            if len(rows) > 1 and ci:
                part += f" [{ci[:45]}]"
            if part not in seen_lots:
                seen_lots.add(part)
                lot_parts.append(part)
        lot_info = " | ".join(lot_parts)[:260] or "לא צוין"

        src_url = (
            f"https://www.accessdata.fda.gov/scripts/ires/?Event={event_id}"
            if event_id else "https://open.fda.gov/apis/food/enforcement/"
        )
        cls_text = f"{' '.join(clean_prods)} {reason}"
        cls = classify_alert(
            cls_text,
            "US_OPENFDA",
            source_class=best_cls_str,
            brand=firm,
            origin_country_he=translate_country(country),
        )
        alerts.append({
            "id": f"US_OPENFDA:{ref}",
            "source_code": "US_OPENFDA",
            "source_name_he": "FDA — דוחות אכיפה",
            "source_ref": ref,
            "date": rdate,
            "title_orig": title_orig,
            "hazard_orig": reason,
            "brand": firm,
            "manufacturer": firm,
            "category_orig": "food enforcement",
            "reporting_country_he": "ארצות הברית",
            "origin_country_he": translate_country(country),
            "origin_countries_orig": [country],
            "lot_info": lot_info,
            "gtin": "",
            "image_url": "",
            "source_url": src_url,
            "raw_class": best_cls_str,
            "sku_count": len(rows),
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
        cls = classify_alert(f"{title} {desc}", "CA_CFIA", brand=brand, origin_country_he="קנדה")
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
        cls = classify_alert(f"{title} {prob_txt}", "UK_FSA", source_class=tcode, origin_country_he="בריטניה")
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


def fetch_ie_fsai() -> tuple[list[dict[str, Any]], dict[str, Any]]:
    alerts: list[dict[str, Any]] = []
    seen_urls: set[str] = set()
    pages = [
        ("Food Alert", "https://www.fsai.ie/news-and-alerts/food-alerts", r'/news-and-alerts/food-alerts/[^"#?]+'),
        ("Allergen Alert", "https://www.fsai.ie/news-and-alerts/allergen-alerts", r'/news-and-alerts/allergen-alerts/[^"#?]+'),
    ]
    for label, page_url, pat in pages:
        try:
            resp = request_with_retry("GET", page_url, retries=2, backoff=(2, 5), headers=HEADERS, timeout=14)
            matches = re.findall(rf'<a[^>]+href="({pat})"[^>]*>([\s\S]*?)</a>', resp.text)
            for rel_url, raw_txt in matches:
                if rel_url.rstrip("/").endswith(("food-alerts", "allergen-alerts")):
                    continue
                full_url = "https://www.fsai.ie" + rel_url
                if full_url in seen_urls:
                    continue
                title = strip_html(raw_txt)
                title = re.sub(r"^(?:product\s+image\s+(?:of\s+)?|image\s+of\s+[^A-Z]{0,6}|.+?\s+product\s+image\s+)", "", title, flags=re.I).strip()
                title = re.sub(r"^Image\s+of\s+.+?(?=(?:Recall|Undeclared|Presence|Allergen|Update|Extension|Notice)\b)", "", title, flags=re.I).strip()
                if len(title) < 12 or title.lower() in ("read more", "view alert"):
                    continue
                seen_urls.add(full_url)
                ref = hashlib.sha1(full_url.encode("utf-8")).hexdigest()[:12]
                sc = "AA" if label == "Allergen Alert" else "FSAI Alert"
                cls = classify_alert(title, "IE_FSAI", source_class=sc, origin_country_he="אירלנד")
                alerts.append({
                    "id": f"IE_FSAI:{ref}",
                    "source_code": "IE_FSAI",
                    "source_name_he": "אירלנד",
                    "source_ref": ref,
                    "date": datetime.now(timezone.utc).strftime("%Y-%m-%d"),
                    "title_orig": title,
                    "hazard_orig": f"{label}: {title}"[:240],
                    "brand": "ראה כותרת",
                    "manufacturer": "ראה מקור",
                    "category_orig": label.lower(),
                    "reporting_country_he": "אירלנד",
                    "origin_country_he": "אירלנד (או מופץ באירלנד)",
                    "origin_countries_orig": ["Ireland"],
                    "lot_info": "ראה פירוט אצוות בקישור",
                    "gtin": "",
                    "image_url": "",
                    "source_url": full_url,
                    "raw_class": label,
                    **cls,
                })
                if len(alerts) >= 20:
                    break
        except Exception:
            continue

    # Fallback via Google News site:fsai.ie if direct scrape returned nothing
    if not alerts:
        g_url = "https://news.google.com/rss/search?q=site:fsai.ie/news-and-alerts+when:45d&hl=en-IE&gl=IE&ceid=IE:en"
        resp = request_with_retry("GET", g_url, retries=2, backoff=(2, 5), headers=HEADERS, timeout=14)
        root = ET.fromstring(resp.content)
        for item in root.findall(".//item")[:18]:
            title = re.sub(r"\s*-\s*Food Safety Authority of Ireland.*$", "", strip_html(item.findtext("title") or ""), flags=re.I)
            link = (item.findtext("link") or "").strip()
            pub = (item.findtext("pubDate") or "").strip()
            ref = hashlib.sha1((link or title).encode("utf-8")).hexdigest()[:12]
            cls = classify_alert(title, "IE_FSAI", source_class="FSAI Alert", origin_country_he="אירלנד")
            alerts.append({
                "id": f"IE_FSAI:{ref}",
                "source_code": "IE_FSAI",
                "source_name_he": "אירלנד",
                "source_ref": ref,
                "date": parse_date_iso(pub),
                "title_orig": title,
                "hazard_orig": title[:240],
                "brand": "ראה כותרת",
                "manufacturer": "ראה מקור",
                "category_orig": "food alert",
                "reporting_country_he": "אירלנד",
                "origin_country_he": "אירלנד (או מופץ באירלנד)",
                "origin_countries_orig": ["Ireland"],
                "lot_info": "ראה קישור מקור",
                "gtin": "",
                "image_url": "",
                "source_url": link or "https://www.fsai.ie/news-and-alerts/food-alerts",
                "raw_class": "FSAI Alert",
                **cls,
            })

    if not alerts:
        raise RuntimeError("FSAI Ireland returned 0 alerts")
    return alerts, {"code": "IE_FSAI", "name_he": "אירלנד", "status": "ok", "count": len(alerts)}


def fetch_hk_cfs() -> tuple[list[dict[str, Any]], dict[str, Any]]:
    alerts: list[dict[str, Any]] = []
    seen_titles: set[str] = set()

    # Tier 1: Official DATA.GOV.HK XML feed in English
    try:
        xml_url = "https://www.cfs.gov.hk/filemanager/foodalert/english/foodalert_datagovhk.xml"
        resp = request_with_retry("GET", xml_url, retries=2, backoff=(2, 5), headers=HEADERS, timeout=14)
        root = ET.fromstring(resp.content)
        for item in root.findall(".//item")[:15]:
            title = strip_html(item.findtext("title") or "")
            desc = strip_html(item.findtext("description") or "")
            link = (item.findtext("link") or "").strip()
            pub = (item.findtext("pubDate") or "").strip()
            if not title:
                continue
            key_t = title.lower()[:80]
            seen_titles.add(key_t)
            ref = hashlib.sha1((link or title).encode("utf-8")).hexdigest()[:12]
            cls = classify_alert(f"{title} {desc}", "HK_CFS", source_class="CFS Alert", origin_country_he="הונג קונג")
            alerts.append({
                "id": f"HK_CFS:{ref}",
                "source_code": "HK_CFS",
                "source_name_he": "הונג קונג",
                "source_ref": ref,
                "date": parse_date_iso(pub),
                "title_orig": title,
                "hazard_orig": (desc[:240] if desc else title[:240]),
                "brand": "ראה כותרת",
                "manufacturer": "ראה מקור",
                "category_orig": "food alert",
                "reporting_country_he": "הונג קונג",
                "origin_country_he": "הונג קונג (או מיובא)",
                "origin_countries_orig": ["Hong Kong"],
                "lot_info": "ראה קישור מקור",
                "gtin": "",
                "image_url": "",
                "source_url": link or "https://www.cfs.gov.hk/english/whatsnew/whatsnew_fa/whatsnew_fa.html",
                "raw_class": "CFS Official XML",
                **cls,
            })
    except Exception:
        pass

    # Tier 2: Supplement with fresh CFS press releases via Google News RSS
    try:
        g_url = "https://news.google.com/rss/search?q=site:cfs.gov.hk+when:45d&hl=en-HK&gl=HK&ceid=HK:en"
        resp = request_with_retry("GET", g_url, retries=2, backoff=(2, 5), headers=HEADERS, timeout=14)
        root = ET.fromstring(resp.content)
        for item in root.findall(".//item")[:20]:
            title = strip_html(item.findtext("title") or "")
            title = re.sub(r"\s*-\s*Centre for Food Safety.*$", "", title, flags=re.I)
            title = re.sub(r"^Press Release\s*-\s*", "", title, flags=re.I)
            if not title or not any(w in title.lower() for w in ("not to consume", "recall", "detect", "allerg", "bacteria", "pesticide", "patulin", "salmonella", "listeria", "coliform", "metal", "urges public", "food alert")):
                continue
            key_t = title.lower()[:80]
            if key_t in seen_titles:
                continue
            seen_titles.add(key_t)
            link = (item.findtext("link") or "").strip()
            pub = (item.findtext("pubDate") or "").strip()
            ref = hashlib.sha1((link or title).encode("utf-8")).hexdigest()[:12]
            cls = classify_alert(title, "HK_CFS", source_class="CFS Press Release", origin_country_he="הונג קונג")
            alerts.append({
                "id": f"HK_CFS:{ref}",
                "source_code": "HK_CFS",
                "source_name_he": "הונג קונג",
                "source_ref": ref,
                "date": parse_date_iso(pub),
                "title_orig": title,
                "hazard_orig": title[:240],
                "brand": "ראה כותרת",
                "manufacturer": "ראה מקור",
                "category_orig": "food alert",
                "reporting_country_he": "הונג קונג",
                "origin_country_he": "הונג קונג (או מיובא)",
                "origin_countries_orig": ["Hong Kong"],
                "lot_info": "ראה קישור מקור",
                "gtin": "",
                "image_url": "",
                "source_url": link or "https://www.cfs.gov.hk/english/whatsnew/whatsnew_fa/whatsnew_fa.html",
                "raw_class": "CFS Live",
                **cls,
            })
            if len(alerts) >= 20:
                break
    except Exception:
        pass

    if not alerts:
        raise RuntimeError("Hong Kong CFS returned 0 alerts")
    return alerts, {"code": "HK_CFS", "name_he": "הונג קונג", "status": "ok", "count": len(alerts)}


def fetch_kr_mfds() -> tuple[list[dict[str, Any]], dict[str, Any]]:
    kr_key = (os.getenv("KR_API_KEY") or "sample").strip()
    max_rows = 25 if kr_key != "sample" else 5
    alerts: list[dict[str, Any]] = []

    # I0490: Domestic food recalls with barcode, reason, manufacturer
    try:
        u1 = f"http://openapi.foodsafetykorea.go.kr/api/{kr_key}/I0490/json/1/{max_rows}"
        r1 = request_with_retry("GET", u1, retries=2, backoff=(2, 5), headers=HEADERS, timeout=14)
        rows = (r1.json().get("I0490") or {}).get("row") or []
        for it in rows:
            prod = strip_html(it.get("PRDTNM") or "")
            reason = strip_html(it.get("RTRVLPRVNS") or "")
            firm = strip_html(it.get("BSSHNM") or "לא צוין")
            brcd = strip_html(it.get("BRCDNO") or "")
            dt_raw = strip_html(it.get("CRET_DTM") or it.get("RTRVL_DSCTN_DT") or "")
            date_iso = parse_date_iso(dt_raw[:10]) if dt_raw else datetime.now(timezone.utc).strftime("%Y-%m-%d")
            title = f"{firm} — {prod}" if prod else f"{firm} — החזרת מזון"
            ref = hashlib.sha1(f"I0490|{firm}|{prod}|{dt_raw}".encode("utf-8")).hexdigest()[:12]
            cls = classify_alert(f"{prod} {reason} {firm}", "KR_MFDS", source_class="MFDS Recall", brand=firm, origin_country_he="דרום קוריאה")
            alerts.append({
                "id": f"KR_MFDS:{ref}",
                "source_code": "KR_MFDS",
                "source_name_he": "דרום קוריאה",
                "source_ref": ref,
                "date": date_iso,
                "title_orig": title,
                "hazard_orig": reason or "החזרת מזון יזומה / צו רשות",
                "brand": firm,
                "manufacturer": firm,
                "category_orig": strip_html(it.get("PRDLST_TYPE") or "food recall"),
                "reporting_country_he": "דרום קוריאה",
                "origin_country_he": "דרום קוריאה",
                "origin_countries_orig": ["South Korea"],
                "lot_info": strip_html(it.get("DISTBTMLMT") or "ראה מקור"),
                "gtin": brcd if re.fullmatch(r"\d{8,14}", brcd) else "",
                "image_url": "",
                "source_url": "https://www.foodsafetykorea.go.kr/portal/fooddanger/rtrvl.do?menu_grp=MENU_NEW02&menu_no=2713",
                "raw_class": "MFDS I0490",
                **cls,
            })
    except Exception:
        pass

    # I2810: MFDS Overseas food hazard / recall notices
    try:
        u2 = f"http://openapi.foodsafetykorea.go.kr/api/{kr_key}/I2810/json/1/{max_rows}"
        r2 = request_with_retry("GET", u2, retries=2, backoff=(2, 5), headers=HEADERS, timeout=14)
        rows2 = (r2.json().get("I2810") or {}).get("row") or []
        for it in rows2:
            tit = strip_html(it.get("DETECT_TITL") or "")
            body = strip_html(it.get("BDT") or "")
            dt_raw = strip_html(it.get("RGST_DTM") or it.get("CRET_DTM") or "")
            m_dt = re.search(r"(\d{4})[.\-/]\s*(\d{1,2})[.\-/]\s*(\d{1,2})", body)
            if m_dt:
                date_iso = f"{m_dt.group(1)}-{int(m_dt.group(2)):02d}-{int(m_dt.group(3)):02d}"
            else:
                date_iso = parse_date_iso(dt_raw[:10])
            ref = hashlib.sha1(f"I2810|{tit}|{body[:60]}".encode("utf-8")).hexdigest()[:12]
            cls = classify_alert(f"{tit} {body[:200]}", "KR_MFDS", source_class="MFDS Foreign Notice", origin_country_he="דרום קוריאה (דיווח חו\"ל)")
            alerts.append({
                "id": f"KR_MFDS:{ref}",
                "source_code": "KR_MFDS",
                "source_name_he": "דרום קוריאה",
                "source_ref": ref,
                "date": date_iso,
                "title_orig": f"{tit} — {body[:100]}" if tit else body[:120],
                "hazard_orig": body[:240] or tit,
                "brand": "ראה כותרת",
                "manufacturer": "ראה מקור",
                "category_orig": "overseas hazard",
                "reporting_country_he": "דרום קוריאה",
                "origin_country_he": "דיווח בינלאומי (דרך קוריאה)",
                "origin_countries_orig": ["South Korea"],
                "lot_info": "ראה קישור מקור",
                "gtin": "",
                "image_url": "",
                "source_url": "https://www.mfds.go.kr/eng/brd/m_61/list.do",
                "raw_class": "MFDS I2810",
                **cls,
            })
    except Exception:
        pass

    if not alerts:
        raise RuntimeError("South Korea MFDS returned 0 alerts")
    return alerts, {"code": "KR_MFDS", "name_he": "דרום קוריאה", "status": "ok", "count": len(alerts)}


def fetch_sg_sfa() -> tuple[list[dict[str, Any]], dict[str, Any]]:
    alerts: list[dict[str, Any]] = []
    # Tier 1: Official Singapore Food Agency Food Alerts RSS
    try:
        rss_url = "https://www.sfa.gov.sg/rss/annual-listing-food-alerts"
        resp = request_with_retry("GET", rss_url, retries=2, backoff=(2, 5), headers=HEADERS, timeout=14)
        root = ET.fromstring(resp.content)
        for item in root.findall(".//item")[:20]:
            title = strip_html(item.findtext("title") or "")
            desc = strip_html(item.findtext("description") or "")
            link = (item.findtext("link") or "").strip()
            pub = (item.findtext("pubDate") or "").strip()
            if not title:
                continue
            ref = hashlib.sha1((link or title).encode("utf-8")).hexdigest()[:12]
            brand = title.split("brand")[0].replace("Recall of", "").strip()[:50] if "brand" in title.lower() else "ראה כותרת"
            cls = classify_alert(f"{title} {desc}", "SG_SFA", source_class="SFA Food Alert", brand=brand, origin_country_he="סינגפור")
            alerts.append({
                "id": f"SG_SFA:{ref}",
                "source_code": "SG_SFA",
                "source_name_he": "סינגפור",
                "source_ref": ref,
                "date": parse_date_iso(pub),
                "title_orig": title,
                "hazard_orig": (desc[:240] if desc else title[:240]),
                "brand": brand or "ראה כותרת",
                "manufacturer": "ראה מקור",
                "category_orig": "food alert",
                "reporting_country_he": "סינגפור",
                "origin_country_he": "סינגפור (או מיובא)",
                "origin_countries_orig": ["Singapore"],
                "lot_info": "ראה קישור מקור",
                "gtin": "",
                "image_url": "",
                "source_url": link or "https://www.sfa.gov.sg/news-publications/newsroom",
                "raw_class": "SFA Food Alert",
                **cls,
            })
    except Exception:
        pass

    # Tier 2 fallback: Google News site:sfa.gov.sg recalls
    if not alerts:
        g_url = "https://news.google.com/rss/search?q=site:sfa.gov.sg+recall+when:60d&hl=en-SG&gl=SG&ceid=SG:en"
        resp = request_with_retry("GET", g_url, retries=2, backoff=(2, 5), headers=HEADERS, timeout=14)
        root = ET.fromstring(resp.content)
        for item in root.findall(".//item")[:18]:
            title = re.sub(r"\s*-\s*Singapore Food Agency.*$", "", strip_html(item.findtext("title") or ""), flags=re.I)
            link = (item.findtext("link") or "").strip()
            pub = (item.findtext("pubDate") or "").strip()
            if not title:
                continue
            ref = hashlib.sha1((link or title).encode("utf-8")).hexdigest()[:12]
            cls = classify_alert(title, "SG_SFA", source_class="SFA Live", origin_country_he="סינגפור")
            alerts.append({
                "id": f"SG_SFA:{ref}",
                "source_code": "SG_SFA",
                "source_name_he": "סינגפור",
                "source_ref": ref,
                "date": parse_date_iso(pub),
                "title_orig": title,
                "hazard_orig": title[:240],
                "brand": "ראה כותרת",
                "manufacturer": "ראה מקור",
                "category_orig": "food alert",
                "reporting_country_he": "סינגפור",
                "origin_country_he": "סינגפור (או מיובא)",
                "origin_countries_orig": ["Singapore"],
                "lot_info": "ראה קישור מקור",
                "gtin": "",
                "image_url": "",
                "source_url": link or "https://www.sfa.gov.sg/news-publications/newsroom",
                "raw_class": "SFA Live",
                **cls,
            })

    if not alerts:
        raise RuntimeError("Singapore SFA returned 0 alerts")
    return alerts, {"code": "SG_SFA", "name_he": "סינגפור", "status": "ok", "count": len(alerts)}


def main() -> None:
    t_start = time.time()
    fetchers = [
        ("EU_RASFF", "האיחוד האירופי", fetch_eu_rasff),
        ("US_FDA_LIVE", "FDA — פרסומים שוטפים", fetch_fda_live),
        ("US_OPENFDA", "FDA — דוחות אכיפה", fetch_openfda),
        ("IE_FSAI", "אירלנד", fetch_ie_fsai),
        ("HK_CFS", "הונג קונג", fetch_hk_cfs),
        ("SG_SFA", "סינגפור", fetch_sg_sfa),
        ("KR_MFDS", "דרום קוריאה", fetch_kr_mfds),
        ("FR_RAPPELCONSO", "צרפת", fetch_rappelconso),
        ("UK_FSA", "בריטניה", fetch_uk_fsa),
        ("CA_CFIA", "קנדה", fetch_cfia_rss),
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
            meta["is_dorit_core"] = code in DORIT_CORE_SOURCES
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
                    "is_dorit_core": code in DORIT_CORE_SOURCES,
                    "error": f"שמור מריצה קודמת: {err_msg}",
                })
                print(f"[STALE] {code} failed ({err_msg}) — kept {len(fallback_items)} previous alerts", flush=True)
            else:
                sources_meta.append({
                    "code": code,
                    "name_he": name_he,
                    "status": "error",
                    "count": 0,
                    "is_dorit_core": code in DORIT_CORE_SOURCES,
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

    # Deduplicate by id, then merge cross-source duplicates into unified alerts
    seen: set[str] = set()
    unique_alerts: list[dict[str, Any]] = []
    for a in all_alerts:
        if a["id"] in seen:
            continue
        seen.add(a["id"])
        unique_alerts.append(a)

    before_merge = len(unique_alerts)
    unique_alerts = merge_cross_source_alerts(unique_alerts)
    if len(unique_alerts) < before_merge:
        print(f"Merged cross-source duplicates: {before_merge} -> {len(unique_alerts)} alerts", flush=True)

    # Sort by Dorit priority group first, then newest date (category-first, no severity ranking)
    unique_alerts.sort(key=lambda x: (x.get("priority_group", 7), -int((x.get("date") or "0000-00-00").replace("-", "")[:8] or "0")))
    unique_alerts = unique_alerts[:MAX_TOTAL_ALERTS]

    # Translate title & hazard_summary into Hebrew with persistent v2 cache (parallel for speed)
    from concurrent.futures import ThreadPoolExecutor, as_completed
    tr = Translator()
    pending_items: list[tuple[str, str, str]] = []
    seen_keys: set[str] = set()
    for a in unique_alerts:
        sl = SOURCE_LANG_MAP.get(a.get("source_code", ""), "en")
        for field in ("title_orig", "hazard_orig"):
            txt = (a.get(field) or "").strip()
            if not txt:
                continue
            he_chars = sum(1 for ch in txt if "\u0590" <= ch <= "\u05FF")
            if he_chars > len(txt) * 0.4:
                continue
            short_t = txt[:480]
            h = _translation_cache_key(sl, short_t)
            if h not in tr.cache and h not in seen_keys:
                seen_keys.add(h)
                pending_items.append((h, sl, short_t))

    to_fetch = pending_items[:MAX_NEW_TRANSLATIONS]
    if to_fetch:
        print(f"Translating {len(to_fetch)} unique text(s) to Hebrew (v2)...", flush=True)

        def _translate_one(item: tuple[str, str, str]) -> tuple[str, str | None]:
            h_key, sl, t = item
            prep, placeholders = prepare_text_for_translation(t, sl)
            try:
                r = requests.get(
                    "https://translate.googleapis.com/translate_a/single",
                    params={"client": "gtx", "sl": sl, "tl": "he", "dt": "t", "q": prep},
                    headers={"User-Agent": HEADERS["User-Agent"]},
                    timeout=6,
                )
                if r.status_code == 200:
                    data = r.json()
                    out = "".join(seg[0] for seg in data[0] if seg and seg[0]).strip()
                    if out:
                        return h_key, postprocess_hebrew(out, placeholders)
            except Exception:
                pass
            return h_key, None

        done = 0
        with ThreadPoolExecutor(max_workers=6) as pool:
            futs = [pool.submit(_translate_one, it) for it in to_fetch]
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
        sl = SOURCE_LANG_MAP.get(a.get("source_code", ""), "en")
        for src_f, dst_f in (("title_orig", "title_he"), ("hazard_orig", "hazard_he")):
            txt = (a.get(src_f) or "").strip()
            short_t = txt[:480]
            h = _translation_cache_key(sl, short_t)
            cached = tr.cache.get(h, short_t)
            a[dst_f] = postprocess_hebrew(cached, {}) if h in tr.cache else cached
        if int(a.get("sku_count") or 1) > 1 and "פריטים באירוע" not in a["title_he"]:
            a["title_he"] = f"{a['title_he']} ({int(a['sku_count'])} פריטים באירוע)"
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
