"""
Stage 4: clean the merged OCDS data into three flat tables for EDA and modelling.

Reads:   data/ocds_all.jsonl
Writes:  data/clean/procurements.csv   one row per procurement (621)
         data/clean/items.csv          one row per tender item
         data/clean/awards.csv         one row per award lot
         data/clean/unit_mapping.csv   every raw unit spelling -> standard unit (for checking)

What "cleaning" means here
  * numbers are real numbers, dates are ISO 8601, text has no stray spaces / HTML entities
  * units: 58 spellings -> a small standard set (EACH, SET, KG, M, FT, L, ...)
  * buyer_org: the top-level organisation ("Sri Lanka Army - XYZ Workshop" -> SRI LANKA ARMY)
  * supplier_key: registration number if known, else the normalised name
  * brand: "Genuine" (= original manufacturer parts) is kept apart from a named brand
  * every quality flag from the merge/validation is carried over as a column, so you can
    filter instead of deleting. NO rows are removed.

Run:  python step4_clean.py      (nothing in data/ocds or data/contracts is changed)
"""

import csv
import html
import json
import re
from collections import Counter
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent
JSONL = ROOT / "data" / "ocds_all.jsonl"
OUT = ROOT / "data" / "clean"

# --------------------------------------------------------------------------- #
# Standard units. Key = raw unit lower-cased with dots/spaces removed.
# --------------------------------------------------------------------------- #
UNIT_MAP = {
    # counted pieces
    "number": "EACH", "numbers": "EACH", "no": "EACH", "nos": "EACH", "unit": "EACH",
    "units": "EACH", "each": "EACH", "ea": "EACH", "pcs": "EACH", "piece": "EACH",
    "pieces": "EACH", "computer": "EACH", "printer": "EACH",
    "set": "SET", "sets": "SET", "kit": "KIT", "pair": "PAIR", "pairs": "PAIR",
    "lot": "LOT",
    # packaging
    "pack": "PACK", "packet": "PACK", "pkt": "PACK", "packets": "PACK",
    "bottle": "BOTTLE", "bo": "BOTTLE",   # BO: liquid chemicals, checked
    "cl": "COIL", "coil": "COIL",           # CL: 220 m rope coils, checked
    "bucket": "BUCKET", "can": "CAN", "cylinder": "CYLINDER",
    "roll": "ROLL", "vial": "VIAL", "doses": "DOSE", "dose": "DOSE",
    # weight
    "kg": "KG", "kgs": "KG", "kilogram": "KG", "kilograms": "KG", "gram": "G", "g": "G",
    "mt": "TONNE", "tonne": "TONNE", "ton": "TONNE",
    # length
    "m": "M", "mtr": "M", "mtrs": "M", "meter": "M", "meters": "M", "metre": "M", "metres": "M",
    "feet": "FT", "ft": "FT", "fet": "FT", "lft": "FT",
    "length": "LENGTH",
    # volume / area
    "l": "L", "ltr": "L", "liter": "L", "litre": "L", "liters": "L", "litres": "L",
    "sqft": "SQFT", "ft2": "SQFT",
}
UNIT_CLASS = {
    "EACH": "count", "SET": "count", "KIT": "count", "PAIR": "count", "LOT": "count",
    "PACK": "package", "BOTTLE": "package", "BUCKET": "package", "CAN": "package",
    "CYLINDER": "package", "ROLL": "package", "COIL": "package", "VIAL": "package", "DOSE": "package",
    "KG": "weight", "G": "weight", "TONNE": "weight",
    "M": "length", "FT": "length", "LENGTH": "length",
    "L": "volume", "SQFT": "area",
}

# "brand" values that do not name a brand
GENERIC_BRAND = re.compile(
    r"^(genuine|oem|original|any|any brand|n/?a|nil|none|-+|standard|equivalent|"
    r"genuine or equivalent|reputed brand|good quality|local|imported|"
    r"according to (the )?sample|as per (the )?sample|as per specification)\.?$", re.I)

