"""
Stage 1 (v2.1): collect award rows from PROMISe at scale.

- Main table:  #datatable        (pagination: #datatable_next)
- Popup:       #viewModal        (bidder table: #view_table)
- Keeps every award row; unique key = award ID (AW.....).
- Waits until the popup shows THIS row's award ID before reading it.
- Captures all lots in the popup (supplier, reg no, bids, currency, value, award date).
- Writes to a batch file, saves after every page, resumes automatically.
- Skips rows already present in stage1_awards.json.
"""

import json
import time
from pathlib import Path

from playwright.sync_api import sync_playwright, TimeoutError as PlaywrightTimeoutError

AWARDS_URL = "https://promise.lk/?p=public_cont&a=view_proc_awarded_public"

EXISTING_FILE = Path("stage1_awards.json")          # current 100 rows (read only)
OUTPUT_FILE = Path("stage1_awards_batch2.json")     # new rows go here
PROGRESS_FILE = Path("stage1_progress.json")        # remembers next page to scrape

TARGET_NEW_ROWS = 700   # test with 20 first, then set to 700
START_PAGE = 1          # only used on the very first run
DELAY_SECONDS = 1.0     # pause between popups

MAIN_ROWS = "#datatable tbody tr"


# ---------- helpers ----------

def load_json(path, default):
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    return default


def save_json(path, data):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=4, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)


def tuple_key(record):
    return (record["ref_no"], record.get("value", ""), record.get("date", ""))


def first_award_id(page):
    return page.evaluate(
        """() => {
            const td = document.querySelector('#datatable tbody tr td');
            return td ? td.innerText.trim() : null;
        }"""
    )


def wait_table_changed(page, previous_id, timeout=20000):
    page.wait_for_function(
        """prev => {
            const td = document.querySelector('#datatable tbody tr td');
            return td && td.innerText.trim() !== '' && td.innerText.trim() !== prev;
        }""",
        arg=previous_id,
        timeout=timeout,
    )


def force_close_modal(page):
    """Close the popup and make sure no dark overlay is left behind."""
    try:
        page.locator("#viewModal .modal-footer button[data-dismiss='modal']").click(timeout=3000)
    except Exception:
        pass
    try:
        page.wait_for_function(
            """() => {
                const m = document.querySelector('#viewModal');
                const hidden = !m || getComputedStyle(m).display === 'none';
                return hidden && !document.querySelector('.modal-backdrop');
            }""",
            timeout=4000,
        )
    except PlaywrightTimeoutError:
        page.evaluate(
            """() => {
                if (window.jQuery) { try { jQuery('#viewModal').modal('hide'); } catch (e) {} }
                const m = document.querySelector('#viewModal');
                if (m) { m.style.display = 'none'; m.classList.remove('in', 'show'); }
                document.querySelectorAll('.modal-backdrop').forEach(b => b.remove());
                document.body.classList.remove('modal-open');
                document.body.style.paddingRight = '';
            }"""
        )
        page.wait_for_timeout(300)


def read_modal(page, row, award_id):
    """Open this row's popup and return its contents as a dict."""
    try:
        row.scroll_into_view_if_needed(timeout=3000)
        row.locator("a:has-text('View Details'), button:has-text('View Details')").first.click(timeout=4000)
    except Exception:
        # Fallback: click the button directly in the page (skips Playwright's visibility checks)
        clicked = row.evaluate(
            """tr => {
                const els = Array.from(tr.querySelectorAll('a, button'));
                const btn = els.find(e => /view/i.test(e.innerText)) || els[els.length - 1];
                if (!btn) return 'NO BUTTON: ' + tr.innerText.slice(0, 80);
                btn.scrollIntoView({block: 'center'});
                btn.click();
                return 'ok';
            }"""
        )
        if clicked != "ok":
            raise RuntimeError(clicked)

    # Wait until the popup is open AND shows this award's ID AND the lot table has rows
    page.wait_for_function(
        """aid => {
            const m = document.querySelector('#viewModal');
            if (!m || getComputedStyle(m).display === 'none') return false;
            const body = m.querySelector('.modal-body');
            if (!body || !body.innerText.includes(aid)) return false;
            const rows = m.querySelectorAll('#view_table tbody tr');
            return rows.length > 0 && rows[0].querySelectorAll('td').length > 1;
        }""",
        arg=award_id,
        timeout=15000,
    )

    data = page.evaluate(
        """() => {
            const m = document.querySelector('#viewModal');
            const summary = {};
            m.querySelectorAll('.modal-body table:not(#view_table) tr').forEach(tr => {
                const th = tr.querySelector('th'), td = tr.querySelector('td');
                if (th && td) summary[th.innerText.trim()] = td.innerText.trim();
            });
            const headers = Array.from(m.querySelectorAll('#view_table thead th'))
                                 .map(th => th.innerText.trim());
            const lots = Array.from(m.querySelectorAll('#view_table tbody tr')).map(tr => {
                const cells = Array.from(tr.querySelectorAll('td')).map(td => td.innerText.trim());
                const o = {};
                headers.forEach((h, i) => { if (h) o[h] = cells[i] ?? ''; });
                return o;
            });
            return {summary, lots};
        }"""
    )
    force_close_modal(page)
    return data


def go_to_page(page, target):
    if target <= 1:
        return
    before = first_award_id(page)
    page.evaluate(
        """n => jQuery('#datatable').DataTable().page(n - 1).draw('page')""",
        target,
    )
    wait_table_changed(page, before)


