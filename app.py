"""
Electricity Bill Analyzer
-------------------------
Upload electricity bill PDFs (one centre or many) and see:
  1. Key numbers: units, demand, amount, due date
  2. Red flags: anything that looks wrong or costs extra, with the Rs impact
  3. A month-on-month view per centre, plus a centre-vs-centre comparison

How it works (top to bottom in this file):
  PDF -> text (pdfplumber; AI reads scanned PDFs if a key is set)
      -> fields (regex with English + Hindi + Marathi labels; AI fills gaps, any language)
      -> checks (plain Python rules)
      -> Streamlit screen

Run locally:  streamlit run app.py
"""

import base64
import hashlib
import io
import json
import os
import re
import unicodedata
from datetime import date, datetime
from pathlib import Path

import pandas as pd
import pdfplumber
import streamlit as st

# =============================================================================
# 1. SETTINGS - change these numbers to change how strict the checks are
# =============================================================================
PF_MIN = 0.90                # power factor below this gets a surcharge
PF_SURCHARGE_RATE = 0.02     # used only to ESTIMATE the surcharge if the bill doesn't show it (2% of energy)
DUTY_RATE = 0.05             # electricity duty = 5% of (energy + demand charges)
JUMP_LIMIT = 0.20            # flag if units or amount rise more than 20% vs last month
DUE_SOON_DAYS = 7            # flag if the due date is within this many days
MIN_BILLING_PCT = 0.75       # utilities often bill at least 75% of contract demand
TOLERANCE_RS = 1.0           # ignore rounding differences smaller than Rs 1
BENCHMARK_PCT = 0.15         # flag a centre whose Rs/kWh is 15% above the median of all centres
MIN_TEXT_CHARS = 30          # less text than this = probably a scanned (image) PDF

AI_MODEL = "claude-opus-5-5" # used only if a key is set AND regex missed a required field
REQUIRED_FIELDS = ["bill_month", "units", "max_demand", "total", "due_date"]

SAMPLE_DIR = Path(__file__).parent / "sample_bills"
TEST_DIR = Path(__file__).parent / "test_bills"


# =============================================================================
# 2. READ THE PDF
# =============================================================================
def pdf_to_text(data: bytes) -> str:
    """Return all text in the PDF. Raises an error if the PDF is damaged or locked."""
    with pdfplumber.open(io.BytesIO(data)) as pdf:
        return "\n".join(page.extract_text() or "" for page in pdf.pages)


def normalise_text(text: str) -> str:
    """Make text easier to search: Indian-script digits -> 0-9, and Rs / ₹ / INR all become 'Rs'."""
    text = "".join(str(unicodedata.decimal(ch)) if ch.isdecimal() else ch for ch in text)  # e.g. १२३ -> 123
    text = re.sub(r"₹|\bINR\b", "Rs ", text)
    return text.replace(" ", " ")


SCRIPTS = {  # Unicode block start/end -> language(s) that use it
    (0x0900, 0x097F): "Devanagari (Hindi / Marathi)", (0x0980, 0x09FF): "Bengali",
    (0x0A00, 0x0A7F): "Gurmukhi (Punjabi)", (0x0A80, 0x0AFF): "Gujarati",
    (0x0B00, 0x0B7F): "Odia", (0x0B80, 0x0BFF): "Tamil", (0x0C00, 0x0C7F): "Telugu",
    (0x0C80, 0x0CFF): "Kannada", (0x0D00, 0x0D7F): "Malayalam",
}


def detect_scripts(text: str) -> list[str]:
    """Which Indian scripts appear in the bill (besides English)?"""
    found = set()
    for ch in text:
        for (lo, hi), name in SCRIPTS.items():
            if lo <= ord(ch) <= hi:
                found.add(name)
    return sorted(found)


# =============================================================================
# 3. PULL FIELDS OUT OF THE TEXT (regex)
# =============================================================================
# Each field has a list of label spellings: English first, then Hindi / Marathi.
# To support a new bill format, usually you only add a label here.
# Other languages (Tamil, Kannada, ...) go through the AI fallback.
NUM = r"([\d,]+(?:\.\d+)?)"   # 28,400 / 3,00,720 (Indian format) / 0.97 / 241,400.00

