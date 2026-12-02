import json
import re
from pathlib import Path

import pymupdf
from playwright.sync_api import sync_playwright

URL = "https://promise.lk/?p=vendor_cont&a=all_procurements&type=e"
AWARDS_FILE = Path("stage1_awards.json")
BASE_DIR = Path("data/contracts")
TEST_LIMIT = None # Change to None after reviewing the test results.


def safe_name(ref):
    return re.sub(r'[<>:"/\\|?*\x00-\x1f]', '_', ref).rstrip(' .')


def extract_reference(text):
    match = re.search(r"Procurement\s+Ref\s+No\.?\s*:?\s*([A-Za-z0-9/-]+)", text, re.I)
    return match.group(1).strip() if match else None


def extract_fields(page):
    fields = {}
    for row in page.locator("table tr").all():
        cells = row.locator("th, td").all_text_contents()
        if len(cells) >= 2:
            key = " ".join(cells[0].split()).rstrip(":")
            value = " ".join(cells[1].split())
            if key:
                fields[key] = value
    return fields


def download_one(page, context, ref):
    folder = BASE_DIR / safe_name(ref)
    pdf_path = folder / (safe_name(ref) + ".pdf")
    json_path = folder / (safe_name(ref) + "_data.json")

    if pdf_path.is_file():
        print(f"SKIP existing primary PDF: {ref} (not revalidated)")
        return "skipped"

    page.goto(URL, wait_until="domcontentloaded", timeout=60000)
    search = page.locator("input[placeholder*='Search by Ref.No']")
    search.wait_for(state="visible", timeout=15000)
    search.fill(ref)
    page.locator("select").first.select_option(label="Any")
    page.get_by_role("button", name="Search", exact=True).click()

    rows = page.locator("table tbody tr")
    page.wait_for_function(
    """ref => Array.from(document.querySelectorAll('table tbody tr'))
        .some(row => row.innerText.includes(ref))""",
    arg=ref,
    timeout=15000
    )
    matching = rows.filter(has_text=ref)
    if matching.count() != 1:
        raise ValueError(f"Expected exactly one result containing {ref}; found {matching.count()}")
    matching.first.get_by_text("View", exact=True).click()
    page.get_by_text("Primary Details").wait_for(state="visible", timeout=15000)

    details_ref = extract_reference(page.locator("body").inner_text())
    if details_ref != ref:
        raise ValueError(f"Notice reference mismatch: {details_ref!r} != {ref!r}")

    fields = extract_fields(page)
    button = page.locator("#download_form")
    if button.count() != 1:
        raise ValueError("PDF download form not found uniquely")
    form = button.evaluate("""element => {
        const f = element.closest('form');
        if (!f) return null;
        const values = Object.fromEntries(new FormData(f).entries());
        if (element.name) values[element.name] = element.value;
        return {action: f.action, method: f.method.toLowerCase(), values};
    }""")
    if not form or form["method"] != "post":
        raise ValueError("Expected POST PDF form")

    response = context.request.post(form["action"], form=form["values"], timeout=60000)
    data = response.body()
    if not response.ok or not data.startswith(b"%PDF-"):
        raise ValueError(f"Invalid PDF response: HTTP {response.status}")

    with pymupdf.open(stream=data, filetype="pdf") as pdf:
        pdf_text = "\n".join(p.get_text() for p in pdf)
    pdf_ref = extract_reference(pdf_text)
    if pdf_ref != ref:
        raise ValueError(f"PDF reference mismatch/unreadable: {pdf_ref!r} != {ref!r}")

    folder.mkdir(parents=True, exist_ok=True)
    # Do not overwrite an existing metadata file: keep the original for review.
    if json_path.exists():
        json_path = folder / (safe_name(ref) + "_notice_verified.json")
    if json_path.exists():
        raise ValueError(f"Verified JSON already exists: {json_path}")
    payload = {"ref_no": ref, "source": URL, "notice_fields": fields,
               "pdf_file": pdf_path.name, "pdf_reference_verified": True}
    pdf_path.write_bytes(data)
    json_path.write_text(json.dumps(payload, indent=4, ensure_ascii=False), encoding="utf-8")
    print(f"SAVED: {pdf_path} and {json_path}")
    return "saved"


def main():
    awards = json.loads(AWARDS_FILE.read_text(encoding="utf-8"))
    refs = list(dict.fromkeys(str(row["ref_no"]).strip() for row in awards))
    pending = [r for r in refs if not (BASE_DIR / safe_name(r) / (safe_name(r) + ".pdf")).is_file()]
    print(f"Unique refs: {len(refs)}; primary PDFs absent at expected paths: {len(pending)}")
    selected = pending[:TEST_LIMIT] if TEST_LIMIT is not None else pending
    print(f"This run will attempt {len(selected)} references.")
    results = {"saved": 0, "skipped": 0, "failed": 0}
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(accept_downloads=True)
        page = context.new_page()
        try:
            for i, ref in enumerate(selected, 1):
                print(f"\n[{i}/{len(selected)}] {ref}")
                try:
                    outcome = download_one(page, context, ref)
                    results[outcome] += 1
                except Exception as exc:
                    results["failed"] += 1
                    print(f"FAILED {ref}: {type(exc).__name__}: {exc}")
        finally:
            browser.close()
    print("\nRUN SUMMARY:", results)
    print("Note: failures may mean no matching notice/PDF exists; investigate individually.")


if __name__ == "__main__":
    main()
