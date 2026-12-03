# Makes the synthetic edge-case bills in test_bills/. All data is made up.
# Run from the project folder:  pip install reportlab pillow && python tools/make_edge_case_bills.py
import shutil
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont
from reportlab.lib.pagesizes import A4
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas

OUT = Path("test_bills")
OUT.mkdir(exist_ok=True)
FONT = "/usr/share/fonts/truetype/freefont/FreeSans.ttf"   # has Devanagari glyphs; any Unicode TTF works
pdfmetrics.registerFont(TTFont("Uni", FONT))


def make_pdf(filename, rows):
    """rows = list of (left text, right text). Writes a simple one-page bill."""
    c = canvas.Canvas(str(OUT / filename), pagesize=A4)
    y = 800
    for left, right in rows:
        c.setFont("Uni", 10)
        c.drawString(60, y, left)
        c.drawRightString(530, y, right)
        y -= 18
    c.save()


# 1) Hindi bill, Indian number format, ₹ symbol, Devanagari digits in the due date, PF as a percentage
make_pdf("1_Hindi_Centre_B_Oct.pdf", [
    ("डेमो विद्युत वितरण निगम (काल्पनिक)", ""),
    ("परीक्षण बिल - नकली डेटा", ""),
    ("उपभोक्ता संख्या: 170042981234", ""),
    ("बिल माह: अक्टूबर 2026", ""),
    ("देय तिथि: १८/११/२०२६", ""),
    ("अनुबंध मांग: 200 kVA", ""),
    ("अधिकतम मांग: 160 kVA", ""),
    ("पावर फैक्टर: 95%", ""),
    ("पिछली रीडिंग: 5,40,000", ""),
    ("वर्तमान रीडिंग: 5,64,000", ""),
    ("कुल खपत: 24,000 kWh", ""),
    ("विवरण", "राशि (₹)"),
    ("ऊर्जा शुल्क (24,000 kWh x 8.50)", "2,04,000.00"),
    ("मांग शुल्क (160 kVA x 300)", "48,000.00"),
    ("विद्युत शुल्क (5%)", "12,600.00"),
    ("कुल देय राशि", "₹ 2,64,600.00"),
])

# 2) Same centre, next month: meter rollover + multiplying factor, TOD slabs, fuel charge,
#    arrears (October unpaid), late payment surcharge, 2-digit-year date, conditional "after due date" line
make_pdf("2_Centre_B_Nov_rollover_TOD_arrears.pdf", [
    ("Demo Distribution Co. (fictional)", ""),
    ("TEST BILL - SYNTHETIC DATA", ""),
    ("Consumer No: 170042981234", ""),
    ("Bill Month: 11/2026", ""),
    ("Due Date: 28-Dec-26", ""),
    ("Contract Demand: 200 kVA", ""),
    ("Recorded Max Demand: 170 kVA", ""),
    ("Power Factor: 0.93 (Lag)", ""),
    ("Previous Reading: 998,200", ""),
    ("Current Reading: 011,800", ""),
    ("Multiplying Factor: 2", ""),
    ("Units Consumed: 27,200 kWh", ""),
    ("Charge", "Amount (INR)"),
    ("Energy - Normal (15,000 kWh x 8.50)", "1,27,500.00"),
    ("Energy - Peak (8,000 kWh x 10.00)", "80,000.00"),
    ("Energy - Off-peak (4,200 kWh x 7.00)", "29,400.00"),
    ("Demand Charges (170 kVA x 300)", "51,000.00"),
    ("Fuel Adjustment Charge", "2,720.00"),
    ("Electricity Duty (5%)", "14,395.00"),
    ("Arrears", "2,64,600.00"),
    ("Late Payment Surcharge", "3,969.00"),
    ("Total Amount Due", "5,73,584.00"),
    ("Amount payable after due date (incl. LPS)", "5,82,188.00"),
])

# 3) Another centre: ESTIMATED bill, kVAh billing, LEADING power factor, two meters incl. DG
make_pdf("3_Centre_C_Nov_estimated_kVAh_DG.pdf", [
    ("Demo Power Utility (fictional)", ""),
    ("TEST BILL - SYNTHETIC DATA", ""),
    ("Consumer No: MH-PUN-000777", ""),
    ("Billing Month: November 2026", ""),
    ("Due Date: 20/12/2026", ""),
    ("Reading status: ESTIMATED (meter faulty)", ""),
    ("Meter No: 11111 (Grid)", ""),
    ("Meter No: 22222 (DG)", ""),
    ("Contract Demand: 200 kVA", ""),
    ("Recorded Max Demand: 175 kVA", ""),
    ("Power Factor: 0.99 Lead", ""),
    ("Units Consumed: 30,000 kVAh", ""),
    ("Charge", "Amount (Rs)"),
    ("Energy Charges (30,000 kVAh x 9.00)", "2,70,000.00"),
    ("Demand Charges (175 kVA x 300)", "52,500.00"),
    ("Electricity Duty (5%)", "16,125.00"),
    ("DG Charges (800 kWh x 22.00)", "17,600.00"),
    ("Total Payable", "3,56,225.00"),
])

# 4) Scanned bill: the page is a picture, so there is no text inside the PDF
img = Image.new("RGB", (1240, 900), "white")
d = ImageDraw.Draw(img)
f = ImageFont.truetype(FONT, 28)
for i, t in enumerate(["Demo Power Utility (fictional) - SCANNED TEST", "Bill month  October 2026",
                       "Units consumed  20,000 kWh", "Total payable  2,10,000.00"]):
    d.text((60, 60 + i * 60), t, fill="black", font=f)
c = canvas.Canvas(str(OUT / "4_Scanned_image_only.pdf"), pagesize=A4)
c.drawImage(ImageReader(img), 30, 400, width=535, height=388)
c.save()

# 5) Damaged file (not a real PDF inside)
(OUT / "5_Corrupt.pdf").write_bytes(b"%PDF-1.4\nthis file is damaged \x00\x01\x02")

# 6) Exact duplicate upload of bill 1
shutil.copy(OUT / "1_Hindi_Centre_B_Oct.pdf", OUT / "6_Duplicate_of_1.pdf")
print("Made", len(list(OUT.glob("*.pdf"))), "bills in", OUT)