HEADER_LABELS = {    # field: label alternatives (we read the FIRST number after the label)
    "contract_demand": [r"contract(?:ed)? demand", r"sanctioned (?:load|demand)",
                        r"अनुबंध मांग", r"संविदा मांग", r"स्वीकृत भार", r"मंजूर भार"],
    "max_demand":      [r"(?:recorded )?max(?:imum)?\.? demand", r"\bMDI?\b",
                        r"अधिकतम मांग", r"कमाल मागणी"],
    "power_factor":    [r"(?:avg\.? |average )?power factor(?! (?:surcharge|penalty|rebate|incentive))",
                        r"\bP\.?F\.?\b(?! (?:surcharge|penalty|rebate|incentive))",
                        r"पावर फैक्टर(?! अधिभार)", r"शक्ति गुणांक", r"पॉवर फॅक्टर"],
    "prev_reading":    [r"previous reading", r"opening reading", r"prev\.? reading", r"past reading",
                        r"पिछली रीडिंग", r"पिछला पठन", r"पूर्व पठन", r"मागील रीडिंग"],
    "curr_reading":    [r"current reading", r"closing reading", r"present reading",
                        r"वर्तमान रीडिंग", r"वर्तमान पठन", r"चालू रीडिंग"],
    "mf":              [r"multiplying factor", r"multiplication factor", r"\bM\.?F\.?\b", r"(?<!शक्ती )गुणक"],
    "units":           [r"units consumed", r"net units(?: billed)?", r"units billed",
                        r"total consumption", r"kwh consumed", r"kvah consumed",
                        r"कुल खपत", r"खपत", r"उपभोग", r"एकूण वापर", r"वापर"],
}

CHARGE_LABELS = {    # field: label alternatives (we read the LAST number on the line = amount)
    "demand_charge":  [r"(?<!excess )demand charges?", r"fixed(?: / demand)? charges?",
                       r"(?<!अतिरिक्त )मांग शुल्क", r"स्थायी शुल्क", r"स्थिर आकार"],
    "excess_penalty": [r"excess demand", r"demand penalty", r"अतिरिक्त मांग"],
    "pf_surcharge":   [r"(?:low )?power factor (?:surcharge|penalty)", r"\bP\.?F\.? (?:surcharge|penalty)",
                       r"पावर फैक्टर अधिभार"],
    "duty":           [r"electricity duty", r"\bduty\b", r"विद्युत शुल्क", r"वीज शुल्क"],
    "fuel_charge":    [r"fuel (?:adjustment|surcharge|cost)", r"\bFPPC?A\b", r"\bFAC\b", r"ईंधन", r"इंधन"],
    "dg_charge":      [r"\bDG\b.*charges?", r"diesel"],
    "wheeling_charge": [r"wheeling", r"व्हीलिंग", r"वहीलिंग", r"व्हिलिंग"],
    "arrears":        [r"arrears?", r"previous balance", r"balance b/?f", r"outstanding", r"बकाया", r"थकबाकी"],
    "late_fee":       [r"late payment(?! .*if paid)", r"delayed payment", r"\bL\.?P\.?S\b", r"\bD\.?P\.?S\b",
                       r"विलंब"],
    "rebate":         [r"rebate", r"prompt payment", r"discount", r"छूट", r"सवलत"],
    "total":          [r"total payable", r"total amount (?:due|payable)", r"net payable",
                       r"amount payable(?! after)", r"total bill amount",
                       r"कुल देय राशि", r"कुल देय", r"कुल राशि", r"एकूण देय रक्कम", r"एकूण रक्कम",
                       r"\btotal\b(?! consumption)"],
}
ENERGY_LABELS = [r"energy charges?", r"\benergy\b.*(?:kwh|kvah)", r"ऊर्जा शुल्क", r"ऊर्जा प्रभार", r"वीज आकार"]
NOT_ENERGY = r"duty|fuel|wheeling|व्हीलिंग|शुल्क अधिभार|विद्युत शुल्क"   # lines that mention energy but aren't energy charges

DATE_LABELS = {
    "bill_month": [r"bill(?:ing)? month", r"bill for(?: the month of)?", r"billing period",
                   r"बिल माह", r"बिल का महीना", r"बिल महिना", r"\bmonth\b", r"माह"],
    "due_date":   [r"due date", r"pay by", r"last date(?: for payment)?", r"due on",
                   r"देय तिथि", r"अंतिम तिथि", r"देय दिनांक", r"अंतिम दिनांक"],
}
CONSUMER_ID_LABELS = [r"consumer (?:no|number|id)\.?", r"account (?:no|number)\.?", r"\bCA (?:no|number)\.?",
                      r"service (?:no|connection no)\.?", r"\bK\.? ?No\.?",
                      r"उपभोक्ता संख्या", r"उपभोक्ता क्रमांक", r"खाता संख्या", r"ग्राहक क्रमांक"]
CONSUMER_NAME_LABELS = [r"consumer name", r"account holder", r"name of consumer", r"\bconsumer\b",
                        r"उपभोक्ता का नाम", r"उपभोक्ता", r"ग्राहकाचे नाव"]
CONDITIONAL_WORDS = r"after|if paid|if not paid|यदि|नंतर"   # "LPS if paid after due date" = not charged yet
ESTIMATED_WORDS = r"estimated|average bill|provisional|assessed|door lock|meter (?:faulty|defective)|\bRDF\b|\bIDF\b|अनुमानित|औसत|सरासरी"

