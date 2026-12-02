"""
Stage 7: build the input files for the models.

Reads:   data/clean/*.csv                (real data)
         data/synthetic/clean/*.csv      (copy with planted anomalies, from step6_synthetic.py)
Writes:  data/model_inputs/
           iforest_features_real.csv        Isolation Forest: one row per procurement, numbers only
           iforest_features_synthetic.csv   same columns, built from the synthetic copy (NO labels)
           feature_dictionary.csv           what every feature means
           pricing_reference.csv            pricing agent: items with a reliable awarded unit price
           pricing_item_names.csv           pricing agent: every distinct item name to price

Cardinal needs nothing new: it reads data/ocds_all.jsonl (real) and
data/synthetic/ocds_synthetic.jsonl (test copy).

Rules
  * reference values (medians, frequencies) are computed from the REAL data only and applied to both
    files, so the synthetic copy is measured on the same scale
  * the Isolation Forest cannot take blanks: a missing value is filled with the real-data median
    and a 0/1 "_missing" column says it was filled
  * ref_no is an ID, not a feature: drop it before training

Run:  python step7_model_inputs.py      Needs: pandas, numpy
"""

import re
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent
REAL = ROOT / "data" / "clean"
SYNTH = ROOT / "data" / "synthetic" / "clean"
OUT = ROOT / "data" / "model_inputs"

LOCKOUT_WORDS = re.compile(r"\bonly\b|no equivalent|no alternative|must be", re.I)

FEATURES = {
    "log_total_value": "log10 of total awarded value (LKR, excl. tax)",
    "value_vs_cpv_median": "log10 value minus the median log10 value of procurements in the same CPV division",
    "log_unit_price_vs_cpv": "log10 unit price minus the CPV-division median (single-item, single-award only)",
    "n_items": "number of tender items",
    "n_awards": "number of award lots",
    "n_suppliers": "number of distinct winning suppliers",
    "min_bids": "lowest bid count over the lots",
    "single_bid": "1 if any lot received a single bid",
    "bidding_window_days": "days between tender opening and closing",
    "days_close_to_award": "days from bid closing to first award",
    "validity_days": "bid validity period in days",
    "brand_named_share": "share of items whose spec names a brand (not just 'Genuine')",
    "brand_lockout_words": "1 if any item's brand text says 'only', 'no equivalent', 'no alternative' or 'must be'",
    "cpv_frequency": "share of procurements in the same main CPV division (rare categories score low)",
    "top_supplier_wins": "most procurements won in the dataset by any winning supplier of this procurement",
}


def load(folder):
    P = pd.read_csv(folder / "procurements.csv", dtype={"ref_no": str, "main_cpv_division": str})
    I = pd.read_csv(folder / "items.csv", dtype={"ref_no": str, "cpv_division": str, "cpv_code": str})
    A = pd.read_csv(folder / "awards.csv", dtype={"ref_no": str})
    P["main_cpv_division"] = P["main_cpv_division"].str.zfill(2)
    return P, I, A


def raw_features(P, I, A):
    f = pd.DataFrame({"ref_no": P["ref_no"]})
    val = P["total_award_value_lkr"].where(P["total_award_value_lkr"] > 0)
    f["log_total_value"] = np.log10(val)
    up = P["unit_price_lkr"].where(P["unit_price_lkr"] > 0)
    f["log_unit_price"] = np.log10(up)
    f["cpv"] = P["main_cpv_division"]
    for c in ["n_items", "n_awards", "n_suppliers", "min_bids", "bidding_window_days",
              "days_close_to_award", "validity_days"]:
        f[c] = pd.to_numeric(P[c], errors="coerce")
    f["single_bid"] = P["single_bid_any_lot"].astype(str).str.lower().eq("true").astype(int)
    I = I.assign(named=I["brand_named"].astype(str).str.lower().eq("true"),
                 lock=I["brand_raw"].fillna("").str.contains(LOCKOUT_WORDS))
    g = I.groupby("ref_no").agg(brand_named_share=("named", "mean"), brand_lockout_words=("lock", "max"))
    f = f.merge(g, on="ref_no", how="left")
    f["brand_lockout_words"] = f["brand_lockout_words"].fillna(False).astype(int)
    wins = A.groupby("supplier_key")["ref_no"].nunique()
    A = A.assign(wins=A["supplier_key"].map(wins))
    f = f.merge(A.groupby("ref_no")["wins"].max().rename("top_supplier_wins"), on="ref_no", how="left")
    return f


def finish(f, ref):
    """Turn raw features into the model table, using reference values from the real data."""
    f = f.copy()
    f["value_vs_cpv_median"] = f["log_total_value"] - f["cpv"].map(ref["value_med"])
    f["log_unit_price_vs_cpv"] = f["log_unit_price"] - f["cpv"].map(ref["price_med"])
    f["cpv_frequency"] = f["cpv"].map(ref["cpv_freq"]).fillna(0)
    out = f[["ref_no"] + list(FEATURES)].copy()
    for c in FEATURES:
        if out[c].isna().any() or ref["any_missing"].get(c):
            out[c + "_missing"] = out[c].isna().astype(int)
            out[c] = out[c].fillna(ref["fill"][c])
    return out.round(4)


