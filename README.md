# Electricity Bill Analyzer

## The problem

A business with many centres pays a lot of electricity bills every month, and each one is a dense page of numbers. Nobody has time to read every line, so money slips through without anyone noticing. A centre might go over its contract demand and pay a penalty. The power factor might drop and add a surcharge. You could be paying for capacity you never use, or the bill might have a plain arithmetic mistake. And with bills viewed one at a time, a sudden jump in usage is easy to miss.

It gets harder at scale. With 250+ centres across 18 cities, bills come from different state electricity boards. Each has its own layout and labels, and some are in Hindi or Marathi.

## The solution

A small web app. You upload bill PDFs for one centre or many, and it shows you right away:

- **The key numbers:** units used, maximum demand, amount and due date.
- **What's wrong or costing extra,** with the rupee impact of each issue. It checks for excess demand penalties, low power factor surcharges, paying for unused demand, maths errors in the bill itself, late payment charges, big jumps from last month, and due dates that are close or already gone.
- **A month-on-month view** for each centre, and a **centre comparison** that shows which centres pay more per unit than the rest.

On the two sample bills it finds ₹16,847 of avoidable cost. Two buttons load the sample bills and a set of tricky edge-case bills, so anyone can try it without uploading anything.

## Tech stack

I kept it as simple as I could:

- **Python** for everything
- **Streamlit** for the web page (no separate frontend needed)
- **pdfplumber** to read text out of the PDF
- **Regex** to find each field, with several label spellings per field in English, Hindi and Marathi
- **pandas** for the month-on-month and centre tables
- **Claude API (optional)** for the hard cases: scanned bills, other Indian languages, or a field regex can't find. The app works fully without it, and the checks themselves are always plain Python rules.
- **Streamlit Community Cloud** for hosting

The whole app is one file, `app.py`. To run it locally: `pip install -r requirements.txt`, then `streamlit run app.py`. Full setup and deploy steps are in `DEPLOY.md`.

## Key assumptions

1. Bills are PDFs with selectable text, one bill per file, covering one month for one connection.
2. Most bills follow the same layout as the samples. When a layout or its labels differ, regex tries other label spellings, and the optional AI fallback reads whatever is still missing (it also reads scanned bills and other languages).
3. Labels are in English, Hindi or Marathi. Amounts are in ₹, and dates are written day first.
4. Tariff rules: PF below 0.90 gets a surcharge, duty is 5% of (energy + demand), billing is at least 75% of contract demand, and a jump is a rise of more than 20%. These are all settings at the top of `app.py`.
5. A centre is identified by its consumer number. Nothing is stored between sessions, and the sample data is dummy.

The full list is in `NOTE.md`.

## How the app works

1. **Upload:** you drop in one or more bill PDFs.
2. **Open:** damaged or password-protected files and exact duplicates are reported and skipped.
3. **Read:** pdfplumber turns each PDF into text. If there's no text (a scanned image), Claude reads the page if a key is set.
4. **Clean up:** Hindi/Marathi digits (१२३) become 123, and ₹, Rs and INR all mean the same thing. The app also notes which language the bill is in.
5. **Extract:** regex picks out the centre (consumer number), month, units, demand, power factor, meter readings, every charge line, arrears and due date. If a must-have field is still missing, Claude fills the gap.
6. **Group and sort:** bills are grouped by centre and sorted by month. A second bill for the same centre and month is skipped.
7. **Check:** each bill goes through simple rules. The thresholds are at the top of `app.py`:
   - max demand above contract demand → excess penalty
   - power factor below 0.90 → surcharge (leading PF and kVAh billing are flagged too)
   - billed demand above recorded demand → paying for unused capacity
   - meter readings vs units (meter rollover and multiplying factor handled), every "quantity × rate" line, duty at 5%, and the line items add up to the total
   - late payment surcharge, arrears, DG charges, estimated readings, several meters on one bill, zero units
   - units or this month's charges up more than 20% on the previous month for the same centre (missing months noted)
   - due date within 7 days or already passed
8. **Show:** key numbers and red flags (with ₹ impact) for each bill, then the month-on-month table and charts, then the centre comparison.

## Built for scale

| Real-world situation | What the app does |
|---|---|
| Bills in Hindi / Marathi | Reads Hindi and Marathi labels, month names and digits directly |
| Tamil, Kannada, Telugu, Bengali, Gujarati… | Detects the script and shows it; Claude extracts the fields |
| Scanned bills | Detects "no text"; Claude reads them if a key is set, otherwise shows a clear message |
| Indian formats | 3,00,720 / ₹ / Rs / INR, and dates like 18/11/2026, 18-11-2026, 18-Nov-26, 11/2026 |
| Different DISCOM layouts | Several label spellings per field; adding one is a one-line change |
| TOD and slab billing | Adds up all energy lines and checks each "quantity × rate" line |
| kVAh / kW billing | Detects the unit; flags what PF costs under kVAh billing |
| Meter rollover, multiplying factor | Rollover past 999999 is handled and noted; units = reading difference × MF |
| Arrears, late fee, rebates, fuel charge, DG | Counted in the total check; arrears are left out of month-to-month and centre comparisons so they don't skew them |
| Estimated bills, several meters | Flagged for manual follow-up |
| Many centres in one upload | Grouped by consumer number; separate trends; Rs/kWh benchmark against the median |
| Duplicates, missing months, broken files | Skipped or noted, never crash the app |

Synthetic test bills for all of these are in `test_bills/` (generated by `tools/make_edge_case_bills.py`).