INDIAN_MONTHS = {  # Hindi and Marathi month names -> month number
    "जनवरी": 1, "जानेवारी": 1, "फरवरी": 2, "फ़रवरी": 2, "फेब्रुवारी": 2, "मार्च": 3, "अप्रैल": 4, "एप्रिल": 4,
    "मई": 5, "मे": 5, "जून": 6, "जुलाई": 7, "जुलै": 7, "अगस्त": 8, "ऑगस्ट": 8, "सितंबर": 9, "सितम्बर": 9,
    "सप्टेंबर": 9, "अक्टूबर": 10, "अक्तूबर": 10, "ऑक्टोबर": 10, "नवंबर": 11, "नवम्बर": 11, "नोव्हेंबर": 11,
    "दिसंबर": 12, "दिसम्बर": 12, "डिसेंबर": 12,
}


def to_number(s):
    return float(s.replace(",", "")) if s else None


def find_header_number(text, labels):
    for label in labels:
        m = re.search(label + r"[^\d\n]*" + NUM, text, re.IGNORECASE)
        if m:
            return to_number(m.group(1))
    return None


def find_line(text, labels):
    """First line that matches any label (labels in priority order)."""
    for label in labels:
        for line in text.splitlines():
            if re.search(label, line, re.IGNORECASE):
                return line
    return None


def last_number(line):
    numbers = re.findall(NUM, line or "")
    numbers = [n for n in numbers if re.search(r"\d", n)]
    return to_number(numbers[-1]) if numbers else None


def find_rest_of_line(text, labels):
    for label in labels:
        m = re.search(label + r"\s*[:\-/]?\s*(.+)", text, re.IGNORECASE)
        if m:
            return m.group(1).strip()
    return None


def parse_month(s):
    """'October 2026', 'Oct-2026', '11/2026', 'नवंबर 2026', '01-Oct-2026 to ...' -> date(2026, 10, 1)."""
    if not s:
        return None
    m = re.search(r"([A-Za-z]{3})[a-z]*[\s\-/,']*(\d{4})", s)
    if m:
        try:
            return datetime.strptime(m.group(1).title() + " " + m.group(2), "%b %Y").date()
        except ValueError:
            pass
    for name, month in INDIAN_MONTHS.items():
        y = re.search(name + r"[\s\-,]*(\d{4})", s)
        if y:
            return date(int(y.group(1)), month, 1)
    m = re.match(r"\s*(\d{1,2})\s*[/\-.]\s*(\d{4})\b", s)            # 11/2026
    if m and 1 <= int(m.group(1)) <= 12:
        return date(int(m.group(2)), int(m.group(1)), 1)
    d = parse_date(s)
    return d.replace(day=1) if d else None


def parse_date(s):
    """'18 Nov 2026', '18-Nov-26', '18/11/2026', '18-11-2026', '2026-11-18' -> date. Day comes first (India)."""
    if not s:
        return None
    m = re.search(r"\d{4}-\d{2}-\d{2}", s)
    if m:
        return date.fromisoformat(m.group(0))
    m = re.search(r"\d{1,2}[\s\-/.]+[A-Za-z]{3,9}[\s\-/.,]*\d{2,4}|\d{1,2}[\-/.]\d{1,2}[\-/.]\d{2,4}", s)
    if not m:
        return None
    d = pd.to_datetime(m.group(0), dayfirst=True, errors="coerce")
    return None if pd.isna(d) else d.date()


