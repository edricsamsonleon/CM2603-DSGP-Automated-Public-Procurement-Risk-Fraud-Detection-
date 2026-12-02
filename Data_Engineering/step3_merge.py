"""
Stage 3: merge award data + notice data + PDF extraction into OCDS-style JSON.

Inputs (all already in your project folder):
  stage1_awards.json, stage1_awards_batch2.json      -> awards (suppliers, values, bids, lots)
  data/contracts/<ref>/<ref>_data.json               -> notice details scraped from the portal
  data/contracts/<ref>/<ref>_pdf_data_v4.json        -> PDF extraction (items, dates, data sheet)

Outputs:
  data/ocds/<ref>.json        one OCDS-style compiled release per procurement
  data/ocds_all.jsonl         all releases, one per line (the format Cardinal reads)
  merge_report.csv            one row per award reference, merged or not, with quality flags

Run:  python step3_merge.py

Nothing in data/contracts is modified.

Notes on the OCDS structure
  * ocid prefix 'ocds-promise-lk-' is a placeholder, not a registered OCDS prefix.
  * Standard OCDS fields are used wherever they exist (parties, buyer, tender, bids,
    awards). Project-specific fields live under 'promise' (raw extras) and
    'quality' (flags for cleaning / modelling), so nothing is lost.
  * Unit price is only calculated when it can be justified; see unit_price_basis.
"""

import csv
import json
import re
from collections import defaultdict
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent
CONTRACTS = ROOT / "data" / "contracts"
# The original stage1_awards.json is replaced by its verified re-collection (96/96 matched).
AWARD_FILES = [ROOT / "stage1_awards_recollected.json", ROOT / "stage1_awards_batch2.json"]

# OCDS procurementMethod is left out on purpose: every record is "Invitation for
# Quotations / Shopping", and whether that is OCDS "open" or "limited" is a judgment
# call. The exact PROMISe wording is kept in tender.procurementMethodDetails.
# To set it, add a mapping here, e.g. {"Invitation for Quotations / Shopping": "open"}.
METHOD_MAP = {}
OUT_DIR = ROOT / "data" / "ocds"
JSONL_FILE = ROOT / "data" / "ocds_all.jsonl"
REPORT_FILE = ROOT / "merge_report.csv"

OCID_PREFIX = "ocds-promise-lk-"
SL_OFFSET = "+05:30"


# --------------------------------------------------------------------------- #
# Small helpers
# --------------------------------------------------------------------------- #
def safe_name(ref):
    return re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", ref).rstrip(" .")


def compact(s):
    return " ".join(str(s or "").split()).strip()


def norm(s):
    return re.sub(r"[^A-Z0-9]", "", str(s or "").upper())


def slug(s):
    return re.sub(r"[^A-Z0-9]+", "-", str(s or "").upper()).strip("-")[:60] or "UNKNOWN"


def to_float(s):
    """'49,900.00' -> 49900.0 ; '*', '', None -> None"""
    s = compact(s).replace(",", "")
    try:
        return float(s) if re.fullmatch(r"-?\d+(?:\.\d+)?", s) else None
    except ValueError:
        return None


def to_int(s):
    f = to_float(s)
    return int(f) if f is not None and f == int(f) else None


def iso(s):
    """Return an ISO 8601 date-time with the Sri Lanka offset, or None."""
    s = compact(s)
    if not s:
        return None
    if "T" in s:
        return s
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try:
            return datetime.strptime(s, fmt).isoformat() + SL_OFFSET
        except ValueError:
            pass
    return None


def days_between(a, b):
    try:
        da, db = datetime.fromisoformat(a), datetime.fromisoformat(b)
        return round((db - da).total_seconds() / 86400, 3)
    except (TypeError, ValueError):
        return None


def method_code(details):
    return METHOD_MAP.get(compact(details))


