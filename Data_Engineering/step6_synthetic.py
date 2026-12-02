"""
Stage 6: plant known red flags in a COPY of the data, to test the models.

There is no labelled fraud data for Sri Lankan procurement, so we make a test set:
about 5% of procurements get ONE planted anomaly each, and we record exactly what changed.

Reads:   data/ocds_all.jsonl                    (the real data - never changed)
Writes:  data/synthetic/ocds_synthetic.jsonl    copy of all 621 records, some altered, NO labels inside
         data/synthetic/clean/*.csv             the same three tables as data/clean, built from the copy
         data/synthetic/labels.csv              answer sheet: ref_no, is_synthetic, anomaly_type
         data/synthetic/changes_log.csv         every field changed: before -> after

The models get the data WITHOUT labels.csv (like an exam); labels.csv is only used to score them.

Planted anomaly types (red-flag indicators from procurement-integrity practice):
  price_inflation   award value x3-6 on a single-item, single-award procurement (unit price rises too)
  short_window      bidding window cut to 4-20 hours
  single_bidder     every lot's bid count set to 1
  brand_lockout     one item's brand requirement rewritten as "<brand> only, no equivalents accepted"

Rules
  * fixed random seed -> the same test set every run
  * one anomaly per procurement; never planted on a record that already shows ANY red flag
    for real (single bid, window under 3 days, brand lock-out wording) - those stay
    is_synthetic = 0, so every planted record is otherwise clean and scoring is unambiguous
  * price inflation only on records whose value is reliable (no value-quality flags)

Run:  python step6_synthetic.py     (needs step4_clean.py in the same folder)
"""

import copy
import csv
import json
import random
from datetime import datetime, timedelta
from pathlib import Path

import step4_clean

ROOT = Path(__file__).resolve().parent
SOURCE = ROOT / "data" / "ocds_all.jsonl"
OUT = ROOT / "data" / "synthetic"

SEED = 42
PER_TYPE = 8                      # 4 types x 8 = 32 procurements = about 5% of 621

BRANDS = {                        # realistic brands by CPV division, for brand lock-outs
    "34": ["Bosch", "Denso", "TATA Genuine", "KYB"],
    "30": ["HP", "Dell", "Canon", "Lenovo"],
    "31": ["Siemens", "Schneider", "ABB"],
    "33": ["3M", "Johnson & Johnson", "B. Braun"],
}
OTHER_BRANDS = ["Philips", "Makita", "Stanley"]


def bids(r):
    return [s["value"] for s in (r.get("bids") or {}).get("statistics", [])]


def unit_price_ok(r):
    q = r["quality"]
    return (q.get("unit_price_status") == "single_item_single_award" and q.get("unit_price_lkr")
            and not q.get("awards_value_columns_disagree") and not q.get("awards_vat_added_suspected")
            and not q.get("awards_unit_price_in_value_column"))


def has_named_brand(item):
    b = ((item.get("promise") or {}).get("brand") or "").strip()
    return bool(b) and not step4_clean.GENERIC_BRAND.match(b)


def has_real_red_flag(r):
    """A record that already shows ANY red flag for real is never given a planted one,
    so a model that flags a planted record cannot be 'right' because of the real flag."""
    window = r["quality"].get("bidding_window_days")
    return ((bids(r) and min(bids(r)) == 1)
            or (window is not None and window < 3)
            or any(step4_clean.re.search(r"\bonly\b|no equivalent|no alternative",
                                         ((i.get("promise") or {}).get("brand") or ""), step4_clean.re.I)
                   for i in r["tender"].get("items", [])))


ELIGIBLE = {
    "price_inflation": unit_price_ok,
    "short_window": lambda r: (r["quality"].get("bidding_window_days") or 0) >= 3,
    "single_bidder": lambda r: bids(r) and min(bids(r)) > 1,
    "brand_lockout": lambda r: any(not has_named_brand(i) for i in r["tender"].get("items", [])),
}