def parse_bill(text: str) -> dict:
    """Turn bill text into a dict of fields. Missing fields are None."""
    bill = {}
    for field, labels in HEADER_LABELS.items():
        bill[field] = find_header_number(text, labels)
    for field, labels in CHARGE_LABELS.items():
        line = find_line(text, labels)
        if field in ("late_fee", "rebate") and line and re.search(CONDITIONAL_WORDS, line, re.IGNORECASE):
            line = None   # only applies if paid late / early, so it's not part of this total
        bill[field] = last_number(line)

    # Who is this bill for? Consumer number if printed, else the name.
    m = find_rest_of_line(text, CONSUMER_ID_LABELS)
    cid = re.search(r"[A-Z0-9][A-Z0-9\-/]{3,}", m or "", re.IGNORECASE)
    name = find_rest_of_line(text, CONSUMER_NAME_LABELS)
    bill["centre"] = cid.group(0) if cid else (re.sub(r"\s{2,}.*", "", name) if name else "Unknown centre")

    bill["bill_month"] = parse_month(find_rest_of_line(text, DATE_LABELS["bill_month"]))
    bill["due_date"] = parse_date(find_rest_of_line(text, DATE_LABELS["due_date"]))

    # Every charge line written as "(quantity unit x rate)  amount", e.g. "(28400 kWh x 8.50) 241,400.00".
    # Handles time-of-day (TOD) and slab billing: several energy lines get added up.
    bill["rate_lines"] = []
    energy_total, energy_qty = 0.0, 0.0
    for line in text.splitlines():
        m = re.search(r"([\d,.]+)\s*(kWh|kVAh|kVA|kW)\s*(?:x|×|\*|@)\s*(?:Rs\.?\s*)?([\d.]+)", line, re.IGNORECASE)
        amount = last_number(line)
        if m and amount is not None:
            qty, unit, rate = to_number(m.group(1)), m.group(2), to_number(m.group(3))
            bill["rate_lines"].append({"line": line.strip(), "qty": qty, "unit": unit, "rate": rate, "amount": amount})
            if re.search(r"\bDG\b|diesel|wheeling|व्हीलिंग|वहीलिंग", line, re.IGNORECASE):
                continue   # DG and wheeling are separate charges, not grid energy
            if unit.lower() in ("kwh", "kvah"):
                energy_total += amount
                energy_qty += qty
                bill["energy_unit"] = unit
            elif "billed_demand" not in bill:
                bill["billed_demand"], bill["demand_rate"], bill["demand_unit"] = qty, rate, unit
    if not energy_total:   # no "(qty x rate)" energy lines: fall back to the plain label
        lines = [l for l in text.splitlines()
                 if any(re.search(lb, l, re.IGNORECASE) for lb in ENERGY_LABELS) and not re.search(NOT_ENERGY, l, re.IGNORECASE)]
        energy_total = sum(last_number(l) or 0 for l in lines) or None
    bill["energy_charge"] = energy_total
    bill["energy_qty"] = energy_qty or None
    bill.setdefault("energy_unit", "kVAh" if re.search(r"kvah", text, re.IGNORECASE) else "kWh")
    bill.setdefault("billed_demand", None)
    bill.setdefault("demand_rate", None)
    bill.setdefault("demand_unit", "kW" if re.search(r"\d\s*kW\b", text) and not re.search(r"kVA\b", text) else "kVA")

    # Power factor: some bills print 86 (%) instead of 0.86, or say "lead"/"lag"
    pf_line = find_line(text, HEADER_LABELS["power_factor"])
    if bill["power_factor"] and 1 < bill["power_factor"] <= 100:
        bill["power_factor"] /= 100
    bill["pf_leading"] = bool(pf_line and re.search(r"\blead", pf_line, re.IGNORECASE))

    bill["estimated"] = bool(re.search(ESTIMATED_WORDS, text, re.IGNORECASE))
    bill["meter_count"] = len(re.findall(r"meter (?:no|number|sr\.? no)", text, re.IGNORECASE))
    bill["mf"] = bill["mf"] or 1.0
    # A charge line that isn't printed at all means zero
    for optional in ["excess_penalty", "pf_surcharge", "fuel_charge", "dg_charge", "wheeling_charge", "arrears", "late_fee", "rebate"]:
        if bill[optional] is None:
            bill[optional] = 0.0
    return bill


# =============================================================================
# 4. OPTIONAL AI - reads scanned PDFs and fills fields regex missed (any language)
# =============================================================================
def get_api_key():
    try:
        key = st.secrets.get("ANTHROPIC_API_KEY")   # Streamlit Cloud: Settings -> Secrets
    except Exception:
        key = None                                   # no secrets file, that's fine
    return key or os.environ.get("ANTHROPIC_API_KEY")


def ask_claude(content) -> str | None:
    """Send one message to Claude and return the text reply (None if no key or anything fails)."""
    key = get_api_key()
    if not key:
        return None
    try:
        import anthropic
        response = anthropic.Anthropic(api_key=key).beta.messages.create(
            model=AI_MODEL,
            max_tokens=4000,
            output_config={"effort": "low"},
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",  # if this model declines, the API retries on another model
            messages=[{"role": "user", "content": content}],
        )
        if response.stop_reason == "refusal":
            return None
        return "".join(b.text for b in response.content if b.type == "text")
    except Exception:
        return None   # AI is a bonus; never let it break the app


def ai_read_scanned_pdf(data: bytes) -> str | None:
    """For image-only PDFs: Claude reads the page and writes the bill out as text with English labels."""
    return ask_claude([
        {"type": "document", "source": {"type": "base64", "media_type": "application/pdf",
                                        "data": base64.b64encode(data).decode()}},
        {"type": "text", "text": "This is an electricity bill. Write out all of its text, one item per line "
                                 "as 'Label  value'. Translate labels to English; copy numbers and dates exactly."},
    ])


