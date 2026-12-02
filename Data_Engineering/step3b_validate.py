"""
Stage 3b: validate the merged OCDS data before cleaning.

Reads:   data/ocds_all.jsonl  (+ the award files, for a cross-check)
Writes:  ocds_validation_report.csv   one row per problem found (ERRORs first)
Prints:  a summary: problems by type, and how complete each key field is

Nothing is changed. Run:  python step3b_validate.py

Severity
  ERROR  - should be impossible; the record is wrong or broken
  WARN   - possible but suspicious; check before relying on it
"""

import csv
import json
import re
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent
JSONL = ROOT / "data" / "ocds_all.jsonl"
AWARD_FILES = [ROOT / "stage1_awards_recollected.json", ROOT / "stage1_awards_batch2.json"]
REPORT = ROOT / "ocds_validation_report.csv"

CPV_RE = re.compile(r"^\d{8}-\d$")


def dt(s):
    try:
        return datetime.fromisoformat(s) if s else None
    except (TypeError, ValueError):
        return None


def money(s):
    try:
        return float(str(s).replace(",", "").strip())
    except (TypeError, ValueError):
        return None


def award_row_totals():
    """award_id -> value shown in the main award list (the award's total)."""
    totals = {}
    for f in AWARD_FILES:
        if f.exists():
            for r in json.loads(f.read_text(encoding="utf-8")):
                if r.get("award_id"):
                    totals[r["award_id"]] = money(r.get("value"))
    return totals


def check(r, totals, problems):
    ref = r.get("tender", {}).get("id") or r.get("ocid")

    def add(sev, check_name, detail=""):
        problems.append({"ref_no": ref, "severity": sev, "check": check_name, "detail": str(detail)[:200]})

    t = r.get("tender", {})
    q = r.get("quality", {})

    # ---- identity ----------------------------------------------------------
    if not r.get("ocid", "").endswith(str(t.get("id", ""))):
        add("ERROR", "ocid does not match tender id", r.get("ocid"))
    if not (r.get("buyer") or {}).get("name"):
        add("ERROR", "buyer name missing")
    if not t.get("title"):
        add("ERROR", "tender title missing")

    # ---- dates -------------------------------------------------------------
    period = t.get("tenderPeriod") or {}
    start, end = dt(period.get("startDate")), dt(period.get("endDate"))
    if not start or not end:
        add("ERROR", "tender start/end date missing or unparseable", period)
    elif end <= start:
        add("ERROR", "tender closes before it opens", f"{start} -> {end}")
    else:
        days = (end - start).total_seconds() / 86400
        if days < 1:
            add("WARN", "bidding window under 1 day", f"{days:.2f} days")
        if days > 120:
            add("WARN", "bidding window over 120 days", f"{days:.0f} days")

    # ---- items -------------------------------------------------------------
    items = t.get("items") or []
    if not items:
        add("ERROR", "no items")
    for it in items:
        iid = it.get("id")
        if not it.get("description"):
            add("ERROR", "item description missing", f"item {iid}")
        qty = it.get("quantity")
        if qty is None:
            add("WARN", "item quantity missing", f"item {iid}")
        elif qty <= 0:
            add("ERROR", "item quantity zero or negative", f"item {iid}: {qty}")
        if not (it.get("unit") or {}).get("name"):
            add("WARN", "item unit missing", f"item {iid}")
        cpv = (it.get("classification") or {}).get("id")
        if not cpv:
            add("WARN", "item CPV code missing", f"item {iid}")
        elif not CPV_RE.match(cpv):
            add("ERROR", "item CPV code malformed", f"item {iid}: {cpv}")

    # ---- awards ------------------------------------------------------------
    awards = r.get("awards") or []
    if not awards:
        add("ERROR", "no awards")
    seen = Counter()
    lot_sum = defaultdict(float)       # values we use (excluding-tax column)
    lkr_sum = defaultdict(float)       # the portal's "in LKR" column
    bid_by_award = {s.get("id", "").rsplit("-bids", 1)[0]: s.get("value")
                    for s in (r.get("bids") or {}).get("statistics", [])}
    for a in awards:
        aid = a.get("id")
        sup = (a.get("suppliers") or [{}])[0].get("name")
        if (a.get("value") or {}).get("amount") is None and bid_by_award.get(aid) is None:
            add("ERROR", "malformed award entry (no value and no bid count)", aid)
        if not sup or sup.lower() == "unknown":
            add("ERROR", "award supplier missing", aid)
        val = (a.get("value") or {}).get("amount")
        p = a.get("promise") or {}
        if val is None:
            add("WARN", "award value missing", f"{aid} formula={p.get('value_formula')}")
        elif val <= 0:
            add("ERROR", "award value zero or negative", f"{aid}: {val}")
        else:
            lot_sum[p.get("award_row_id")] += val
            lkr_sum[p.get("award_row_id")] += p.get("lkr_column_value") or val
        ad = dt(a.get("date"))
        if not ad:
            add("WARN", "award date missing", aid)
        elif end and ad.date() < end.date():
            add("ERROR", "award dated before bidding closed", f"{aid}: award {ad.date()} < close {end.date()}")
        seen[(sup, val, p.get("lot_no"))] += 1
        if p.get("value_flag") == "value_columns_disagree":
            add("WARN", "portal value columns disagree", f"{aid}: used {val}, LKR column {p.get('lkr_column_value')}")
        if p.get("remarks") and re.search(r"recall|cancel", p["remarks"], re.I):
            add("WARN", "some items recalled/cancelled", f"{aid}: {p['remarks'][:120]}")
    for k, n in seen.items():
        if n > 1:
            add("WARN", "same supplier/value/lot appears more than once", f"{k} x{n}")

    # lots of one award should add up to the award total shown in the award list.
    # The list total is built from the portal's "in LKR" column, so a mismatch that
    # disappears when we use that column is explained (VAT added / value typo), not new.
    def close(a, b):
        return abs(a - b) <= max(1.0, 0.001 * b)

    for row_id, s in lot_sum.items():
        tot = totals.get(row_id)
        if tot is None or close(s, tot):
            continue
        if close(lkr_sum[row_id], tot):
            add("WARN", "award total uses the portal's LKR column (explained)",
                f"{row_id}: our value {s:,.2f}, list {tot:,.2f}")
        else:
            add("WARN", "lot values do not add up to award total (unexplained)",
                f"{row_id}: lots {s:,.2f} / LKR column {lkr_sum[row_id]:,.2f} vs list {tot:,.2f}")

    # ---- bids --------------------------------------------------------------
    for st in (r.get("bids") or {}).get("statistics", []):
        v = st.get("value")
        if not isinstance(v, int) or v < 1:
            add("ERROR", "bid count invalid", f"{st.get('id')}: {v}")

    # ---- unit price consistency -------------------------------------------
    up, status = q.get("unit_price_lkr"), q.get("unit_price_status")
    if status == "single_item_single_award" and not up:
        add("ERROR", "unit price status says reliable but no unit price")
    if status != "single_item_single_award" and up:
        add("ERROR", "unit price present for an unreliable status", status)