def category_code(t):
    t = (t or "").strip().lower()
    return {"goods": "goods", "works": "works", "services": "services",
            "consultancy": "services", "consulting services": "services"}.get(t)


def read_json(path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


# --------------------------------------------------------------------------- #
# Awards
# --------------------------------------------------------------------------- #
def load_award_rows():
    by_ref, seen_ids = defaultdict(list), set()
    for f in AWARD_FILES:
        if not f.exists():
            raise FileNotFoundError(f"Award file missing: {f.name}")
        for row in json.loads(f.read_text(encoding="utf-8")):
            ref = str(row.get("ref_no", "")).strip()
            aid = row.get("award_id")
            if aid and aid in seen_ids:      # same award in both files
                continue
            if aid:
                seen_ids.add(aid)
            if ref:
                row["_source_file"] = f.name
                by_ref[ref].append(row)
    return by_ref


def choose_value(currency, orig, lkr, quantities=()):
    """PROMISe shows two value columns per lot: 'Contract Value (excluding taxes)' and
    'Contract Value in LKR (excluding taxes)'. For LKR contracts they should be equal.
    The LKR column is the official figure (it is what the award list shows); the other
    column sometimes holds a unit price, a rounded estimate, or a VAT-inclusive amount.
    Returns (value_to_use, flag):
      * equal (within 1 rupee)                  -> value, None
      * LKR column = other x 1.18               -> other column (VAT removed), 'vat_added_suspected'
      * LKR column = other x an item quantity   -> LKR column, 'unit_price_in_value_column' (reliable)
      * any other difference                    -> LKR column, 'value_columns_disagree' (uncertain)
      * foreign currency                        -> LKR column
    """
    # PROMISe shows 0.00 for some awards: treat that as "no value given", not a price of zero
    orig = orig if orig else None
    lkr = lkr if lkr else None
    if currency and currency.upper() != "LKR":
        return (lkr if lkr is not None else orig), None
    if orig is None:
        return lkr, None
    if lkr is None or abs(lkr - orig) <= 1.0:
        return orig, None
    if orig and abs(lkr / orig - 1.18) < 0.002:
        return orig, "vat_added_suspected"
    if any(q and q > 1 and abs(orig * q - lkr) <= max(1.0, 0.005 * lkr) for q in quantities):
        return lkr, "unit_price_in_value_column"
    return lkr, "value_columns_disagree"


def build_awards(ref, rows, quantities=()):
    """One OCDS award per lot (or per award row when it has no lots)."""
    awards, seen, warnings = [], set(), []
    for i, row in enumerate(rows, 1):
        base_id = row.get("award_id") or f"{ref}-A{i}"
        w = row.get("warning", "")
        if w and not w.startswith("multiple_lots"):
            warnings.append(f"{base_id}: {w}")

        lots = row.get("lots") or []
        entries = []
        if lots:
            for lot in lots:
                lot_no = compact(lot.get("Package / Lot No."))
                currency = compact(lot.get("Currency")) or None
                orig = to_float(lot.get("Contract Value (excluding taxes)"))
                lkr = to_float(lot.get("Contract Value in LKR (excluding taxes)"))
                bids = to_int(lot.get("Total Number of Bids Received"))

                # Some popups have a hidden "Beneficial Owners" sub-row under each supplier.
                # The scraper read those (and their pieces) as lots. A real lot always has a
                # bid count or a value; a sub-row has neither.
                row_text = " ".join(compact(v) for v in lot.values())
                if bids is None and orig is None and lkr is None:
                    m = re.search(r"Full Name\s+(.+?)\s+Nationality\s+.+?\s+Ownership\s*/\s*Control\s*%\s*([\d.]+)\s*%",
                                  row_text)
                    if m and entries:
                        # keep the owner's name and share (nationality is deliberately not stored)
                        entries[-1].setdefault("beneficial_owners", []).append(
                            {"name": m.group(1), "ownership_percent": to_float(m.group(2))})
                    warnings.append(f"{base_id}: dropped popup sub-row that is not a lot "
                                    f"({'beneficial owner' if 'Beneficial Owners' in row_text else 'fragment'})")
                    continue

                value, flag = choose_value(currency, orig, lkr, quantities)
                entries.append({
                    # position within the award = always unique; the lot label is kept in lot_no
                    "id": f"{base_id}-{len(entries) + 1:02d}",
                    "lot_no": lot_no,
                    "supplier": compact(lot.get("Successful Bidder - Name")) or compact(row.get("supplier")),
                    "supplier_reg": compact(lot.get("Successful Bidder - Reg No")) or compact(row.get("supplier_reg_no")),
                    "value": value,
                    "value_flag": flag,
                    "lkr_column_value": lkr,
                    "original_currency": currency,
                    "original_value": orig,
                    "value_formula": compact(lot.get("Contract Value Formula")) or None,
                    "bids": bids,
                    "date": compact(lot.get("Date of Award")) or compact(row.get("date")),
                    "local_agent": compact(lot.get("Local Agent - Name")) or None,
                    "remarks": compact(lot.get("Remarks")) or None,
                })
        else:
            entries.append({
                "id": base_id, "lot_no": "",
                "supplier": compact(row.get("supplier")),
                "supplier_reg": compact(row.get("supplier_reg_no")),
                "value": to_float(row.get("value")) or None,   # 0.00 -> missing
                "value_flag": None,
                "lkr_column_value": None,
                "original_currency": compact(row.get("currency")) or None,
                "original_value": None, "value_formula": None,
                "bids": to_int(row.get("total_bids")),
                "date": compact(row.get("date")),
                "local_agent": None, "remarks": None,
            })

        for e in entries:
            key = (e["lot_no"].lstrip("0"), norm(e["supplier"]), e["value"])
            if key in seen:
                continue
            seen.add(key)
            e["award_row_id"] = base_id
            e["contract_file_no"] = compact(row.get("contract_file_no")) or None
            awards.append(e)
    return awards, warnings


def supplier_party_id(name, reg):
    return f"LK-PROMISE-SUP-{slug(reg)}" if reg else f"LK-PROMISE-SUP-{slug(name)}"


def lot_id(lot_no):
    n = to_int(lot_no)
    return f"lot-{n}" if n is not None else None


# --------------------------------------------------------------------------- #
# Unit price
# --------------------------------------------------------------------------- #
def assign_unit_prices(awards, items):
    """Unit price is calculated ONLY when it is unambiguous: the tender has exactly one
    item and exactly one award, so award value / item quantity is the price per unit.
    Lots are never assumed to correspond to items (a single lot usually covers the
    whole package). Returns (status, procurement-level unit price or None)."""
    for a in awards:
        a["unit_price"], a["unit_price_basis"] = None, None
    if not awards:
        return "no_awards", None
    if not items:
        return "no_items", None
    if any(a["value"] is None for a in awards):
        return "award_value_missing", None
    if any(a.get("value_flag") == "value_columns_disagree" for a in awards):
        return "award_value_uncertain", None
    if len(items) > 1:
        return "multi_item_no_unit_price", None
    qty = items[0].get("quantity")
    if not qty:
        return "quantity_missing", None
    if len(awards) > 1:
        # one item split between suppliers: we do not know each supplier's quantity
        return "single_item_split_awards_no_unit_price", None
    price = round(awards[0]["value"] / qty, 4)
    awards[0]["unit_price"] = price
    awards[0]["unit_price_basis"] = "single_item_single_award"
    return "single_item_single_award", price


# --------------------------------------------------------------------------- #
# Build one release
# --------------------------------------------------------------------------- #
def build_release(ref, award_rows):
    folder = CONTRACTS / safe_name(ref)
    pdf_data = read_json(folder / f"{safe_name(ref)}_pdf_data_v4.json")
    notice = read_json(folder / f"{safe_name(ref)}_data.json") or {}
    if pdf_data is None:
        return None, "no_pdf_extraction"

    p = pdf_data.get("primary_details", {})
    ds = pdf_data.get("data_sheet", {})
    ps = pdf_data.get("price_schedule", {})
    items = pdf_data.get("items", [])
    nf = notice.get("notice_fields", {}) if isinstance(notice.get("notice_fields"), dict) else {}
    cpv_desc = {k: v for k, v in nf.items() if re.fullmatch(r"\d{8}-\d", k)}

    # ---- buyer -----------------------------------------------------------
    buyer_name = p.get("buyer") or compact(award_rows[0].get("buyer"))
    buyer_reg = next((compact(r.get("buyer_reg_no")) for r in award_rows if r.get("buyer_reg_no")), "")
    buyer_id = f"LK-PROMISE-{slug(buyer_reg)}" if buyer_reg else f"LK-PROMISE-BUYER-{slug(buyer_name)}"
    parties = {buyer_id: {"id": buyer_id, "name": buyer_name,
                          "roles": ["buyer", "procuringEntity"],
                          **({"identifier": {"scheme": "LK-PROMISE", "id": buyer_reg}} if buyer_reg else {})}}

    # ---- awards ------------------------------------------------------------
    awards_raw, award_warnings = build_awards(
        ref, award_rows, [it.get("quantity") for it in items if it.get("quantity")])
    unit_status, unit_price = assign_unit_prices(awards_raw, items)

    awards, stats, lot_ids = [], [], set()
    for a in awards_raw:
        pid = supplier_party_id(a["supplier"], a["supplier_reg"])
        party = parties.setdefault(pid, {"id": pid, "name": a["supplier"], "roles": []})
        if "supplier" not in party["roles"]:
            party["roles"].append("supplier")
        if a["supplier_reg"]:
            party["identifier"] = {"scheme": "LK-PROMISE", "id": a["supplier_reg"]}
        lid = lot_id(a["lot_no"])
        if lid:
            lot_ids.add(lid)
        award = {
            "id": a["id"],
            "status": "active",
            "date": iso(a["date"]),
            "suppliers": [{"id": pid, "name": a["supplier"]}],
            "value": {"amount": a["value"], "currency": "LKR"} if a["value"] is not None else None,
            "promise": {
                "award_row_id": a["award_row_id"],
                "contract_file_no": a["contract_file_no"],
                "lot_no": a["lot_no"] or None,
                "original_currency": a["original_currency"],
                "original_value": a["original_value"],
                "lkr_column_value": a["lkr_column_value"],
                "value_flag": a["value_flag"],
                "value_formula": a["value_formula"],
                "local_agent": a["local_agent"],
                "remarks": a["remarks"],
                "beneficial_owners": a.get("beneficial_owners"),
                "unit_price": a["unit_price"],
                "unit_price_basis": a["unit_price_basis"],
            },
        }
        if lid:
            award["relatedLots"] = [lid]
        awards.append(award)
        if a["bids"] is not None:
            stat = {"id": f"{a['id']}-bids", "measure": "bids", "value": a["bids"]}
            if lid:
                stat["relatedLot"] = lid
            stats.append(stat)

    # numberOfTenderers only when every lot reports the same bid count; otherwise the
    # true number of distinct tenderers is unknown (per-lot counts stay in bids.statistics)
    bid_counts = [a["bids"] for a in awards_raw if a["bids"] is not None]
    bid_counts_differ = len(set(bid_counts)) > 1
    n_tenderers = bid_counts[0] if bid_counts and not bid_counts_differ else None

    # ---- tender ------------------------------------------------------------
    ocds_items = []
    for it in items:
        cpv = it.get("cpv_code")
        ocds_items.append({
            "id": str(it.get("item_no")),
            "description": it.get("item_name"),
            **({"classification": {"scheme": "CPV", "id": cpv,
                                   **({"description": cpv_desc[cpv]} if cpv in cpv_desc else {})}}
               if cpv else {}),
            "quantity": it.get("quantity"),
            "unit": {"name": it.get("unit")} if it.get("unit") else None,
            "promise": {
                "brand": it.get("brand"),
                "warranty_text": it.get("warranty_text"),
                "warranty_months": it.get("warranty_months"),
                "delivery_days_from_acceptance": it.get("delivery_days_from_acceptance"),
                "delivery_location": it.get("delivery_location"),
                "allow_partial_quantities": it.get("allow_partial_quantities"),
                "manufacturer_authorization": it.get("manufacturer_authorization"),
                "specifications": it.get("specifications", []),
            },
        })

    start, end = p.get("submission_start"), p.get("closing_date")
    tender = {
        "id": ref,
        "title": p.get("title"),
        "description": p.get("description"),
        # every record comes from the PROMISe award list; "complete" only when an award exists
        "status": "complete" if awards else None,
        "procuringEntity": {"id": buyer_id, "name": buyer_name},
        "procurementMethod": method_code(p.get("procurement_method")),
        "procurementMethodDetails": p.get("procurement_method"),
        "mainProcurementCategory": category_code(p.get("procurement_type")),
        "submissionMethod": ["electronicSubmission"],
        "tenderPeriod": {"startDate": start, "endDate": end},
        "items": ocds_items,
        "numberOfTenderers": n_tenderers,
    }
    tender = {k: v for k, v in tender.items() if v not in (None, [], {})}
    if lot_ids:
        tender["lots"] = [{"id": l, "title": f"Lot {l.split('-')[1]}"} for l in sorted(lot_ids, key=lambda x: int(x.split("-")[1]))]

    release = {
        "ocid": OCID_PREFIX + ref,
        "id": f"{ref}-compiled",
        "date": datetime.now().replace(microsecond=0).isoformat() + SL_OFFSET,
        "tag": ["compiled"],
        "initiationType": "tender",
        "language": "en",
        "parties": list(parties.values()),
        "buyer": {"id": buyer_id, "name": buyer_name},
        "tender": tender,
        "bids": {"statistics": stats} if stats else None,
        "awards": awards,
        "promise": {
            "quotation_no": p.get("quotation_no"),
            "funding": p.get("funding"),
            "opening_date": p.get("opening_date"),
            "invitation_time": p.get("invitation_time"),
            "validity_days": ds.get("validity_days"),
            "validity_until": ds.get("validity_until"),
            "must_quote_full_quantity_per_item": ds.get("must_quote_full_quantity_per_item"),
            "annexure_1_requirements": ds.get("annexure_1_requirements", []),
            "currency": ps.get("currency"),
            "vat_rate_percent": ps.get("vat_rate_percent"),
            "data_sheet_clauses": ds.get("clauses", {}),
        },
        "quality": {
            "pdf_needs_review": bool(pdf_data.get("needs_review")),
            "pdf_warnings": pdf_data.get("warnings", []),
            "award_warnings": award_warnings,
            "notice_json_format": "notice" if nf else "award_style",
            "item_count": len(items),
            "award_count": len(awards),
            "unit_price_status": unit_status,
            "unit_price_lkr": unit_price,
            "bid_counts_differ_between_lots": bid_counts_differ,
            "awards_vat_added_suspected": sum(a["value_flag"] == "vat_added_suspected" for a in awards_raw),
            "awards_value_columns_disagree": sum(a["value_flag"] == "value_columns_disagree" for a in awards_raw),
            "awards_unit_price_in_value_column": sum(a["value_flag"] == "unit_price_in_value_column"
                                                     for a in awards_raw),
            "award_source": sorted({r.get("_source_file") for r in award_rows}),
            "bidding_window_days": days_between(start, end),
            "total_award_value_lkr": (round(sum(a["value"] for a in awards_raw), 2)
                                      if awards_raw and all(a["value"] is not None for a in awards_raw)
                                      else None),
        },
    }
    # drop empty top-level values (OCDS prefers absent over null)
    release = {k: v for k, v in release.items() if v not in (None, [], {})}
    return release, "merged"


# --------------------------------------------------------------------------- #
# Main
# --------------------------------------------------------------------------- #
def main():
    by_ref = load_award_rows()
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    report, releases = [], []
    for ref in sorted(by_ref):
        try:
            release, status = build_release(ref, by_ref[ref])
        except Exception as exc:          # keep going; record it
            release, status = None, f"error: {type(exc).__name__}: {exc}"
        row = {"ref_no": ref, "status": status, "award_rows": len(by_ref[ref])}
        if release:
            q = release["quality"]
            (OUT_DIR / f"{safe_name(ref)}.json").write_text(
                json.dumps(release, ensure_ascii=False, indent=2), encoding="utf-8")
            releases.append(release)
            row.update({
                "buyer": release["buyer"]["name"],
                "items": q["item_count"],
                "awards": q["award_count"],
                "number_of_tenderers": release["tender"].get("numberOfTenderers"),
                "total_award_value_lkr": q["total_award_value_lkr"],
                "bidding_window_days": q["bidding_window_days"],
                "unit_price_status": q["unit_price_status"],
                "unit_price_lkr": q["unit_price_lkr"],
                "bid_counts_differ": q["bid_counts_differ_between_lots"],
                "vat_added_suspected": q["awards_vat_added_suspected"],
                "value_columns_disagree": q["awards_value_columns_disagree"],
                "unit_price_in_value_column": q["awards_unit_price_in_value_column"],
                "pdf_needs_review": q["pdf_needs_review"],
                "award_warnings": " | ".join(q["award_warnings"]),
            })
        report.append(row)

    with JSONL_FILE.open("w", encoding="utf-8") as f:
        for r in releases:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")

    fields = ["ref_no", "status", "award_rows", "buyer", "items", "awards", "number_of_tenderers",
              "total_award_value_lkr", "bidding_window_days", "unit_price_status",
              "unit_price_lkr", "bid_counts_differ", "vat_added_suspected", "value_columns_disagree",
              "unit_price_in_value_column",
              "pdf_needs_review", "award_warnings"]
    with REPORT_FILE.open("w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows(report)

    # ---- summary ----------------------------------------------------------
    def count(key, rows):
        out = defaultdict(int)
        for r in rows:
            out[r.get(key)] += 1
        return dict(sorted(out.items(), key=lambda kv: -kv[1]))

    merged = [r for r in report if r["status"] == "merged"]
    print("========== MERGE RESULTS ==========")
    print(f"Award references:       {len(report)}")
    print(f"Merged into OCDS:       {len(merged)}")
    print(f"Not merged (by reason): {count('status', [r for r in report if r['status'] != 'merged'])}")
    print(f"Unit price status:      {count('unit_price_status', merged)}")
    print(f"PDF needs review:       {sum(1 for r in merged if r['pdf_needs_review'])}")
    print(f"Bid counts differ:      {sum(1 for r in merged if r['bid_counts_differ'])} "
          f"(numberOfTenderers left empty)")
    print(f"Lots with VAT added:    {sum(r['vat_added_suspected'] for r in merged)} "
          f"(excluding-tax value used)")
    print(f"Lots with a unit price typed in the value column: "
          f"{sum(r['unit_price_in_value_column'] for r in merged)} (official LKR total used)")
    print(f"Lots with values that disagree: {sum(r['value_columns_disagree'] for r in merged)} "
          f"(official LKR total used, flagged, no unit price)")
    print(f"\nWrote {len(releases)} files to {OUT_DIR}")
    print(f"Wrote {JSONL_FILE}")
    print(f"Wrote {REPORT_FILE}")


if __name__ == "__main__":
    main()
