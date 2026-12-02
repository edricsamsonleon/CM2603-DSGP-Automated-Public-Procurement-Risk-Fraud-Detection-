"""
Stage 2 (v2): download notice details + PDF for every award reference.

Changes from step2_notices.py:
- Reads references from BOTH award files (old 100 rows + new batch).
- Exact match on the Ref. No. column (no partial matches like /18 vs /180).
- Reference regex accepts any characters (fixes refs containing '&').
- Every failure is written to failed_refs.csv with a reason, so it can be retried.
- Skips references whose PDF already exists (safe to re-run any time).
"""

import csv
import json
import re
import time
from datetime import datetime
from pathlib import Path

import pymupdf
from playwright.sync_api import sync_playwright, TimeoutError as PlaywrightTimeoutError

URL = "https://promise.lk/?p=vendor_cont&a=all_procurements&type=e"
AWARD_FILES = [Path("stage1_awards.json"), Path("stage1_awards_batch2.json")]
BASE_DIR = Path("data/contracts")
FAILED_LOG = Path("failed_refs.csv")

TEST_LIMIT = None       # Change to a number for testing, then set to None for all
SKIP_KNOWN_NOT_FOUND = True
DELAY_SECONDS = 1.0


def safe_name(ref):
    return re.sub(r'[<>:"/\\|?*\x00-\x1f]', '_', ref).rstrip(' .')


def norm(ref):
    return re.sub(r"\s+", "", str(ref or "")).upper()


def extract_reference(text):
    match = re.search(r"Procurement\s+Ref\s+No\.?\s*:?\s*(\S+)", text, re.I)
    return match.group(1).strip(" :;,") if match else None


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


