
import json
from playwright.sync_api import sync_playwright, TimeoutError as PlaywrightTimeoutError

AWARDS_URL = "https://promise.lk/?p=public_cont&a=view_proc_awarded_public"
OUTPUT_FILE = "stage1_awards_test.json"
TARGET_COUNT = 12


def scrape_awards():
    awards_data = []
    seen_refs = set()

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=False)
        context = browser.new_context()
        page = context.new_page()

        try:
            print("Opening Promise.lk Awards Page...")
            page.goto(AWARDS_URL, timeout=60000)
            page.wait_for_selector("table tbody tr")

            # Keep the table at 10 rows per page
            dropdown = page.locator(
                ".dataTables_length select, "
                "select[name*='length']"
            )

            if dropdown.count() > 0:
                dropdown.first.select_option("10")
                page.wait_for_timeout(1000)

            page_number = 1

            while len(awards_data) < TARGET_COUNT:

                print(f"\n--- PAGE {page_number} ---")

                rows = page.locator("table tbody tr")
                row_count = rows.count()

                print(f"Found {row_count} rows.")

                for idx in range(row_count):

                    if len(awards_data) >= TARGET_COUNT:
                        break

                    row = rows.nth(idx)
                    cols = row.locator("td").all_text_contents()

                    if len(cols) < 9:
                        print(f"Skipping incomplete row {idx + 1}")
                        continue

                    ref_no = cols[4].strip()

                    if not ref_no or ref_no in seen_refs:
                        print(f"Skipping duplicate/empty ref: {ref_no}")
                        continue

                    record = {
                        "ref_no": ref_no,
                        "buyer": cols[1].strip(),
                        "title": cols[3].strip(),
                        "value": cols[7].strip(),
                        "date": cols[8].strip(),
                        "total_bids": "Unknown",
                        "supplier": "Unknown"
                    }

                    print(f"Extracting: {ref_no}")

                    try:
                        row.scroll_into_view_if_needed()

                        view_btn = row.locator(
                            "a:has-text('View Details'), "
                            "button:has-text('View Details')"
                        ).first

                        view_btn.click(timeout=5000)

                        modal = page.locator(
                            ".modal:visible, "
                            "div[role='dialog']:visible"
                        ).first

                        modal.wait_for(
                            state="visible",
                            timeout=7000
                        )

                        bid_table = modal.locator(
                            "table:has-text('Successful Bidder')"
                        )

                        if bid_table.count() > 0:
                            cells = (
                                bid_table.locator("tbody tr")
                                .first.locator("td")
                                .all_text_contents()
                            )

                            if len(cells) >= 3:
                                record["total_bids"] = cells[1].strip()
                                record["supplier"] = cells[2].strip()

                        close_btn = modal.locator(
                            "button:has-text('Close'), "
                            ".close, button.btn-close"
                        ).first

                        close_btn.click(timeout=5000)
                        modal.wait_for(
                            state="hidden",
                            timeout=5000
                        )

                    except Exception as e:
                        print(f"Warning: Modal issue for {ref_no}: {e}")

                        try:
                            close_btn = page.locator(
                                ".modal:visible "
                                "button:has-text('Close'), "
                                ".modal:visible .close"
                            ).first

                            if close_btn.count() > 0:
                                close_btn.click(force=True)
                        except Exception:
                            pass

                    awards_data.append(record)
                    seen_refs.add(ref_no)

                    print(
                        f"Collected {len(awards_data)}/{TARGET_COUNT}"
                    )

                # Save progress after each page
                with open(OUTPUT_FILE, "w", encoding="utf-8") as f:
                    json.dump(
                        awards_data,
                        f,
                        indent=4,
                        ensure_ascii=False
                    )

                if len(awards_data) >= TARGET_COUNT:
                    break

                # Move to the next DataTables page
                next_button = page.locator(
                    ".dataTables_paginate .next, "
                    ".dt-paging-button.next"
                ).first

                if next_button.count() == 0:
                    print("No Next button found.")
                    break

                classes = next_button.get_attribute("class") or ""
                aria_disabled = next_button.get_attribute("aria-disabled")

                if (
                    "disabled" in classes.split()
                    or aria_disabled == "true"
                ):
                    print("Reached final page.")
                    break

                previous_first_ref = None

                if row_count > 0:
                    previous_cells = rows.first.locator("td").all_text_contents()
                    if len(previous_cells) > 4:
                        previous_first_ref = previous_cells[4].strip()

                print("Clicking Next...")

                next_button.click(timeout=10000)

                # Wait for the table content to change
                try:
                    if previous_first_ref:
                        page.wait_for_function(
                            """previousRef => {
                                const row = document.querySelector(
                                    'table tbody tr'
                                );
                                if (!row) return false;
                                const cells = row.querySelectorAll('td');
                                return cells.length > 4 &&
                                    cells[4].innerText.trim() !== previousRef;
                            }""",
                            arg=previous_first_ref,
                            timeout=10000
                        )
                    else:
                        page.wait_for_timeout(1000)

                except PlaywrightTimeoutError:
                    print("Table did not change after clicking Next.")
                    break

                page_number += 1

        finally:
            browser.close()

    with open(OUTPUT_FILE, "w", encoding="utf-8") as f:
        json.dump(
            awards_data,
            f,
            indent=4,
            ensure_ascii=False
        )

    print("\n========== RESULTS ==========")
    print(f"Total unique awards: {len(awards_data)}")
    print(f"Saved to: {OUTPUT_FILE}")

    unknown_count = sum(
        1 for record in awards_data
        if record["supplier"] == "Unknown"
    )

    print(f"Records with unknown suppliers: {unknown_count}")

    if len(awards_data) == TARGET_COUNT:
        print("SUCCESS: 12 unique records collected.")
    else:
        print(
            f"INCOMPLETE: Expected 12, got {len(awards_data)}."
        )


if __name__ == "__main__":
    scrape_awards()