def ai_fill_missing(text: str, bill: dict) -> tuple[dict, list]:
    """Ask Claude for required fields regex couldn't find. Works for bills in any Indian language."""
    missing = [f for f in REQUIRED_FIELDS if bill.get(f) is None]
    if not missing:
        return bill, []
    reply = ask_claude(
        "Here is the text of an electricity bill (it may be in an Indian language). Return ONLY a JSON object "
        f"with these keys: {missing}. Use plain numbers (no commas or units). Dates as YYYY-MM-DD; bill_month as "
        "the first day of the billing month. Use null if a value is not in the text.\n\n" + text)
    if not reply:
        return bill, []
    try:
        found = json.loads(reply[reply.find("{"): reply.rfind("}") + 1])
    except ValueError:
        return bill, []
    filled = []
    for field in missing:
        value = found.get(field)
        if value is None:
            continue
        try:
            value = parse_month(str(value)) if field == "bill_month" else \
                    parse_date(str(value)) if field == "due_date" else float(value)
        except (TypeError, ValueError):
            continue
        if value is not None:
            bill[field] = value
            filled.append(field)
    return bill, filled


# =============================================================================
# 5. CHECKS - each one adds a flag: (severity, issue, Rs impact)
# =============================================================================
def rs(x):
    return f"Rs {x:,.2f}"


def months_between(a: date, b: date) -> int:
    return (b.year - a.year) * 12 + (b.month - a.month)