def main():
    records = [json.loads(line) for line in JSONL.open(encoding="utf-8") if line.strip()]
    totals = award_row_totals()
    problems = []

    refs = Counter(r.get("ocid") for r in records)
    for ocid, n in refs.items():
        if n > 1:
            problems.append({"ref_no": ocid, "severity": "ERROR", "check": "duplicate ocid", "detail": f"x{n}"})

    award_ids = Counter(a.get("id") for r in records for a in r.get("awards", []))
    for aid, n in award_ids.items():
        if n > 1:
            problems.append({"ref_no": aid, "severity": "ERROR", "check": "duplicate award id", "detail": f"x{n}"})

    for r in records:
        check(r, totals, problems)

    problems.sort(key=lambda p: (p["severity"] != "ERROR", p["check"], p["ref_no"]))
    with REPORT.open("w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=["ref_no", "severity", "check", "detail"])
        w.writeheader()
        w.writerows(problems)

    # ---- summary ------------------------------------------------------------
    print("========== OCDS VALIDATION ==========")
    print(f"Records checked: {len(records)} | awards: {sum(award_ids.values())} "
          f"(unique ids: {len(award_ids)}) | items: {sum(len(r['tender'].get('items', [])) for r in records)}")
    bad = {p["ref_no"] for p in problems if p["severity"] == "ERROR"}
    warned = {p["ref_no"] for p in problems if p["severity"] == "WARN"} - bad
    print(f"Records with ERRORS:      {len(bad)}")
    print(f"Records with only WARNS:  {len(warned)}")
    print(f"Clean records:            {len(records) - len(bad) - len(warned)}")

    print("\nProblems by type (number of records affected):")
    kinds = defaultdict(set)
    for p in problems:
        kinds[(p["severity"], p["check"])].add(p["ref_no"])
    for (sev, name), rs in sorted(kinds.items(), key=lambda kv: (kv[0][0] != "ERROR", -len(kv[1]))):
        print(f"  {sev:5s} {len(rs):4d}  {name}")

    def pct(fn):
        return f"{100 * sum(1 for r in records if fn(r)) / len(records):5.1f}%"

    print("\nField completeness (share of records that have it):")
    print(f"  buyer name           {pct(lambda r: (r.get('buyer') or {}).get('name'))}")
    print(f"  tender start + end   {pct(lambda r: all((r['tender'].get('tenderPeriod') or {}).get(k) for k in ('startDate', 'endDate')))}")
    print(f"  all items have CPV   {pct(lambda r: all((i.get('classification') or {}).get('id') for i in r['tender'].get('items', [])))}")
    print(f"  all items have qty   {pct(lambda r: all(i.get('quantity') for i in r['tender'].get('items', [])))}")
    print(f"  bid counts           {pct(lambda r: (r.get('bids') or {}).get('statistics'))}")
    print(f"  numberOfTenderers    {pct(lambda r: r['tender'].get('numberOfTenderers'))}")
    print(f"  total award value    {pct(lambda r: r['quality'].get('total_award_value_lkr'))}")
    print(f"  reliable unit price  {pct(lambda r: r['quality'].get('unit_price_lkr'))}")
    print(f"\nDetails: {REPORT.name}")


if __name__ == "__main__":
    main()