COMPANY_SUFFIX = re.compile(
    r"\b(PVT|PRIVATE|LTD|LIMITED|PLC|CO|COMPANY|AND|&|THE|M/S|MS)\b", re.I)


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #
def text(s):
    return " ".join(html.unescape(str(s)).split()).strip() if s not in (None, "") else ""


def unit_std(raw):
    key = re.sub(r"[\s.]", "", (raw or "").lower())
    if not key:
        return "", ""
    std = UNIT_MAP.get(key)
    if std is None:
        return raw.strip().upper(), "unmapped"
    return std, UNIT_CLASS[std]


def buyer_org(name):
    first = re.split(r"\s+-\s*|\s*-\s+", text(name), maxsplit=1)[0]
    return first.upper()


def supplier_key(name, reg):
    reg = re.sub(r"[^A-Z0-9]", "", (reg or "").upper())
    if len(reg) >= 3:
        return f"REG:{reg}"
    n = COMPANY_SUFFIX.sub(" ", text(name).upper())
    return "NAME:" + re.sub(r"[^A-Z0-9]", "", n)


def days(a, b):
    try:
        return round((datetime.fromisoformat(b) - datetime.fromisoformat(a)).total_seconds() / 86400, 3)
    except (TypeError, ValueError):
        return ""


def date_only(s):
    return s[:10] if s else ""


def num(x):
    return "" if x is None else x