def check_bill(bill: dict, prev: dict | None, today: date) -> list[dict]:
    flags = []

    def flag(severity, issue, impact=None, extra_cost=True):
        # extra_cost=False means the Rs figure is just a change, not money lost (e.g. a jump in usage)
        flags.append({"Severity": severity, "Issue": issue, "Impact (Rs)": impact, "extra_cost": extra_cost})

    du = bill["demand_unit"]
    rate = bill["rate_lines"][0]["rate"] if bill["rate_lines"] and bill["rate_lines"][0]["unit"].lower() in ("kwh", "kvah") else None

    # --- a) Max demand above contract demand -> excess demand penalty
    md, cd = bill["max_demand"], bill["contract_demand"]
    if md and cd and md > cd:
        excess = md - cd
        penalty = bill["excess_penalty"] or excess * (bill["demand_rate"] or 0)
        flag("High", f"Max demand {md:.0f} {du} crossed contract demand {cd:.0f} {du} by {excess:.0f} {du} "
                     f"-> excess demand penalty. Spread heavy loads (ACs, pumps) or raise contract demand.",
             penalty)

    # --- b) Power factor
    pf = bill["power_factor"]
    if pf and pf < PF_MIN:
        surcharge = bill["pf_surcharge"] or PF_SURCHARGE_RATE * (bill["energy_charge"] or 0)
        flag("High", f"Power factor {pf:.2f} is below {PF_MIN:.2f} -> low PF surcharge. "
                     f"Check capacitor bank / APFC panel.", surcharge)
    if bill["pf_leading"]:
        flag("Medium", "Power factor is LEADING: capacitors are over-compensating. Some DISCOMs penalise this too; "
                       "check the APFC panel settings.")
    if bill["energy_unit"].lower() == "kvah" and pf and pf < 1 and bill["energy_charge"]:
        flag("Info", f"Billed on kVAh, so a PF of {pf:.2f} raises the energy bill directly. Getting PF to 1.0 "
                     f"could save up to this much.", bill["energy_charge"] * (1 - pf), extra_cost=False)

    # --- c) Billed demand above recorded demand -> paying for unused capacity
    bd = bill["billed_demand"]
    if bd and md and bd > md:
        waste = (bd - md) * (bill["demand_rate"] or 0)
        note = ""
        if cd and abs(bd - MIN_BILLING_PCT * cd) < 1:
            note = f" ({MIN_BILLING_PCT:.0%} of contract demand = minimum billing)"
        flag("Medium", f"Billed for {bd:.0f} {du} but only used {md:.0f} {du}{note}. "
                       f"Contract demand may be oversized; review against peak months before reducing.",
             waste)

    # --- d) Meter readings vs units (handles meter rollover and multiplying factor)
    pr, cr, units, mf = bill["prev_reading"], bill["curr_reading"], bill["units"], bill["mf"]
    if pr is not None and cr is not None and units is not None:
        diff = cr - pr
        if diff < 0:   # meter went past 999999 and restarted from 0
            digits = len(str(int(pr)))
            diff = cr + 10 ** digits - pr
            flag("Info", f"Current reading {cr:,.0f} is lower than previous {pr:,.0f}: treated as a meter "
                         f"rollover at {10 ** digits:,}. Confirm the meter wasn't replaced.")
        expected_units = diff * mf
        if abs(expected_units - units) > 0.5:
            extra_units = units - expected_units
            mf_txt = f" x MF {mf:g}" if mf != 1 else ""
            flag("High", f"Units billed {units:,.0f} but meter readings give {expected_units:,.0f} "
                         f"({cr:,.0f} - {pr:,.0f}{mf_txt}). Difference: {extra_units:+,.0f} kWh.",
                 extra_units * rate if rate else None)

    # --- e) Math checks: every "(qty x rate) amount" line, energy quantities, duty, total
    for rl in bill["rate_lines"]:
        expected = rl["qty"] * rl["rate"]
        if abs(expected - rl["amount"]) > TOLERANCE_RS:
            flag("High", f"Line '{rl['line']}' should be {rl['qty']:,.0f} x {rl['rate']} = {rs(expected)}, "
                         f"but shows {rs(rl['amount'])}.", rl["amount"] - expected)
    if bill["energy_qty"] and units and abs(bill["energy_qty"] - units) > 0.5:
        flag("High", f"Energy lines charge for {bill['energy_qty']:,.0f} units but the bill says {units:,.0f}.",
             (bill["energy_qty"] - units) * (rate or 0))

    if bill["duty"] is not None and bill["energy_charge"] is not None and bill["demand_charge"] is not None:
        expected = DUTY_RATE * (bill["energy_charge"] + bill["demand_charge"])
        if abs(expected - bill["duty"]) > TOLERANCE_RS:
            flag("High", f"Electricity duty {rs(bill['duty'])} != {DUTY_RATE:.0%} of (energy + demand) = {rs(expected)}. "
                         f"(Duty rules differ by state; confirm the rate.)", bill["duty"] - expected)

    adds = ["energy_charge", "demand_charge", "excess_penalty", "pf_surcharge", "duty",
            "fuel_charge", "dg_charge", "wheeling_charge", "arrears", "late_fee"]
    if bill["total"] is not None and all(bill[k] is not None for k in adds):
        line_sum = sum(bill[k] for k in adds) - bill["rebate"]
        if abs(line_sum - bill["total"]) > TOLERANCE_RS:
            flag("High", f"Total {rs(bill['total'])} does not match the sum of charges {rs(line_sum)}. "
                         f"Either a maths error or a charge line the app doesn't recognise.",
                 bill["total"] - line_sum)

    # --- f) Money that is avoidable or needs follow-up
    if bill["late_fee"]:
        flag("High", "Late payment surcharge charged: an earlier bill was paid late.", bill["late_fee"])
    if bill["arrears"]:
        flag("Medium", "Arrears / previous balance added to this bill. Check whether the last payment was recorded.",
             bill["arrears"], extra_cost=False)
    if bill["dg_charge"]:
        flag("Info", "Bill includes DG (diesel generator) charges. Check DG hours against power cuts.",
             bill["dg_charge"], extra_cost=False)
    if bill["meter_count"] > 1:
        flag("Info", f"This bill lists {bill['meter_count']} meters. Totals are checked, but readings are taken "
                     "from the first meter only; review the others manually.")
    if bill["estimated"]:
        flag("Medium", "This looks like an ESTIMATED / average bill (no actual meter reading). It will be adjusted "
                       "later; ask the DISCOM for an actual reading.")
    if units == 0:
        flag("Medium", "Zero units billed: meter stuck, centre closed, or reading not taken?")
    if bill["total"] == 0:
        flag("Medium", "Total amount is zero. Check for a credit balance or a parsing problem.")

    # --- g) Big jump vs previous month (same centre)
    if prev and prev.get("bill_month") and bill.get("bill_month"):
        gap = months_between(prev["bill_month"], bill["bill_month"])
        gap_txt = f" (note: {gap - 1} month(s) missing in between)" if gap > 1 else ""
        if gap > 1:
            flag("Info", f"No bill uploaded for {gap - 1} month(s) before this one, so it is compared with "
                         f"{prev['bill_month']:%b %Y}. Upload the missing bill for a true month-on-month view.")
        for field, name in [("units", "Units"), ("current_charges", "This month's charges")]:
            old, new = prev.get(field), bill.get(field)
            if old and new and (new - old) / old > JUMP_LIMIT:
                impact = new - old if field == "current_charges" else (new - old) * (rate or 0)
                flag("Medium", f"{name} up {(new - old) / old:.0%} vs {prev['bill_month']:%b %Y} "
                               f"({old:,.0f} -> {new:,.0f}){gap_txt}. Rs shown is the increase, not a loss.",
                     impact, extra_cost=False)

    # --- h) Due date
    due = bill["due_date"]
    if due:
        days = (due - today).days
        if days < 0:
            flag("Medium", f"Due date {due:%d %b %Y} has passed ({-days} days ago). Confirm it was paid to avoid late fees.")
        elif days <= DUE_SOON_DAYS:
            flag("Medium", f"Due in {days} days ({due:%d %b %Y}). Pay soon to avoid late fees.")

    # --- i) Anything we couldn't read
    missing = [f for f in REQUIRED_FIELDS if bill.get(f) is None]
    if missing:
        flag("Info", "Could not read: " + ", ".join(missing) + ". Please check this bill manually"
                     + ("" if get_api_key() else " (or add an API key so AI can read it)") + ".")
    return flags