def log_failure(ref, stage, reason):
    new_file = not FAILED_LOG.exists()
    with FAILED_LOG.open("a", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        if new_file:
            w.writerow(["ref_no", "stage", "reason", "timestamp"])
        w.writerow([ref, stage, reason, datetime.now().isoformat(timespec="seconds")])


def pdf_path_for(ref):
    folder = BASE_DIR / safe_name(ref)
    return folder, folder / (safe_name(ref) + ".pdf"), folder / (safe_name(ref) + "_data.json")


def search_notice(page, ref):
    """Search for ref and open the result whose Ref. No. cell matches exactly."""
    page.goto(URL, wait_until="domcontentloaded", timeout=60000)
    search = page.locator("input[placeholder*='Search by Ref.No']")
    search.wait_for(state="visible", timeout=15000)
    search.fill(ref)
    page.locator("select").first.select_option(label="Any")
    page.get_by_role("button", name="Search", exact=True).click()

    # Wait until the results table has been replaced by the search result:
    # every row contains the ref, or the table says there is no data.
    try:
        page.wait_for_function(
            """ref => {
                const rows = Array.from(document.querySelectorAll('table tbody tr'))
                                  .filter(r => r.innerText.trim() !== '');
                if (rows.length === 0) return false;
                if (rows.length === 1 && /no (matching|data)/i.test(rows[0].innerText)) return true;
                return rows.every(r => r.innerText.includes(ref));
            }""",
            arg=ref,
            timeout=25000,
        )
    except PlaywrightTimeoutError:
        raise LookupError("search timed out (results did not settle)")
    page.wait_for_timeout(500)

    hits = page.evaluate(
        """target => {
            const norm = s => s.replace(/\\s+/g, '').toUpperCase();
            const rows = Array.from(document.querySelectorAll('table tbody tr'));
            const out = [];
            rows.forEach(r => {
                const cells = Array.from(r.querySelectorAll('td')).map(td => norm(td.innerText));
                if (!cells.includes(norm(target))) return;
                const link = Array.from(r.querySelectorAll('a')).find(a => /view/i.test(a.innerText));
                out.push(link ? link.href : null);
            });
            return out;
        }""",
        ref,
    )
    if len(hits) == 0:
        raise LookupError("not found in e-procurement notices")
    if len(hits) > 1:
        raise LookupError(f"{len(hits)} exact matches (ambiguous)")

    href = hits[0]
    if href and "view_procurement" in href:
        page.goto(href, wait_until="domcontentloaded", timeout=60000)
    else:
        row = page.locator("table tbody tr").filter(has_text=ref).first
        row.get_by_text("View", exact=True).click()

    # Wait until the notice page actually shows this reference
    try:
        page.wait_for_function(
            """ref => {
                const t = document.body.innerText;
                return /Procurement\\s+Ref\\s+No/i.test(t) && t.includes(ref);
            }""",
            arg=ref,
            timeout=30000,
        )
    except PlaywrightTimeoutError:
        raise ValueError("notice page did not show this reference")


def download_one(page, context, ref):
    folder, pdf_path, json_path = pdf_path_for(ref)
    if pdf_path.is_file():
        return "skipped"

    search_notice(page, ref)

    details_ref = extract_reference(page.locator("body").inner_text())
    if norm(details_ref) != norm(ref):
        raise ValueError(f"notice ref mismatch: {details_ref!r}")

    fields = extract_fields(page)
    button = page.locator("#download_form")
    if button.count() != 1:
        raise LookupError("no PDF download button on notice")
    form = button.evaluate("""element => {
        const f = element.closest('form');
        if (!f) return null;
        const values = Object.fromEntries(new FormData(f).entries());
        if (element.name) values[element.name] = element.value;
        return {action: f.action, method: f.method.toLowerCase(), values};
    }""")
    if not form or form["method"] != "post":
        raise ValueError("unexpected PDF form")

    response = None
    for attempt in (1, 2, 3):
        try:
            response = context.request.post(form["action"], form=form["values"], timeout=180000)
            break
        except Exception as exc:
            if attempt == 3:
                raise
            print(f"    PDF download problem for {ref} ({type(exc).__name__}), retrying...")
            time.sleep(5 * attempt)
    data = response.body()
    if not response.ok or not data.startswith(b"%PDF-"):
        raise ValueError(f"invalid PDF response (HTTP {response.status})")

    with pymupdf.open(stream=data, filetype="pdf") as pdf:
        pdf_text = "\n".join(p.get_text() for p in pdf)
    pdf_ref = extract_reference(pdf_text)
    if norm(pdf_ref) != norm(ref):
        raise ValueError(f"PDF ref mismatch/unreadable: {pdf_ref!r}")

    folder.mkdir(parents=True, exist_ok=True)
    payload = {
        "ref_no": ref,
        "source": URL,
        "notice_fields": fields,
        "pdf_file": pdf_path.name,
        "pdf_reference_verified": True,
        "downloaded_at": datetime.now().isoformat(timespec="seconds"),
    }
    pdf_path.write_bytes(data)
    if not json_path.exists():
        json_path.write_text(json.dumps(payload, indent=4, ensure_ascii=False), encoding="utf-8")
    return "saved"


def main():
    refs = []
    for f in AWARD_FILES:
        if f.exists():
            rows = json.loads(f.read_text(encoding="utf-8"))
            refs += [str(r["ref_no"]).strip() for r in rows if str(r.get("ref_no", "")).strip()]
    refs = list(dict.fromkeys(refs))

    # References already confirmed as "not found" are skipped (they are not e-procurement notices)
    not_found = set()
    if FAILED_LOG.exists() and SKIP_KNOWN_NOT_FOUND:
        with FAILED_LOG.open(encoding="utf-8-sig") as f:
            for row in csv.DictReader(f):
                if "not found in e-procurement" in row.get("reason", ""):
                    not_found.add(row["ref_no"])

    pending = [r for r in refs if not pdf_path_for(r)[1].is_file() and r not in not_found]
    print(f"Skipped as known 'not found': {len(not_found)}")
    selected = pending[:TEST_LIMIT] if TEST_LIMIT is not None else pending

    print(f"Unique references: {len(refs)}")
    print(f"Already downloaded: {len(refs) - len(pending)}")
    print(f"This run will try: {len(selected)}")

    results = {"saved": 0, "skipped": 0, "failed": 0}
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=False)
        context = browser.new_context(accept_downloads=True)
        page = context.new_page()
        try:
            for i, ref in enumerate(selected, 1):
                try:
                    outcome = download_one(page, context, ref)
                    results[outcome] += 1
                    print(f"[{i}/{len(selected)}] {outcome.upper()}  {ref}")
                except Exception as exc:
                    results["failed"] += 1
                    reason = f"{type(exc).__name__}: {str(exc).splitlines()[0][:150]}"
                    log_failure(ref, "notice", reason)
                    print(f"[{i}/{len(selected)}] FAILED {ref} -> {reason}")
                time.sleep(DELAY_SECONDS)
        finally:
            browser.close()

    total_done = sum(pdf_path_for(r)[1].is_file() for r in refs)
    print("\n========== RESULTS ==========")
    print(f"This run: {results}")
    print(f"References with PDF now: {total_done} / {len(refs)}")
    print(f"Failures logged in: {FAILED_LOG}")


if __name__ == "__main__":
    main()