def reference(f_real):
    tmp = f_real.copy()
    ref = {
        "value_med": tmp.groupby("cpv")["log_total_value"].median(),
        "price_med": tmp.groupby("cpv")["log_unit_price"].median(),
        "cpv_freq": tmp["cpv"].value_counts(normalize=True),
    }
    tmp["value_vs_cpv_median"] = tmp["log_total_value"] - tmp["cpv"].map(ref["value_med"])
    tmp["log_unit_price_vs_cpv"] = tmp["log_unit_price"] - tmp["cpv"].map(ref["price_med"])
    tmp["cpv_frequency"] = tmp["cpv"].map(ref["cpv_freq"])
    ref["fill"] = {c: (tmp[c].median() if tmp[c].notna().any() else 0) for c in FEATURES}
    ref["any_missing"] = {c: bool(tmp[c].isna().any()) for c in FEATURES}
    return ref


def clean_name(s):
    s = " ".join(str(s).split())
    return re.sub(r"^\d{6,}\s+", "", s)          # drop a leading stores code like "14530106 "


def main():
    OUT.mkdir(parents=True, exist_ok=True)

    # ---- Isolation Forest features ----------------------------------------
    P, I, A = load(REAL)
    f_real = raw_features(P, I, A)
    ref = reference(f_real)
    X_real = finish(f_real, ref)
    X_real.to_csv(OUT / "iforest_features_real.csv", index=False, encoding="utf-8-sig")
    print(f"iforest_features_real.csv:      {len(X_real)} rows x {X_real.shape[1] - 1} columns")

    if (SYNTH / "procurements.csv").exists():
        Ps, Is, As = load(SYNTH)
        X_syn = finish(raw_features(Ps, Is, As), ref)
        X_syn = X_syn.reindex(columns=X_real.columns, fill_value=0)
        X_syn.to_csv(OUT / "iforest_features_synthetic.csv", index=False, encoding="utf-8-sig")
        print(f"iforest_features_synthetic.csv: {len(X_syn)} rows x {X_syn.shape[1] - 1} columns")
    else:
        print("data/synthetic/clean not found - run step6_synthetic.py first for the synthetic features")

    pd.DataFrame([{"feature": k, "meaning": v} for k, v in FEATURES.items()] +
                 [{"feature": "<name>_missing", "meaning": "1 if that feature was blank and filled "
                                                         "with the real-data median"}]
                 ).to_csv(OUT / "feature_dictionary.csv", index=False, encoding="utf-8-sig")

    # ---- pricing agent ----------------------------------------------------
    items = I.merge(P[["ref_no", "buyer", "buyer_org", "first_award_date", "unit_price_status",
                       "max_bids", "flag_vat_added_lots"]], on="ref_no", how="left")
    items["item_name_clean"] = items["item_name"].map(clean_name)

    refp = items[(items["unit_price_status"] == "single_item_single_award") &
                 items["unit_price_lkr"].notna()].copy()
    refp["check_note"] = np.where(refp["unit_price_lkr"] < 10,
                                  "unit price under LKR 10 - check quantity/unit before use", "")
    cols = ["ref_no", "item_name_clean", "item_name", "cpv_code", "cpv_description", "quantity", "unit",
            "brand_raw", "unit_price_lkr", "max_bids", "buyer", "first_award_date", "check_note"]
    refp = refp[cols].rename(columns={"unit_price_lkr": "awarded_unit_price_lkr", "brand_raw": "brand",
                                      "max_bids": "bids", "first_award_date": "award_date"})
    refp.sort_values(["cpv_code", "item_name_clean"]).to_csv(OUT / "pricing_reference.csv", index=False,
                                                             encoding="utf-8-sig")
    print(f"pricing_reference.csv:          {len(refp)} items with a reliable awarded unit price "
          f"({(refp['check_note'] != '').sum()} marked to check)")

    names = (items.groupby(["item_name_clean", "cpv_code", "unit"], dropna=False)
             .agg(times_tendered=("ref_no", "nunique"), total_quantity=("quantity", "sum"),
                  example_ref=("ref_no", "first"))
             .reset_index()
             .sort_values(["times_tendered", "item_name_clean", "cpv_code"],
                          ascending=[False, True, True], kind="mergesort"))   # same order every run
    names.to_csv(OUT / "pricing_item_names.csv", index=False, encoding="utf-8-sig")
    print(f"pricing_item_names.csv:         {len(names)} distinct item names "
          f"(from {len(items)} tender items)")

    # ---- checks -----------------------------------------------------------
    print("\nChecks:")
    checks = [("one feature row per procurement", len(X_real) == len(P) and X_real['ref_no'].is_unique),
              ("no blanks in the real features", not X_real.drop(columns='ref_no').isna().any().any())]
    if (OUT / "iforest_features_synthetic.csv").exists():
        X_syn = pd.read_csv(OUT / "iforest_features_synthetic.csv", dtype={"ref_no": str})
        checks += [("synthetic has the same columns", list(X_syn.columns) == list(X_real.columns)),
                   ("no blanks in the synthetic features", not X_syn.drop(columns='ref_no').isna().any().any())]
    for name, ok in checks:
        print(f"  {'PASS' if ok else 'FAIL'}  {name}")
    print(f"\nWrote to {OUT}  (drop ref_no before training; keep labels.csv for scoring only)")


if __name__ == "__main__":
    main()