def click_next(page):
    nxt = page.locator("#datatable_next")
    if "disabled" in (nxt.get_attribute("class") or "").split():
        return False
    before = first_award_id(page)
    nxt.locator("a").click(timeout=10000)
    wait_table_changed(page, before)
    return True


# ---------- main ----------

def scrape():
    existing = load_json(EXISTING_FILE, [])
    collected = load_json(OUTPUT_FILE, [])
    before_clean = len(collected)
    collected = [r for r in collected if not r.get("warning", "").startswith("modal_failed")]
    if len(collected) < before_clean:
        print(f"Removed {before_clean - len(collected)} failed rows so they will be retried.")
    progress = load_json(PROGRESS_FILE, {"next_page": START_PAGE})
    consecutive_failures = 0

    seen_ids = {r["award_id"] for r in collected}
    existing_tuples = {tuple_key(r) for r in existing}
    page_no = progress["next_page"]

    print(f"Already in batch file: {len(collected)} rows. Starting at page {page_no}.")

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=False)
        page = browser.new_page(viewport={"width": 1600, "height": 1000})
        try:
            page.goto(AWARDS_URL, timeout=60000)
            page.wait_for_selector(MAIN_ROWS, timeout=30000)
            go_to_page(page, page_no)

            while len(collected) < TARGET_NEW_ROWS:
                rows = page.locator(MAIN_ROWS)
                n = rows.count()
                print(f"\n--- PAGE {page_no} ({n} rows) ---")

                for i in range(n):
                    if len(collected) >= TARGET_NEW_ROWS:
                        break
                    row = rows.nth(i)
                    cols = [c.strip() for c in row.locator("td").all_text_contents()]
                    if len(cols) < 9 or not cols[4]:
                        continue

                    record = {
                        "award_id": cols[0],
                        "buyer": cols[1],
                        "buyer_reg_no": cols[2],
                        "title": cols[3],
                        "ref_no": cols[4],
                        "contract_file_no": cols[5],
                        "category": cols[6],
                        "value": cols[7],
                        "date": cols[8],
                        "total_bids": "Unknown",
                        "supplier": "Unknown",
                        "supplier_reg_no": "",
                        "currency": "",
                        "lots": [],
                        "warning": "",
                        "source_page": page_no,
                    }
                    if record["award_id"] in seen_ids:
                        continue
                    if tuple_key(record) in existing_tuples:
                        print(f"  already in stage1_awards.json: {record['ref_no']}")
                        continue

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
                            if len(lots) > 1:
                                record["warning"] = f"multiple_lots({len(lots)})"
                            else:
                                record["warning"] = ""
                            break
                        except Exception as exc:
                            force_close_modal(page)
                            record["warning"] = f"modal_failed: {type(exc).__name__}: {str(exc).splitlines()[0][:120]}"
                            if attempt == 1:
                                page.wait_for_timeout(2000)

                    if record["warning"].startswith("modal_failed"):
                        consecutive_failures += 1
                        print(f"  popup failed for {record['award_id']} ({consecutive_failures} in a row)")
                        print(f"     reason: {record['warning']}")
                        shot = f"debug_fail_{record['award_id']}.png"
                        try:
                            page.screenshot(path=shot, full_page=True)
                            info = page.evaluate(
                                """() => ({
                                    url: location.href,
                                    rows: document.querySelectorAll('#datatable tbody tr').length,
                                    buttons: document.querySelectorAll('#datatable tbody tr a, #datatable tbody tr button').length,
                                    modalOpen: !!document.querySelector('#viewModal.in, #viewModal.show'),
                                    backdrops: document.querySelectorAll('.modal-backdrop').length,
                                    pageInfo: (document.querySelector('#datatable_info') || {}).innerText || ''
                                })"""
                            )
                            print(f"     screenshot: {shot}")
                            print(f"     page state: {info}")
                        except Exception as exc:
                            print(f"     (could not capture debug info: {exc})")
                        if consecutive_failures >= 3:
                            print("\n3 popups failed in a row - the page probably reset. "
                                  "Saving and stopping. Just run the script again to resume.")
                            return
                        continue
                    consecutive_failures = 0

                    seen_ids.add(record["award_id"])
                    collected.append(record)
                    note = f"  ({record['warning']})" if record["warning"] else ""
                    print(f"  [{len(collected)}/{TARGET_NEW_ROWS}] {record['award_id']} "
                          f"{record['ref_no']} -> {record['supplier']} | bids {record['total_bids']}{note}")
                    time.sleep(DELAY_SECONDS)

                save_json(OUTPUT_FILE, collected)
                save_json(PROGRESS_FILE, {"next_page": page_no + 1})

                if len(collected) >= TARGET_NEW_ROWS:
                    break
                try:
                    if not click_next(page):
                        print("Reached the last page.")
                        break
                except PlaywrightTimeoutError:
                    print("Table did not change after Next; stopping. Re-run to resume.")
                    break
                page_no += 1
        finally:
            save_json(OUTPUT_FILE, collected)
            browser.close()

    refs = {r["ref_no"] for r in collected}
    unknown = sum(r["supplier"] == "Unknown" for r in collected)
    failed = sum(r["warning"].startswith("modal_failed") for r in collected)
    multi = sum(r["warning"].startswith("multiple_lots") for r in collected)
    print("\n========== RESULTS ==========")
    print(f"Rows in {OUTPUT_FILE}: {len(collected)}")
    print(f"Unique references:    {len(refs)}")
    print(f"Unknown suppliers:    {unknown}")
    print(f"Popup failures:       {failed}")
    print(f"Multi-lot awards:     {multi}")


if __name__ == "__main__":
    scrape()
