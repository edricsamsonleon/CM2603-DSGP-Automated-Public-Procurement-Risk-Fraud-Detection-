"""
Stage 1b: re-collect the award rows from the ORIGINAL stage1_awards.json
using the new (verified) popup reader from step1_awards_v2.py.

Why: the original 100 rows were scraped with the old script, which could read
the previous row's popup (wrong supplier / bid count) and has no award ID,
lots or registration numbers.

How: for each reference in stage1_awards.json it searches the award list,
keeps only rows whose "Procurement Reference No" is exactly that reference,
and reads each row's popup (waiting until the popup shows that row's award ID).

Outputs (stage1_awards.json is NOT changed):
  stage1_awards_recollected.json   new award rows, same format as stage1_awards_batch2.json
  recollect_report.csv             per reference: old vs new supplier/value, MATCH / DIFFERENT / NOT_FOUND

Safe to stop (Ctrl+C) and re-run: finished references are skipped.
Needs step1_awards_v2.py in the same folder.
"""

import csv
import json
import re
import time
from collections import Counter
from pathlib import Path

from playwright.sync_api import sync_playwright, TimeoutError as PlaywrightTimeoutError

from step1_awards_v2 import AWARDS_URL, read_modal, force_close_modal, load_json, save_json

OLD_FILE = Path("stage1_awards.json")
OUT_FILE = Path("stage1_awards_recollected.json")
REPORT_FILE = Path("recollect_report.csv")

TEST_LIMIT = None          # test with 5 first, then set to None for all 96
DELAY_SECONDS = 1.0


def norm(s):
    return re.sub(r"[^A-Z0-9]", "", str(s or "").upper())


def money(s):
    s = str(s or "").replace(",", "").strip()
    try:
        return round(float(s), 2)
    except ValueError:
        return None


def search_awards(page, ref):
    """Filter the award list to this reference (DataTables search, 100 rows per page)."""
    page.evaluate(
        """ref => {
            const t = jQuery('#datatable').DataTable();
            t.page.len(100);
            t.search(ref).draw();
        }""",
        ref,
    )
    try:
        page.wait_for_function(
            """ref => {
                const rows = Array.from(document.querySelectorAll('#datatable tbody tr'));
                if (rows.length === 0) return false;
                if (rows.length === 1 && /no (matching|data)/i.test(rows[0].innerText)) return true;
                return rows.every(r => r.innerText.includes(ref));
            }""",
            arg=ref,
            timeout=30000,
        )
    except PlaywrightTimeoutError:
        raise LookupError("search did not settle")
    page.wait_for_timeout(500)


def collect_ref(page, ref):
    """Return the award rows (with popup data) whose reference column equals ref exactly."""
    search_awards(page, ref)
    records = []
    rows = page.locator("#datatable tbody tr")
    for i in range(rows.count()):
        row = rows.nth(i)
        cols = [c.strip() for c in row.locator("td").all_text_contents()]
        if len(cols) < 9 or norm(cols[4]) != norm(ref):
            continue
        record = {
            "award_id": cols[0], "buyer": cols[1], "buyer_reg_no": cols[2], "title": cols[3],
            "ref_no": cols[4], "contract_file_no": cols[5], "category": cols[6],
            "value": cols[7], "date": cols[8],
            "total_bids": "Unknown", "supplier": "Unknown", "supplier_reg_no": "", "currency": "",
            "lots": [], "warning": "", "source": "recollected",
        }
        for attempt in (1, 2):
            try:
                data = read_modal(page, row, record["award_id"])
                lots = data["lots"]
                record["lots"] = lots
                if lots:
                    first = lots[0]
                    record["total_bids"] = first.get("Total Number of Bids Received", "Unknown")
                    record["supplier"] = first.get("Successful Bidder - Name", "Unknown")
                    record["supplier_reg_no"] = first.get("Successful Bidder - Reg No", "")
                    record["currency"] = first.get("Currency", "")
                record["warning"] = f"multiple_lots({len(lots)})" if len(lots) > 1 else ""
                break
            except Exception as exc:
                force_close_modal(page)
                record["warning"] = f"modal_failed: {type(exc).__name__}: {str(exc).splitlines()[0][:120]}"
                if attempt == 1:
                    page.wait_for_timeout(2000)
        records.append(record)
        time.sleep(DELAY_SECONDS)
    return records


def compare(old_rows, new_rows):
    if not new_rows:
        return "NOT_FOUND"
    if any(r["warning"].startswith("modal_failed") for r in new_rows):
        return "POPUP_FAILED"
    old = Counter((norm(r["supplier"]), money(r["value"])) for r in old_rows)
    new = Counter((norm(r["supplier"]), money(r["value"])) for r in new_rows)
    return "MATCH" if old == new else "DIFFERENT"


def main():
    old = load_json(OLD_FILE, [])
    by_ref = {}
    for r in old:
        by_ref.setdefault(str(r["ref_no"]).strip(), []).append(r)

    collected = load_json(OUT_FILE, [])
    done = set()
    if REPORT_FILE.exists():
        with REPORT_FILE.open(encoding="utf-8-sig") as f:
            done = {row["ref_no"] for row in csv.DictReader(f) if row["status"] != "POPUP_FAILED"}
    collected = [r for r in collected if r["ref_no"] in done]   # drop rows of refs that will be retried

    pending = [ref for ref in by_ref if ref not in done]
    selected = pending[:TEST_LIMIT] if TEST_LIMIT is not None else pending
    print(f"References in {OLD_FILE}: {len(by_ref)} | already done: {len(done)} | this run: {len(selected)}")

    new_file = not REPORT_FILE.exists()
    with sync_playwright() as p, REPORT_FILE.open("a", newline="", encoding="utf-8-sig") as rep:
        w = csv.writer(rep)
        if new_file:
            w.writerow(["ref_no", "status", "old_rows", "new_rows",
                        "old_supplier_value", "new_supplier_value"])
        browser = p.chromium.launch(headless=False)
        page = browser.new_page(viewport={"width": 1600, "height": 1000})
        try:
            page.goto(AWARDS_URL, timeout=60000)
            page.wait_for_selector("#datatable tbody tr", timeout=30000)
            for i, ref in enumerate(selected, 1):
                try:
                    new_rows = collect_ref(page, ref)
                except Exception as exc:
                    print(f"[{i}/{len(selected)}] ERROR {ref}: {type(exc).__name__}: {exc}")
                    continue
                status = compare(by_ref[ref], new_rows)
                if status != "POPUP_FAILED":
                    collected.extend(new_rows)
                    save_json(OUT_FILE, collected)
                old_txt = " ; ".join(f"{r['supplier']} = {r['value']}" for r in by_ref[ref])
                new_txt = " ; ".join(f"{r['supplier']} = {r['value']}" for r in new_rows)
                w.writerow([ref, status, len(by_ref[ref]), len(new_rows), old_txt, new_txt])
                rep.flush()
                print(f"[{i}/{len(selected)}] {status:12s} {ref}  old {len(by_ref[ref])} row(s), new {len(new_rows)}")
        finally:
            save_json(OUT_FILE, collected)
            browser.close()

    with REPORT_FILE.open(encoding="utf-8-sig") as f:
        counts = Counter(row["status"] for row in csv.DictReader(f))
    print("\n========== RECOLLECT RESULTS ==========")
    print(f"Status so far: {dict(counts)}")
    print(f"Rows in {OUT_FILE}: {len(collected)}")
    print(f"Details: {REPORT_FILE}")


if __name__ == "__main__":
    main()