# =============================================================================
# 6. PROCESS ALL UPLOADS
# =============================================================================
def analyse(files, today=None):
    """files = list of (name, bytes). Returns (results, problems). Each result is one good bill."""
    today = today or date.today()
    results, problems, seen_hashes, seen_keys = [], [], set(), {}

    for name, data in files:
        # Same file twice?
        digest = hashlib.md5(data).hexdigest()
        if digest in seen_hashes:
            problems.append(f"**{name}**: exact duplicate of a file already uploaded. Skipped.")
            continue
        seen_hashes.add(digest)

        # Damaged or password-protected?
        try:
            text = pdf_to_text(data)
        except Exception:
            problems.append(f"**{name}**: couldn't open it. The PDF may be password-protected or damaged. "
                            "Remove the password (print to PDF) and upload again.")
            continue

        # Scanned image with no text?
        ai_notes = []
        if len(text.strip()) < MIN_TEXT_CHARS:
            ai_text = ai_read_scanned_pdf(data)
            if not ai_text:
                problems.append(f"**{name}**: this looks like a scanned image (no text inside). "
                                + ("AI couldn't read it either." if get_api_key()
                                   else "Add an API key so AI can read scanned bills, or upload the original PDF."))
                continue
            text = ai_text
            ai_notes.append("whole bill read by AI (scanned PDF)")

        text = normalise_text(text)
        bill = parse_bill(text)
        bill, ai_fields = ai_fill_missing(text, bill)
        if ai_fields:
            ai_notes.append("filled by AI: " + ", ".join(ai_fields))
        # This month's own charges (without old dues): used to compare months and centres fairly
        bill["current_charges"] = bill["total"] - bill["arrears"] - bill["late_fee"] if bill["total"] is not None else None

        # Same centre + same month uploaded twice (different files)?
        key = (bill["centre"], bill["bill_month"])
        if bill["bill_month"] and key in seen_keys:
            problems.append(f"**{name}**: same centre and month as **{seen_keys[key]}** "
                            f"({bill['centre']}, {bill['bill_month']:%b %Y}). Skipped the second one.")
            continue
        seen_keys[key] = name
        results.append({"name": name, "text": text, "bill": bill, "ai_notes": ai_notes,
                        "scripts": detect_scripts(text)})

    # Sort by centre, then month; compare each bill with the previous one FOR THE SAME CENTRE
    results.sort(key=lambda r: (r["bill"]["centre"], r["bill"]["bill_month"] or date.max))
    prev = None
    for r in results:
        same_centre = prev and prev["centre"] == r["bill"]["centre"]
        r["flags"] = check_bill(r["bill"], prev if same_centre else None, today)
        prev = r["bill"]
    return results, problems


def centre_benchmark(results) -> pd.DataFrame:
    """One row per centre: totals and Rs per kWh, compared with the median of all centres."""
    rows = []
    for centre in sorted({r["bill"]["centre"] for r in results}):
        bills = [r for r in results if r["bill"]["centre"] == centre]
        kwh = sum(r["bill"]["units"] or 0 for r in bills)
        amt = sum(r["bill"]["current_charges"] or 0 for r in bills)
        extra = sum(f["Impact (Rs)"] for r in bills for f in r["flags"]
                    if f["extra_cost"] and f["Impact (Rs)"] and f["Impact (Rs)"] > 0)
        rows.append({"Centre": centre, "Bills": len(bills), "Units (kWh)": kwh, "Charges excl. arrears (Rs)": amt,
                     "Rs per kWh": round(amt / kwh, 2) if kwh else None, "Possible extra cost (Rs)": extra})
    df = pd.DataFrame(rows)
    median = df["Rs per kWh"].median()
    df["vs median"] = ((df["Rs per kWh"] / median - 1) * 100).round(1).astype(str) + "%"
    df["Above benchmark?"] = df["Rs per kWh"].map(lambda x: "⚠️ yes" if x and x > median * (1 + BENCHMARK_PCT) else "")
    return df


