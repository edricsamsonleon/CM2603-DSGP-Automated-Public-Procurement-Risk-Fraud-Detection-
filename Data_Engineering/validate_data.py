
from pathlib import Path
import json
import csv
import random
import re

try:
    import fitz  # PyMuPDF
except ImportError:
    print("PyMuPDF is missing.")
    print("Install it using: python -m pip install pymupdf")
    raise SystemExit(1)


BASE_DIR = Path(__file__).resolve().parent
CONTRACTS_DIR = BASE_DIR / "data" / "contracts"
REPORT_FILE = BASE_DIR / "validation_report.csv"

results = []



def clean_text(value):
    """Normalize PDF formatting differences."""
    import re

    text = str(value or "").casefold()

    # Remove spaces and punctuation for comparison
    text = re.sub(r"[^a-z0-9]", "", text)

    return text



def find_pdf_reference(text):
    """Extract the procurement reference from PDF text."""
    match = re.search(
        r"Procurement\s+Ref\s+No\.?\s*:?\s*([^\s|]+)",
        text,
        re.IGNORECASE
    )
    return match.group(1).strip(" :;") if match else None


def get_json_fields(data):
    """Support both notice-style and award-style JSON."""
    notice = data.get("notice_fields")

    if isinstance(notice, dict):
        return {
            "format": "NOTICE",
            "ref": notice.get("Procurement Ref No.") or data.get("ref_no"),
            "buyer": notice.get("Procurement Entity"),
            "title": notice.get("Procurement Title"),
            "closing": notice.get("e-Quotation Closing"),
        }

    if "buyer" in data or "title" in data:
        return {
            "format": "AWARD_STYLE",
            "ref": data.get("ref_no"),
            "buyer": data.get("buyer"),
            "title": data.get("title"),
            "closing": data.get("closing_date"),
        }

    return {
        "format": "UNKNOWN",
        "ref": data.get("ref_no"),
        "buyer": None,
        "title": None,
        "closing": None,
    }


if not CONTRACTS_DIR.exists():
    print("ERROR: data/contracts folder not found.")
    raise SystemExit(1)


folders = sorted(
    folder for folder in CONTRACTS_DIR.iterdir()
    if folder.is_dir()
)

print(f"Found {len(folders)} procurement folders.\n")


for folder in folders:
    ref = folder.name
    pdf_path = folder / f"{ref}.pdf"
    json_path = folder / f"{ref}_data.json"

    issues = []
    warnings = []
    pdf_text = ""
    pdf_ref = None
    page_count = 0
    json_format = "UNKNOWN"

    # 1. Validate PDF
    if not pdf_path.exists():
        issues.append("PDF missing")
    else:
        try:
            with fitz.open(pdf_path) as doc:
                page_count = len(doc)

                if page_count == 0:
                    issues.append("PDF has no pages")
                else:
                    # Read all pages to check readability
                    texts = [page.get_text() for page in doc]
                    pdf_text = "\n".join(texts)

                    if not pdf_text.strip():
                        warnings.append(
                            "No extractable text; OCR may be required"
                        )

                    pdf_ref = find_pdf_reference(pdf_text)

                    if pdf_ref is None:
                        warnings.append(
                            "PDF reference could not be extracted"
                        )
                    elif pdf_ref != ref:
                        issues.append("PDF reference mismatch")

        except Exception as error:
            issues.append(f"PDF read error: {error}")

    # 2. Validate JSON
    if not json_path.exists():
        issues.append("JSON missing")
    else:
        try:
            with json_path.open("r", encoding="utf-8") as file:
                data = json.load(file)

            if not isinstance(data, dict):
                issues.append("JSON is not an object")
            else:
                fields = get_json_fields(data)
                json_format = fields["format"]

                if json_format == "UNKNOWN":
                    warnings.append("Unknown JSON structure")

                if str(fields["ref"] or "").strip() != ref:
                    issues.append("JSON reference mismatch")

                for key in ("buyer", "title"):
                    value = fields[key]

                    if not clean_text(value):
                        warnings.append(f"Missing {key} in JSON")
                    elif pdf_text and clean_text(value) not in clean_text(pdf_text):
                        warnings.append(
                            f"{key.capitalize()} not matched in PDF text"
                        )

                closing = fields["closing"]
                if closing and pdf_text:
                    if str(closing).strip() not in pdf_text:
                        warnings.append(
                            "Closing date not matched in PDF text"
                        )

                if json_format == "NOTICE":
                    recorded_pdf = data.get("pdf_file")

                    if recorded_pdf and recorded_pdf != pdf_path.name:
                        issues.append("PDF filename mismatch")

                    if data.get("pdf_reference_verified") is not True:
                        warnings.append(
                            "PDF reference not marked verified"
                        )

        except (OSError, UnicodeError, json.JSONDecodeError) as error:
            issues.append(f"JSON read error: {error}")

    if issues:
        status = "FAIL"
    elif warnings:
        status = "REVIEW"
    else:
        status = "PASS"

    results.append({
        "reference": ref,
        "json_format": json_format,
        "pdf_pages": page_count,
        "pdf_reference": pdf_ref or "",
        "status": status,
        "issues": "; ".join(issues),
        "warnings": "; ".join(warnings),
    })


# 3. Save detailed report
with REPORT_FILE.open(
    "w", newline="", encoding="utf-8-sig"
) as file:
    writer = csv.DictWriter(
        file,
        fieldnames=[
            "reference",
            "json_format",
            "pdf_pages",
            "pdf_reference",
            "status",
            "issues",
            "warnings",
        ]
    )
    writer.writeheader()
    writer.writerows(results)


# 4. Print summary
passed = sum(r["status"] == "PASS" for r in results)
review = sum(r["status"] == "REVIEW" for r in results)
failed = sum(r["status"] == "FAIL" for r in results)

notice_count = sum(
    r["json_format"] == "NOTICE" for r in results
)
award_count = sum(
    r["json_format"] == "AWARD_STYLE" for r in results
)

print("=" * 50)
print("PROCUREMENT DATA VALIDATION REPORT")
print("=" * 50)

print(f"Total folders:       {len(results)}")
print(f"Passed checks:       {passed}")
print(f"Need review:         {review}")
print(f"Failed checks:       {failed}")
print()
print(f"Notice-style JSON:   {notice_count}")
print(f"Award-style JSON:    {award_count}")
print()
print(f"Report saved: {REPORT_FILE.name}")

print("\nRecords needing attention:")

for row in results:
    if row["status"] != "PASS":
        print(
            f"{row['reference']} | {row['status']} | "
            f"{row['issues']} {row['warnings']}"
        )


# 5. Random sample for manual checking
eligible = [
    row["reference"]
    for row in results
    if row["status"] == "PASS"
]

random.seed(42)
sample = random.sample(
    eligible, min(10, len(eligible))
)

print("\nRandom sample for manual accuracy checking:")

for ref in sample:
    print(f" - {ref}")

print("\nValidation completed.")
print("Existing procurement files were not modified.")
