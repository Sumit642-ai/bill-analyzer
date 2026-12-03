# Run from the project folder:  pip install reportlab && python tools/make_test_bill.py
# Synthetic test bill: different labels, different layout, two deliberate errors.
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas
c = canvas.Canvas("sample_bills/Test_Bill_3_Sep_with_errors.pdf", pagesize=A4)
y = 800
def line(left, right="", size=10, bold=False):
    global y
    c.setFont("Helvetica-Bold" if bold else "Helvetica", size)
    c.drawString(60, y, left); c.drawRightString(530, y, right); y -= 18
line("Imaginary Grid Co. (fictional)", size=14, bold=True)
line("TEST BILL - SYNTHETIC DATA - CONTAINS DELIBERATE ERRORS"); y -= 10
line("Consumer Name: Sample Centre (fictional)")
line("Billing Month: Sep-2026")
line("Pay By: 18/10/2026")
line("Sanctioned Load: 200 kVA")
line("Maximum Demand (MD): 138 kVA")
line("Avg. PF: 0.92")
line("Opening Reading: 78,100")
line("Closing Reading: 104,500")
line("Net Units Billed: 26,500 kWh"); y -= 10
line("Particulars", "Rs", bold=True)
line("Energy Charge (26,500 kWh @ Rs 8.50)", "225,250.00")
line("Fixed / Demand Charge (150 kVA @ Rs 300)", "45,000.00")
line("Electricity Duty @5%", "13,512.50")
line("Total Amount Due", "284,762.50", bold=True)
c.save()