# =============================================================================
# 7. THE SCREEN (Streamlit)
# =============================================================================
def main():
    st.set_page_config(page_title="Electricity Bill Analyzer", page_icon="⚡", layout="wide")
    st.title("⚡ Electricity Bill Analyzer")
    st.caption("Upload electricity bill PDFs for one centre or many. English, Hindi and Marathi labels are read "
               "directly; other languages and scanned bills use AI if a key is set.")

    uploads = st.file_uploader("Upload bill PDFs", type="pdf", accept_multiple_files=True)
    c1, c2, _ = st.columns([1, 1, 3])
    if c1.button("Try the sample bills"):
        st.session_state["demo"] = SAMPLE_DIR
    if c2.button("Try the edge-case bills"):
        st.session_state["demo"] = TEST_DIR

    if uploads:
        files = [(u.name, u.getvalue()) for u in uploads]
    elif st.session_state.get("demo"):
        files = [(p.name, p.read_bytes()) for p in sorted(Path(st.session_state["demo"]).glob("*.pdf"))]
    else:
        st.info("Waiting for a PDF.")
        return

    results, problems = analyse(files)
    for p in problems:
        st.error(p)
    if not results:
        return

    # ---- Overall summary
    all_flags = [f for r in results for f in r["flags"]]
    extra = sum(f["Impact (Rs)"] for f in all_flags
                if f["extra_cost"] and f["Impact (Rs)"] and f["Impact (Rs)"] > 0)
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Bills analysed", len(results))
    c2.metric("Centres", len({r["bill"]["centre"] for r in results}))
    c3.metric("Red flags", sum(1 for f in all_flags if f["Severity"] in ("High", "Medium")))
    c4.metric("Possible extra cost", rs(extra))

    # ---- One section per bill
    show = {"High": st.error, "Medium": st.warning, "Info": st.info}
    for r in results:
        b = r["bill"]
        month = f"{b['bill_month']:%B %Y}" if b["bill_month"] else "Unknown month"
        st.subheader(f"{b['centre']} · {month}")
        st.caption(r["name"] + (f" · Language detected: {', '.join(r['scripts'])} + English" if r["scripts"] else ""))
        c1, c2, c3, c4 = st.columns(4)
        c1.metric(f"Units ({b['energy_unit']})", f"{b['units']:,.0f}" if b["units"] is not None else "?")
        c2.metric(f"Max demand ({b['demand_unit']})", f"{b['max_demand']:,.0f}" if b["max_demand"] else "?",
                  help=f"Contract demand: {b['contract_demand']}")
        c3.metric("Amount", rs(b["total"]) if b["total"] is not None else "?")
        c4.metric("Due date", f"{b['due_date']:%d %b %Y}" if b["due_date"] else "?")
        for note in r["ai_notes"]:
            st.caption("🤖 " + note)

        if r["flags"]:
            for f in r["flags"]:
                impact = f"**{rs(f['Impact (Rs)'])}** · " if f["Impact (Rs)"] else ""
                show[f["Severity"]](f"**{f['Severity']}** · {impact}{f['Issue']}")
        else:
            st.success("No issues found ✅")

        with st.expander("All extracted fields / raw text"):
            st.json({k: str(v) for k, v in b.items() if k != "rate_lines"})
            st.text(r["text"])

    # ---- Month-on-month (per centre)
    st.header("📈 Month-on-month")
    rows = [{
        "Centre": r["bill"]["centre"],
        "Month": r["bill"]["bill_month"],
        "Units (kWh)": r["bill"]["units"],
        "Max demand": r["bill"]["max_demand"],
        "Power factor": r["bill"]["power_factor"],
        "Amount (Rs)": r["bill"]["total"],
        "Rs per kWh": round(r["bill"]["current_charges"] / r["bill"]["units"], 2)
                      if r["bill"]["current_charges"] and r["bill"]["units"] else None,
        "Flags": sum(1 for f in r["flags"] if f["Severity"] in ("High", "Medium")),
    } for r in results if r["bill"]["bill_month"]]
    if rows:
        mom = pd.DataFrame(rows)
        mom["Units change %"] = (mom.groupby("Centre")["Units (kWh)"].pct_change() * 100).round(1)
        mom["Amount change %"] = (mom.groupby("Centre")["Amount (Rs)"].pct_change() * 100).round(1)
        table = mom.copy()
        table["Month"] = table["Month"].map(lambda d: d.strftime("%b %Y"))
        st.dataframe(table, hide_index=True, width="stretch")

        # Charts: one coloured series per centre, months in calendar order
        for col in ["Units (kWh)", "Amount (Rs)"]:
            chart = mom.pivot_table(index="Month", columns="Centre", values=col).sort_index()
            chart.index = [d.strftime("%Y-%m") for d in chart.index]
            st.caption(col)
            st.bar_chart(chart, stack=False)   # bars side by side, one colour per centre

    # ---- Centre comparison
    if len({r["bill"]["centre"] for r in results}) > 1:
        st.header("🏢 Centre comparison")
        st.caption(f"Flags centres whose Rs per kWh is more than {BENCHMARK_PCT:.0%} above the median.")
        st.dataframe(centre_benchmark(results), hide_index=True, width="stretch")


if __name__ == "__main__":
    main()
