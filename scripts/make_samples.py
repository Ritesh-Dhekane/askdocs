"""Write three made-up sample documents as PDFs. Every name in them is fictional.

Usage: python scripts/make_samples.py [output-folder]   (default: eval/samples)
"""

import io
import sys
import textwrap
from pathlib import Path


def make_pdf(pages: list[list[str]]) -> bytes:
    """A minimal text PDF. Each page is a list of paragraphs; an empty list gives a blank page."""
    count = len(pages)
    objects = [
        "<< /Type /Catalog /Pages 2 0 R >>",
        f"<< /Type /Pages /Count {count} /Kids [{' '.join(f'{4 + 2 * i} 0 R' for i in range(count))}] >>",
        "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>",
    ]
    for i, paragraphs in enumerate(pages):
        lines: list[str] = []
        for paragraph in paragraphs:
            lines += [*textwrap.wrap(paragraph, 85), ""]
        ops = "".join(
            f"1 0 0 1 56 {780 - 16 * n} Tm ({line.translate({40: r'\(', 41: r'\)', 92: chr(92) * 2})}) Tj "
            for n, line in enumerate(lines)
            if line
        )
        stream = f"BT /F1 11 Tf {ops}ET"
        objects.append(
            "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] "
            f"/Resources << /Font << /F1 3 0 R >> >> /Contents {5 + 2 * i} 0 R >>"
        )
        objects.append(f"<< /Length {len(stream)} >>\nstream\n{stream}\nendstream")
    out = io.BytesIO()
    out.write(b"%PDF-1.4\n")
    offsets = []
    for number, body in enumerate(objects, 1):
        offsets.append(out.tell())
        out.write(f"{number} 0 obj\n{body}\nendobj\n".encode("cp1252"))
    start = out.tell()
    out.write(f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode())
    out.write("".join(f"{o:010d} 00000 n \n" for o in offsets).encode())
    out.write(f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{start}\n%%EOF\n".encode())
    return out.getvalue()


HANDBOOK = [
    [
        "Quillfeather Analytics: Employee Handbook",
        "Welcome to Quillfeather Analytics. This handbook describes how we work. It applies to every permanent employee and intern.",
        "Core hours are 10:30 to 16:00, Monday to Friday. Outside core hours you may arrange your day as you like, provided you work 40 hours a week.",
        "New employees serve a probation period of three months. During probation either side may end employment with two weeks of notice.",
    ],
    [
        "Leave",
        "Permanent employees receive 24 days of paid annual leave in each calendar year. Leave accrues at two days per month.",
        "Up to eight unused days carry over into the next year. Carried days lapse if not taken by 31 March.",
        "Sick leave is separate from annual leave and is limited to 12 days a year. A medical certificate is required for an absence longer than three consecutive days.",
        "Parental leave of 26 weeks is available to the birthing parent and 6 weeks to the other parent, both fully paid.",
    ],
    [
        "Remote work and equipment",
        "You may work from home up to three days a week after probation. Tuesday is the shared office day and everyone is expected to attend.",
        "The company provides a laptop and one external monitor. A one-time allowance of 15,000 rupees is available for a chair or desk at home.",
        "Report a lost or stolen laptop to the IT desk within four hours. The device will be wiped remotely.",
    ],
    [
        "Expenses and travel",
        "Submit expense claims within 30 days of spending the money. Claims are paid with the next monthly salary.",
        "Meals during business travel are reimbursed up to 1,200 rupees per day. Alcohol is never reimbursed.",
        "Train travel is booked in second class AC. Flights need written approval from your manager before booking.",
    ],
    [
        "Conduct and leaving",
        "Harassment of any kind leads to disciplinary action. Raise complaints with the People team or through the anonymous ethics form.",
        "After probation the notice period for resignation is 60 days. Unused annual leave is paid out with the final salary.",
        "Return all company equipment on or before your last working day.",
    ],
]

MANUAL = [
    [
        "Brambleton BT-40 Spiral Dough Mixer: Operating Manual",
        "The BT-40 is a floor-standing spiral mixer for commercial bakeries. Read this manual fully before first use.",
        "Specifications. Bowl capacity is 40 litres. The maximum dough weight is 25 kilograms. The motor is rated at 1.5 kilowatts and needs a 230 volt single phase supply.",
    ],
    [
        "Safety",
        "Never put your hands or tools into the bowl while the spiral is turning. The safety guard must be closed before the motor will start.",
        "Disconnect the plug before cleaning or servicing. Do not remove the guard interlock under any circumstances.",
        "Children and untrained staff must not operate the machine.",
    ],
    [
        "Operation",
        "Add water and yeast first, then flour, and add salt last. Mix on low speed for four minutes, then on high speed for six minutes.",
        "Do not run the mixer for more than 20 minutes without a rest. Allow the motor to cool for 15 minutes between heavy batches.",
    ],
    [
        "Cleaning and maintenance",
        "Wipe the bowl and spiral with warm soapy water after each day of use. Never spray the machine with a hose.",
        "Check drive belt tension every three months. The belt should deflect about 10 millimetres when pressed.",
        "Lubricate the bowl drive gear with food-grade grease every 500 operating hours.",
    ],
    [
        "Troubleshooting and warranty",
        "If the motor does not start, check that the guard is closed and the emergency stop is released. If it still does not start, check the fuse.",
        "Error code E3 means the motor has overheated. Switch off and wait 30 minutes before restarting.",
        "The warranty lasts 24 months from the date of purchase and covers the motor and gearbox. Belts and seals are wear parts and are not covered.",
    ],
]

LEASE = [
    [
        "Residential Lease Agreement",
        "This agreement is made between Ottoline Vesper (the Landlord) and Fenwick Halloway (the Tenant) for Flat 4, Marrowgate Court.",
        "The term is eleven months, beginning on 1 April 2027 and ending on 28 February 2028.",
    ],
    [
        "Rent and deposit",
        "The monthly rent is 18,500 rupees, payable in advance on or before the fifth day of each month.",
        "Rent paid after the tenth day attracts a late fee of 500 rupees. The rent may be increased by no more than five percent on renewal.",
        "The Tenant pays a refundable security deposit of 55,000 rupees. The Landlord returns it within 21 days of the keys being handed back, less the cost of any damage beyond normal wear.",
    ],
    [
        "Use of the premises",
        "The premises are for residential use only. Subletting is not permitted without the written consent of the Landlord.",
        "One cat or one small dog may be kept. Smoking is prohibited inside the flat and on the balcony.",
        "The Tenant pays for electricity, water and internet. The Landlord pays property tax and the society maintenance charge.",
    ],
    [
        "Repairs and termination",
        "The Tenant is responsible for minor repairs costing up to 1,000 rupees. The Landlord is responsible for structural repairs and plumbing inside walls.",
        "The Landlord may inspect the premises after giving 24 hours of notice.",
        "Either party may terminate this lease by giving two months of written notice. There is a lock-in period of six months during which neither party may terminate.",
    ],
]

SAMPLES = {
    "quillfeather-handbook.pdf": HANDBOOK,
    "bt40-mixer-manual.pdf": MANUAL,
    "marrowgate-lease.pdf": LEASE,
}


def write_samples(folder: Path) -> list[Path]:
    folder.mkdir(parents=True, exist_ok=True)
    paths = []
    for name, pages in SAMPLES.items():
        (folder / name).write_bytes(make_pdf(pages))
        paths.append(folder / name)
    return paths


if __name__ == "__main__":
    default = Path(__file__).resolve().parent.parent / "eval" / "samples"
    for path in write_samples(Path(sys.argv[1]) if len(sys.argv) > 1 else default):
        print(path)
