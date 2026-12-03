# Electricity Bill Analyzer: Note

**Live link:** _<paste Streamlit link>_ · **Code:** _<paste GitHub link>_

**What it does.** You upload bill PDFs for one centre or many. The app reads the text with pdfplumber, finds the fields with regex (labels in English, Hindi and Marathi), runs plain rule-based checks, and shows the key numbers, red flags with their ₹ impact, month-on-month trends for each centre and a centre-vs-centre ₹/kWh benchmark. On the two sample bills it finds **₹16,847** of avoidable cost: November's excess demand penalty (₹7,800) and low PF surcharge (₹6,647), and October's unused billed demand (₹2,400). It also catches the deliberate errors in my synthetic test bills.

## Assumptions
**Input**
1. Each bill is a **PDF with selectable text** (a digital bill downloaded from the DISCOM), not a photo or scan. Scanned PDFs are detected, and they're read only if the AI key is set.
2. **One bill per PDF**, covering **one month** for **one connection**.
3. Most bills follow the **same layout as the two samples**: labelled fields at the top and charge lines with an amount at the end of each line. If the layout or labels are different, regex tries several label spellings first. If a must-have field (month, units, max demand, total, due date) is still missing, the **AI fallback** reads it.
4. Labels are in **English, Hindi or Marathi**. Bills in any other language need the AI fallback.
5. All amounts are in **Indian Rupees**. Dates are written **day first** (18/11/2026), as on Indian bills.
6. A centre is identified by its **consumer number**, or by the consumer name if there's no number.

**Tariff rules (all are settings at the top of app.py)**
7. **Excess demand penalty** when max demand is above contract demand. **PF surcharge** below **0.90** (estimated at 2% of energy if the bill doesn't print it).
8. **Electricity duty is 5% of (energy + demand)**, not charged on penalties. This matches both samples, but the rate differs by state.
9. Billed demand is at least **75% of contract demand** (October billed 150 kVA while 142 kVA was used).
10. Billed units = (current − previous reading) × multiplying factor. If the reading goes down, the meter **rolled over** at the next power of ten for its digits (for example, a 6-digit meter rolls over after 999,999).
11. A charge line that isn't printed is **₹0**. "Payable after due date" and "rebate if paid by" lines are conditional, so they aren't counted. Differences under **₹1** are treated as rounding.
12. A jump means a rise of more than **20%** compared with the previous uploaded month for the same centre. Arrears are left out so they don't skew the comparison.

**Data and setup**
13. The sample bills are **dummy data**, and every test bill is synthetic. No company or client data was used.
14. **Nothing is stored**: results last only for that session's uploads. There's no login.
15. AI is **optional** and needs an API key. Without one, everything except scanned bills and other languages works the same.

## Built for scale (250+ centres, 18 cities, many DISCOMs)
- **Language:** Hindi and Marathi are read with regex. Other scripts are detected and read by the LLM, which is more practical than training classic NLP models for every language and layout.
- **Messy inputs:** scanned, damaged or locked files, duplicates and missing months are detected and explained. None of them crash the app.
- **Billing variety:** TOD and slab rates, kVAh and kW billing, multiplying factor, meter rollover, arrears, late fees, rebates, fuel and DG charges, estimated bills, and several meters on one bill.

## What doesn't work yet
- Without a key, scanned bills and bills in other languages can't be read. Old Hindi PDFs that use legacy fonts (such as Kruti Dev) need the AI path too.
- State tariff rules aren't modelled. The app checks each bill's own arithmetic, not whether the right tariff was applied.
- On a bill with several meters, only the first meter's readings are checked. The app also can't tell whether a past-due bill was already paid.

## What I'd ask you
1. Which DISCOMs and states matter most? That decides which label sets and tariff rules to add first.
2. November charges demand on the full 226 kVA **and** a separate ₹7,800 penalty on the excess. Is that double charge expected?
3. Is the 75% minimum billing correct? Should contract demand be cut (October), given November peaked at 226 kVA?
4. Who uses this: finance checking bills before payment, or facility managers? That changes what goes on top.
5. Should bills be stored over time, with alerts and a monthly report across all centres?
6. How are bills received today: PDF downloads, email, or paper scans? (This tests assumption 1.)

## Where I used AI
I built this with help from **Claude (Anthropic's AI assistant)**. It helped write the code, the regex patterns, the synthetic test bills, the README and the first draft of this note. I reviewed and tested everything: I checked every sample-bill calculation by hand and ran the app on all the test bills. Inside the app, AI is optional and only reads what regex can't. Every check is a plain, readable rule.
