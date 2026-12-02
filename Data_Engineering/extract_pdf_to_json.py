
from pathlib import Path
import json
import re
import pymupdf

BASE_DIR = Path(__file__).resolve().parent
REF = "20260923112069"

FOLDER = BASE_DIR / "data" / "contracts" / REF
PDF_PATH = FOLDER / f"{REF}.pdf"
OUTPUT_PATH = FOLDER / f"{REF}_pdf_data.json"


def clean(text):
    return re.sub(r"\s+", " ", str(text or "")).strip()


def extract_between(text, start, end_labels):
    """Read a field until the next known label."""
    lines = [line.strip() for line in text.splitlines()]
    lines = [line for line in lines if line]

    start_index = None

    for i, line in enumerate(lines):
        if line.casefold() == start.casefold():
            start_index = i + 1
            break

    if start_index is None:
        return None

    end_set = {label.casefold() for label in end_labels}
    values = []

    for line in lines[start_index:]:
        if line.casefold() in end_set:
            break
        values.append(line)

    return clean(" ".join(values)) or None


def extract_fields(text, labels):
    return {
        key: extract_between(
            text,
            label,
            list(labels.values())
        )
        for key, label in labels.items()
    }


def number(value):
    if value and re.fullmatch(r"\d+(?:\.\d+)?", value):
        return float(value)
    return None


if not PDF_PATH.exists():
    raise SystemExit(f"PDF not found: {PDF_PATH}")

with pymupdf.open(PDF_PATH) as pdf:
    pages = [page.get_text("text") for page in pdf]

if len(pages) < 2:
    raise SystemExit("PDF has fewer than two pages.")

page1 = pages[0]
page2 = pages[1]
full_text = "\n".join(pages)

# PRIMARY DETAILS
primary_labels = {
    "ref_no": "Procurement Ref No.",
    "procurement_method": "Procurement Method",
    "procurement_type": "Procurement Type",
    "project": "Project",
    "buyer": "Procurement Entity",
    "title": "Procurement Title",
    "quotation_no": "e-Quotation No",
    "funding": "Funding",
    "description": "Description",
    "submission_start": "e-Quotation Start",
    "opening_date": "e-Quotation Opening",
    "closing_date": "e-Quotation Closing",
    "invitation_time": "Invitation Time"
}

# Include footer boundary to prevent extra text
primary_labels["footer"] = "eGP"

primary = extract_fields(page1, primary_labels)
primary.pop("footer", None)

pdf_ref = primary.get("ref_no")

if pdf_ref != REF:
    raise SystemExit(
        f"Reference mismatch: expected {REF}, found {pdf_ref}"
    )

# SCHEDULE OF REQUIREMENTS
if "Schedule Of Requirements" in page2:
    schedule_text = page2.split(
        "Schedule Of Requirements", 1
    )[1].split("Specifications", 1)[0]
else:
    schedule_text = ""

schedule_labels = {
    "item_no": "Item No",
    "item_name": "Item Name",
    "cpv_code": "CPV Code",
    "manufacturer_authorization": (
        "Manufacturer's Authorization Letter"
    ),
    "unit": "Unit",
    "quantity": "Quantity",
    "allow_partial_quantities": "Allow Partial Quantities",
    "final_destination": "Final Destination",
    "delivery_days": (
        "Latest Delivery Date from the date of Letter of acceptance"
    ),
    "transportation_services": (
        "Transportation and any other services"
    )
}

# PDF extraction sometimes splits long labels across lines.
schedule_text = schedule_text.replace(
    "Manufacturer's Authorization\nLetter",
    "Manufacturer's Authorization Letter"
).replace(
    "Latest Delivery Date from the\ndate of Letter of acceptance",
    "Latest Delivery Date from the date of Letter of acceptance"
).replace(
    "Transportation and any other\nservices",
    "Transportation and any other services"
)

schedule = extract_fields(schedule_text, schedule_labels)

# Validate values that have strict formats
cpv = schedule.get("cpv_code")

if cpv and not re.fullmatch(r"\d{8}-\d", cpv):
    cpv = None

quantity = number(schedule.get("quantity"))
delivery_days = number(schedule.get("delivery_days"))

# Quotation validity
validity_match = re.search(
    r"Validity Period is\s+(\d+)\s+days",
    page2,
    re.IGNORECASE
)

validity_days = (
    int(validity_match.group(1))
    if validity_match else None
)

# Technical specifications: preserve raw text for review
technical_raw = pages[2].strip() if len(pages) > 2 else None

item = {
    "item_no": schedule.get("item_no"),
    "item_name": schedule.get("item_name"),
    "cpv_code": cpv,
    "quantity": quantity,
    "unit": schedule.get("unit"),
    "allow_partial_quantities": schedule.get(
        "allow_partial_quantities"
    ),
    "final_destination": schedule.get("final_destination"),
    "manufacturer_authorization": schedule.get(
        "manufacturer_authorization"
    )
}

# Collect warnings instead of silently accepting bad data
warnings = []

critical_fields = {
    "procurement_method": primary.get("procurement_method"),
    "procurement_type": primary.get("procurement_type"),
    "buyer": primary.get("buyer"),
    "title": primary.get("title"),
    "cpv_code": cpv,
    "quantity": quantity,
    "unit": schedule.get("unit"),
    "final_destination": schedule.get("final_destination")
}

for field, value in critical_fields.items():
    if value is None:
        warnings.append(f"Missing or invalid: {field}")

data = {
    "ref_no": pdf_ref,
    "source_pdf": PDF_PATH.name,
    "procurement_method": primary.get("procurement_method"),
    "procurement_type": primary.get("procurement_type"),
    "buyer": primary.get("buyer"),
    "title": primary.get("title"),
    "quotation_no": primary.get("quotation_no"),
    "funding": primary.get("funding"),
    "submission_start": primary.get("submission_start"),
    "opening_date": primary.get("opening_date"),
    "closing_date": primary.get("closing_date"),
    "invitation_time": primary.get("invitation_time"),
    "items": [item],
    "quotation_validity_days": validity_days,
    "delivery_requirements": {
        "delivery_days_from_acceptance": delivery_days,
        "transportation_services": schedule.get(
            "transportation_services"
        )
    },
    "technical_specifications_raw": technical_raw,
    "extraction_method": "text_label_boundaries",
    "needs_review": True,
    "warnings": warnings
}

# This pilot assumes one item.
# Do not use it for batch extraction yet.
with open(OUTPUT_PATH, "w", encoding="utf-8") as file:
    json.dump(data, file, indent=4, ensure_ascii=False)

print("\nPDF to JSON extraction completed!")
print(f"Saved to: {OUTPUT_PATH}")
print(f"Warnings: {len(warnings)}")

for warning in warnings:
    print(" -", warning)

print("Manual review required before batch processing.")