def write(path, rows, fields):
    with path.open("w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows(rows)


# --------------------------------------------------------------------------- #
# Main
# --------------------------------------------------------------------------- #
def main(jsonl=JSONL, out=OUT):
    """Defaults = the real data. step6_synthetic.py calls this with its own input/output folder."""
    jsonl, out = Path(jsonl), Path(out)
    records = [json.loads(line) for line in jsonl.open(encoding="utf-8") if line.strip()]
    out.mkdir(parents=True, exist_ok=True)

    procs, items, awards = [], [], []
    unit_counts = Counter()

    # Some awards give a supplier's registration number and others leave it blank.
    # If a supplier name has exactly ONE known registration number, use it everywhere.
    name_regs = {}
    for r in records:
        reg_of = {p["id"]: p.get("identifier", {}).get("id") for p in r.get("parties", [])}
        for a in r.get("awards", []):
            sup = (a.get("suppliers") or [{}])[0]
            reg = reg_of.get(sup.get("id"))
            name_regs.setdefault(text(sup.get("name")).upper(), set())
            if reg:
                name_regs[text(sup.get("name")).upper()].add(reg)
    known_reg = {n: next(iter(rs)) for n, rs in name_regs.items() if len(rs) == 1}
    reg_filled = 0

    for r in records:
        t, q, pr = r["tender"], r["quality"], r.get("promise", {})
        ref = t["id"]
        period = t.get("tenderPeriod") or {}
        start, end = period.get("startDate"), period.get("endDate")
        buyer = r.get("buyer", {})
        buyer_reg = next((p.get("identifier", {}).get("id") for p in r.get("parties", [])
                          if p["id"] == buyer.get("id")), "")

        # ---- items ---------------------------------------------------------
        cpvs, brand_named_any = [], False
        for it in t.get("items", []):
            ip = it.get("promise", {})
            raw_unit = (it.get("unit") or {}).get("name") or ""
            std, ucls = unit_std(raw_unit)
            unit_counts[(raw_unit, std, ucls)] += 1
            cpv = (it.get("classification") or {}).get("id", "")
            cpvs.append(cpv)
            brand = text(ip.get("brand"))
            named = bool(brand) and not GENERIC_BRAND.match(brand)
            brand_named_any |= named
            items.append({
                "ref_no": ref,
                "item_no": it.get("id"),
                "item_name": text(it.get("description")),
                "cpv_code": cpv,
                "cpv_division": cpv[:2],
                "cpv_description": text((it.get("classification") or {}).get("description")),
                "quantity": num(it.get("quantity")),
                "unit_raw": raw_unit,
                "unit": std,
                "unit_class": ucls,
                "brand_raw": brand,
                "brand_is_genuine_only": bool(brand) and brand.lower().startswith("genuine") and not named,
                "brand_named": named,
                "warranty_months": num(ip.get("warranty_months")),
                "delivery_days": num(ip.get("delivery_days_from_acceptance")),
                "delivery_location": text(ip.get("delivery_location")),
                "manufacturer_authorization": text(ip.get("manufacturer_authorization")),
                "allow_partial_quantities": text(ip.get("allow_partial_quantities")),
                "spec_rows": len(ip.get("specifications") or []),
                # only for single-item, single-award tenders (see procurements.unit_price_status)
                "unit_price_lkr": num(q.get("unit_price_lkr")) if len(t.get("items", [])) == 1 else "",
            })

        # ---- awards --------------------------------------------------------
        bids = {s["id"].rsplit("-bids", 1)[0]: s["value"] for s in (r.get("bids") or {}).get("statistics", [])}
        sup_keys, award_dates, recalled = set(), [], False
        for a in r.get("awards", []):
            ap = a.get("promise", {})
            sup = (a.get("suppliers") or [{}])[0]
            sreg = next((p.get("identifier", {}).get("id") for p in r.get("parties", [])
                         if p["id"] == sup.get("id")), "")
            if not sreg and known_reg.get(text(sup.get("name")).upper()):
                sreg = known_reg[text(sup.get("name")).upper()]
                reg_filled += 1
            skey = supplier_key(sup.get("name"), sreg)
            sup_keys.add(skey)
            if a.get("date"):
                award_dates.append(a["date"])
            remarks = text(ap.get("remarks"))
            is_recall = bool(re.search(r"recall|cancel", remarks, re.I))
            recalled |= is_recall
            awards.append({
                "ref_no": ref,
                "award_id": a["id"],
                "award_row_id": ap.get("award_row_id"),
                "lot_no": text(ap.get("lot_no")),
                "supplier": text(sup.get("name")),
                "supplier_reg_no": sreg or "",
                "supplier_key": skey,
                "value_lkr": num((a.get("value") or {}).get("amount")),
                "value_flag": ap.get("value_flag") or "",
                "lkr_column_value": num(ap.get("lkr_column_value")),
                "bids_received": num(bids.get(a["id"])),
                "award_date": date_only(a.get("date")),
                "days_close_to_award": days(end, a.get("date")) if a.get("date") else "",
                "unit_price_lkr": num(ap.get("unit_price")),
                "items_recalled_note": is_recall,
                "remarks": remarks,
                "contract_file_no": text(ap.get("contract_file_no")),
            })

        bid_vals = list(bids.values())
        procs.append({
            "ref_no": ref,
            "ocid": r["ocid"],
            "buyer": text(buyer.get("name")),
            "buyer_org": buyer_org(buyer.get("name")),
            "buyer_reg_no": buyer_reg or "",
            "title": text(t.get("title")),
            "procurement_method": text(t.get("procurementMethodDetails")),
            "category": t.get("mainProcurementCategory", ""),
            "quotation_no": text(pr.get("quotation_no")),
            "funding": text(pr.get("funding")),
            "tender_start": start or "",
            "tender_end": end or "",
            "bidding_window_days": num(q.get("bidding_window_days")),
            "validity_days": num(pr.get("validity_days")),
            "vat_rate_percent": num(pr.get("vat_rate_percent")),
            "n_items": len(t.get("items", [])),
            "n_cpv_codes": len(set(cpvs)),
            "main_cpv_division": Counter(c[:2] for c in cpvs).most_common(1)[0][0] if cpvs else "",
            "any_item_brand_named": brand_named_any,
            "n_awards": len(r.get("awards", [])),
            "n_suppliers": len(sup_keys),
            "number_of_tenderers": num(t.get("numberOfTenderers")),
            "min_bids": min(bid_vals) if bid_vals else "",
            "max_bids": max(bid_vals) if bid_vals else "",
            "single_bid_any_lot": bool(bid_vals) and min(bid_vals) == 1,
            "total_award_value_lkr": num(q.get("total_award_value_lkr")),
            "first_award_date": date_only(min(award_dates)) if award_dates else "",
            "days_close_to_award": days(end, min(award_dates)) if award_dates else "",
            "unit_price_lkr": num(q.get("unit_price_lkr")),
            "unit_price_status": q.get("unit_price_status", ""),
            # quality flags (filter on these; nothing was deleted)
            "flag_pdf_needs_review": q.get("pdf_needs_review", False),
            "flag_vat_added_lots": q.get("awards_vat_added_suspected", 0),
            "flag_value_disagree_lots": q.get("awards_value_columns_disagree", 0),
            "flag_unit_price_typed_as_value_lots": q.get("awards_unit_price_in_value_column", 0),
            "flag_bid_counts_differ": q.get("bid_counts_differ_between_lots", False),
            "flag_items_recalled": recalled,
            "flag_award_value_missing": q.get("unit_price_status") == "award_value_missing",
            "award_source": "|".join(q.get("award_source", [])),
        })

    write(out / "procurements.csv", procs, list(procs[0]))
    write(out / "items.csv", items, list(items[0]))
    write(out / "awards.csv", awards, list(awards[0]))
    write(out / "unit_mapping.csv",
          [{"unit_raw": k[0], "unit": k[1], "unit_class": k[2], "items": n}
           for k, n in unit_counts.most_common()],
          ["unit_raw", "unit", "unit_class", "items"])

    # ---- summary ----------------------------------------------------------
    unmapped = sorted({k[0] for k in unit_counts if k[2] == "unmapped"})
    std_units = Counter()
    for (raw, std, _), n in unit_counts.items():
        std_units[std or "(missing)"] += n
    print("========== CLEAN RESULTS ==========")
    print(f"procurements.csv: {len(procs)} rows")
    print(f"items.csv:        {len(items)} rows")
    print(f"awards.csv:       {len(awards)} rows")
    print(f"\nUnits: {len(unit_counts)} raw spellings -> {len(std_units)} standard units")
    print("  " + ", ".join(f"{u} {n}" for u, n in std_units.most_common()))
    print(f"  unmapped (kept as written, check them): {unmapped or 'none'}")
    print(f"\nBuyer organisations: {len({p['buyer_org'] for p in procs})} "
          f"(from {len({p['buyer'] for p in procs})} buyer names)")
    print(f"Distinct suppliers:  {len({a['supplier_key'] for a in awards})} "
          f"(from {len({a['supplier'] for a in awards})} supplier spellings; "
          f"{reg_filled} missing registration numbers filled from the same supplier's other awards)")
    regs_per_name = Counter(len(v) for v in name_regs.values())
    if any(k > 1 for k in regs_per_name):
        print(f"  note: {sum(n for k, n in regs_per_name.items() if k > 1)} supplier names have "
              f"more than one registration number (kept as separate suppliers)")
    print(f"Items with a named brand: {sum(i['brand_named'] for i in items)} | "
          f"'Genuine' only: {sum(i['brand_is_genuine_only'] for i in items)}")
    print(f"Procurements with a single bid on some lot: {sum(p['single_bid_any_lot'] for p in procs)}")
    # ---- check: the CSVs must match the OCDS file exactly --------------------
    exp_items = sum(len(r["tender"].get("items", [])) for r in records)
    exp_awards = sum(len(r.get("awards", [])) for r in records)
    checks = [
        ("procurements = OCDS records", len(procs), len(records)),
        ("items = OCDS items", len(items), exp_items),
        ("awards = OCDS awards", len(awards), exp_awards),
        ("award ids unique", len({a["award_id"] for a in awards}), len(awards)),
        ("procurement ids unique", len({p["ref_no"] for p in procs}), len(procs)),
        ("items/awards without a procurement",
         len(({i["ref_no"] for i in items} | {a["ref_no"] for a in awards}) - {p["ref_no"] for p in procs}),
         0),
    ]
    print("\nConsistency checks:")
    ok = True
    for name, got, want in checks:
        good = got == want
        ok &= good
        print(f"  {'PASS' if good else 'FAIL'}  {name}: {got} vs {want}")
    print("All checks passed." if ok else "SOME CHECKS FAILED - do not use these CSVs yet.")
    print(f"\nWrote to {out}")
    return ok


if __name__ == "__main__":
    main()