def plant(r, kind, rng, log):
    ref = r["tender"]["id"]

    def note(field, before, after):
        log.append({"ref_no": ref, "anomaly_type": kind, "field": field,
                    "original_value": before, "new_value": after})

    q, t = r["quality"], r["tender"]
    if kind == "price_inflation":
        factor = round(rng.uniform(3, 6), 2)
        a = r["awards"][0]
        old = a["value"]["amount"]
        a["value"]["amount"] = round(old * factor, 2)
        a["promise"]["unit_price"] = round(a["promise"]["unit_price"] * factor, 4)
        note("awards[0].value.amount", old, a["value"]["amount"])
        note("quality.unit_price_lkr", q["unit_price_lkr"], a["promise"]["unit_price"])
        q["unit_price_lkr"] = a["promise"]["unit_price"]
        q["total_award_value_lkr"] = round(sum((x.get("value") or {}).get("amount") or 0
                                               for x in r["awards"]), 2)
        note("factor", 1, factor)

    elif kind == "short_window":
        hours = rng.randint(4, 20)
        start = datetime.fromisoformat(t["tenderPeriod"]["startDate"])
        old = t["tenderPeriod"]["endDate"]
        t["tenderPeriod"]["endDate"] = (start + timedelta(hours=hours)).isoformat()
        q["bidding_window_days"] = round(hours / 24, 3)
        note("tender.tenderPeriod.endDate", old, t["tenderPeriod"]["endDate"])

    elif kind == "single_bidder":
        for s in r["bids"]["statistics"]:
            note(f"bids.statistics[{s['id']}]", s["value"], 1)
            s["value"] = 1
        note("tender.numberOfTenderers", t.get("numberOfTenderers"), 1)
        t["numberOfTenderers"] = 1

    elif kind == "brand_lockout":
        item = rng.choice([i for i in t["items"] if not has_named_brand(i)])
        div = ((item.get("classification") or {}).get("id") or "")[:2]
        brand = rng.choice(BRANDS.get(div, OTHER_BRANDS))
        p = item.setdefault("promise", {})
        old = p.get("brand")
        p["brand"] = f"{brand} only, no equivalents accepted"
        p.setdefault("specifications", []).append(
            {"component": "Brand", "required_specification": f"Must be {brand} brand only. No alternatives accepted.",
             "mandatory": True})
        note(f"tender.items[{item.get('id')}].brand", old, p["brand"])


def main():
    records = [json.loads(line) for line in SOURCE.open(encoding="utf-8") if line.strip()]
    rng = random.Random(SEED)
    synth = [copy.deepcopy(r) for r in records]
    by_ref = {r["tender"]["id"]: r for r in synth}

    chosen, log = {}, []
    for kind, ok in ELIGIBLE.items():
        pool = sorted(ref for ref, r in by_ref.items()
                      if ref not in chosen and not has_real_red_flag(r) and ok(r))
        pick = rng.sample(pool, min(PER_TYPE, len(pool)))
        for ref in pick:
            chosen[ref] = kind
            plant(by_ref[ref], kind, rng, log)
        print(f"{kind:16s} eligible {len(pool):4d} -> planted {len(pick)}")

    OUT.mkdir(parents=True, exist_ok=True)
    with (OUT / "ocds_synthetic.jsonl").open("w", encoding="utf-8") as f:
        for r in synth:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")

    with (OUT / "labels.csv").open("w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["ref_no", "is_synthetic", "anomaly_type"])
        for r in synth:
            ref = r["tender"]["id"]
            w.writerow([ref, int(ref in chosen), chosen.get(ref, "")])

    with (OUT / "changes_log.csv").open("w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=["ref_no", "anomaly_type", "field", "original_value", "new_value"])
        w.writeheader()
        w.writerows(log)

    print("\nBuilding the clean tables from the synthetic copy:")
    ok = step4_clean.main(OUT / "ocds_synthetic.jsonl", OUT / "clean")

    # ---- self-check: the real data is untouched, and only chosen records differ ----
    real_again = [json.loads(line) for line in SOURCE.open(encoding="utf-8") if line.strip()]
    changed = {r["tender"]["id"] for r, s in zip(real_again, synth) if r != s}
    print("\n========== SYNTHETIC RESULTS ==========")
    print(f"Procurements: {len(synth)} | planted anomalies: {len(chosen)} "
          f"({len(chosen) / len(synth):.1%}) | fields changed: {len(log)}")
    print(f"Real data unchanged:               {'PASS' if real_again == records else 'FAIL'}")
    print(f"Only labelled records differ:      {'PASS' if changed == set(chosen) else 'FAIL'}")
    print(f"Synthetic clean tables consistent: {'PASS' if ok else 'FAIL'}")
    print(f"\nWrote to {OUT}  (keep labels.csv away from the models; use it only to score them)")


if __name__ == "__main__":
    main()
