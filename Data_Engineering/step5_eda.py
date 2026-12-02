"""
Stage 5: exploratory data analysis (EDA) of the cleaned tables.

Reads:   data/clean/procurements.csv, items.csv, awards.csv
Writes:  data/eda/*.png               one chart per question
         data/eda/eda_summary.txt     the key numbers, in plain words
         data/eda/top_suppliers.csv, buyer_concentration.csv, largest_contracts.csv

Run:  python step5_eda.py
Needs: pip install pandas matplotlib
"""

from pathlib import Path

import matplotlib
matplotlib.use("Agg")                     # write files, no window
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent
CLEAN = ROOT / "data" / "clean"
OUT = ROOT / "data" / "eda"

BLUE = "#2a78d6"        # main series
ORANGE = "#eb6834"      # highlight (the thing worth noticing)
INK, INK2, GRID = "#0b0b0b", "#52514e", "#e4e3df"

CPV_NAMES = {
    "03": "Agricultural products", "09": "Petroleum & fuel", "14": "Mining products",
    "15": "Food & beverages", "16": "Agricultural machinery", "18": "Clothing & footwear",
    "19": "Leather & textiles", "22": "Printed matter", "24": "Chemical products",
    "30": "Office & computing equipment", "31": "Electrical machinery", "32": "Radio, TV & comms",
    "33": "Medical equipment", "34": "Transport equipment & parts", "35": "Security & defence",
    "37": "Musical & sports goods", "38": "Laboratory & precision", "39": "Furniture & furnishings",
    "42": "Industrial machinery", "43": "Mining & construction machinery", "44": "Construction materials",
    "45": "Construction work", "48": "Software", "50": "Repair & maintenance services",
    "79": "Business services", "90": "Sewage & cleaning services",
}

plt.rcParams.update({
    "font.family": "DejaVu Sans", "font.size": 10, "axes.edgecolor": GRID,
    "axes.labelcolor": INK2, "xtick.color": INK2, "ytick.color": INK2,
    "axes.titlesize": 12, "axes.titleweight": "bold", "axes.titlecolor": INK,
    "axes.spines.top": False, "axes.spines.right": False,
    "axes.grid": True, "grid.color": GRID, "grid.linewidth": 0.8, "axes.axisbelow": True,
    "figure.dpi": 110, "savefig.dpi": 150, "savefig.bbox": "tight",
})

lines = []


def say(s=""):
    print(s)
    lines.append(s)


def save(fig, name, note=None):
    if note:
        fig.text(0.01, -0.02, note, fontsize=8.5, color=INK2, ha="left", va="top")
    fig.savefig(OUT / name)
    plt.close(fig)


def lkr(x):
    if pd.isna(x):
        return "n/a"
    for unit, div in (("bn", 1e9), ("m", 1e6), ("k", 1e3)):
        if abs(x) >= div:
            return f"LKR {x / div:,.1f}{unit}"
    return f"LKR {x:,.0f}"


def hbar(ax, labels, values, highlight=None, fmt=str):
    """Horizontal bars, largest at the top, value written at the bar end."""
    y = np.arange(len(labels))[::-1]
    colors = [ORANGE if highlight and highlight(i) else BLUE for i in range(len(labels))]
    ax.barh(y, values, color=colors, height=0.68)
    ax.set_yticks(y, labels)
    ax.grid(axis="y", visible=False)
    vmax = max(values) if len(values) else 1
    for yi, v in zip(y, values):
        ax.text(v + vmax * 0.01, yi, fmt(v), va="center", fontsize=8.5, color=INK2)
    ax.set_xlim(0, vmax * 1.15)


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    P = pd.read_csv(CLEAN / "procurements.csv", dtype={"ref_no": str, "main_cpv_division": str})
    I = pd.read_csv(CLEAN / "items.csv", dtype={"ref_no": str, "cpv_division": str})
    A = pd.read_csv(CLEAN / "awards.csv", dtype={"ref_no": str})
    I["cpv_division"] = I["cpv_division"].str.zfill(2)

    say("PROMISe procurement data - EDA summary")
    say("=" * 44)
    say(f"Procurements: {len(P)} | items: {len(I)} | award lots: {len(A)}")
    say(f"Buyer organisations: {P['buyer_org'].nunique()} | suppliers: {A['supplier_key'].nunique()}")
    say(f"Tender dates: {P['tender_start'].min()[:10]} to {P['tender_end'].max()[:10]}")
    say(f"Award dates:  {A['award_date'].min()} to {A['award_date'].max()}")

    # ---- 1. contract values ------------------------------------------------
    v = P["total_award_value_lkr"].dropna()
    v = v[v > 0]
    say("\n1. Contract value (total awarded per procurement, excl. tax)")
    say(f"   median {lkr(v.median())} | mean {lkr(v.mean())} | max {lkr(v.max())}")
    say(f"   the largest 10% of procurements hold {v.nlargest(max(1, len(v) // 10)).sum() / v.sum():.0%} of all value")
    q1, q3 = np.log10(v).quantile([0.25, 0.75])
    hi = 10 ** (q3 + 1.5 * (q3 - q1))
    outl = P[P["total_award_value_lkr"] > hi]
    n_unsure = int((outl["flag_value_disagree_lots"] > 0).sum())
    say(f"   unusually large (above {lkr(hi)}, log-IQR rule): {len(outl)} procurements"
        f" - {n_unsure} of them have portal value columns that disagree, so check those values first")
    fig, ax = plt.subplots(figsize=(8, 4))
    bins = np.logspace(np.log10(v.min()), np.log10(v.max()), 30)
    ax.hist(v, bins=bins, color=BLUE, edgecolor="white", linewidth=1)
    ax.set_xscale("log")
    ax.axvline(v.median(), color=INK, linewidth=1, linestyle="--")
    ax.text(v.median(), ax.get_ylim()[1] * 0.95, f"  median {lkr(v.median())}", fontsize=8.5, color=INK)
    ax.set_title("Most contracts are small; a few are very large")
    ax.set_xlabel("Total awarded value per procurement (LKR, log scale)")
    ax.set_ylabel("Procurements")
    save(fig, "01_contract_values.png", f"n = {len(v)} procurements with a value. Values exclude tax.")
    P.sort_values("total_award_value_lkr", ascending=False).head(20)[
        ["ref_no", "buyer", "title", "total_award_value_lkr", "n_items", "max_bids",
         "flag_value_disagree_lots", "flag_vat_added_lots"]
    ].to_csv(OUT / "largest_contracts.csv", index=False, encoding="utf-8-sig")

    # ---- 2. competition: bids per lot --------------------------------------
    b = A["bids_received"].dropna().astype(int)
    say("\n2. Competition (bids received per award lot)")
    say(f"   median {b.median():.0f} bids | single-bid lots: {(b == 1).sum()} ({(b == 1).mean():.0%})")
    say(f"   procurements with a single bid on at least one lot: "
        f"{int(P['single_bid_any_lot'].sum())} ({P['single_bid_any_lot'].mean():.0%})")
    counts = b.clip(upper=15).value_counts().sort_index()
    fig, ax = plt.subplots(figsize=(8, 4))
    ax.bar(counts.index, counts.values, color=[ORANGE if k == 1 else BLUE for k in counts.index], width=0.75)
    ax.set_xticks(counts.index, [str(k) if k < 15 else "15+" for k in counts.index])
    ax.grid(axis="x", visible=False)
    ax.set_title(f"{(b == 1).mean():.0%} of award lots had only one bid")
    ax.set_xlabel("Bids received")
    ax.set_ylabel("Award lots")
    save(fig, "02_bids_per_lot.png", "Orange = single bid (no competition), a common red-flag indicator.")

    # ---- 3. bidding window -------------------------------------------------
    w = P["bidding_window_days"].dropna()
    say("\n3. Bidding window (tender open -> close)")
    say(f"   median {w.median():.1f} days | under 3 days: {(w < 3).sum()} | under 1 day: {(w < 1).sum()}")
    fig, ax = plt.subplots(figsize=(8, 4))
    edges = np.arange(0, min(w.max(), 45) + 1, 1)
    n, e, patches = ax.hist(w.clip(upper=44.5), bins=edges, color=BLUE, edgecolor="white", linewidth=1)
    for left, p in zip(e[:-1], patches):
        if left < 3:
            p.set_facecolor(ORANGE)
    ax.set_title("Bidding windows: most tenders stay open about a week")
    ax.set_xlabel("Days between tender opening and closing (45+ grouped at the end)")
    ax.set_ylabel("Procurements")
    save(fig, "03_bidding_window.png", "Orange = under 3 days. Very short windows can limit competition.")

    # ---- 4. buyers ---------------------------------------------------------
    by = P.groupby("buyer_org").agg(procurements=("ref_no", "size"),
                                    value=("total_award_value_lkr", "sum")).sort_values("procurements", ascending=False)
    say("\n4. Buyers")
    top3 = by.head(3)
    say("   most active: " + "; ".join(f"{k} ({int(r.procurements)})" for k, r in top3.iterrows()))
    say(f"   top 3 buyer organisations = {top3['procurements'].sum() / len(P):.0%} of procurements "
        f"(sampling note: the award list was scraped in date order, so this reflects the period sampled)")
    t = by.head(10)
    fig, ax = plt.subplots(figsize=(8, 4.6))
    hbar(ax, [s.title()[:42] for s in t.index], t["procurements"].values)
    ax.set_title("Top 10 buyer organisations by number of procurements")
    ax.set_xlabel("Procurements")
    save(fig, "04_top_buyers.png")

    # ---- 5. suppliers ------------------------------------------------------
    sv = A.groupby("supplier_key").agg(supplier=("supplier", "first"), wins=("award_id", "size"),
                                       procurements=("ref_no", "nunique"),
                                       value=("value_lkr", lambda s: s.sum(min_count=1))
                                       ).sort_values("value", ascending=False)
    total = A["value_lkr"].sum()
    say("\n5. Suppliers")
    say(f"   {len(sv)} suppliers; top 10 by value hold {sv['value'].head(10).sum() / total:.0%} of all awarded value")
    say("   most wins: " + "; ".join(f"{r.supplier} ({r.procurements})"
                                      for _, r in sv.sort_values("procurements", ascending=False).head(3).iterrows()))
    sv.to_csv(OUT / "top_suppliers.csv", encoding="utf-8-sig")
    t = sv.head(10)
    fig, ax = plt.subplots(figsize=(8, 4.6))
    hbar(ax, [s[:40] for s in t["supplier"]], t["value"].values, fmt=lkr)
    ax.set_title(f"Top 10 suppliers hold {t['value'].sum() / total:.0%} of awarded value")
    ax.set_xlabel("Total awarded value (LKR, excl. tax)")
    save(fig, "05_top_suppliers.png")

    # ---- 6. supplier concentration per buyer -------------------------------
    m = A.merge(P[["ref_no", "buyer_org"]], on="ref_no")
    rows = []
    for org, g in m.groupby("buyer_org"):
        if g["ref_no"].nunique() < 10:
            continue
        s = g.groupby("supplier")["value_lkr"].sum().sort_values(ascending=False)
        rows.append({"buyer_org": org, "procurements": g["ref_no"].nunique(), "suppliers": len(s),
                     "top_supplier": s.index[0], "top_supplier_share": s.iloc[0] / s.sum()})
    say("\n6. Supplier concentration (buyers with 10+ procurements)")
    if not rows:
        say("   no buyer has 10+ procurements - skipped")
        return finish()
    conc = pd.DataFrame(rows).sort_values("top_supplier_share", ascending=False)
    conc.to_csv(OUT / "buyer_concentration.csv", index=False, encoding="utf-8-sig")
    for _, r in conc.head(3).iterrows():
        say(f"   {r.buyer_org}: {r.top_supplier} won {r.top_supplier_share:.0%} of its value "
            f"({r.procurements} procurements, {r.suppliers} suppliers)")
    fig, ax = plt.subplots(figsize=(8, max(3, 0.42 * len(conc) + 1)))
    hbar(ax, [f"{o.title()[:40]}  ({n})" for o, n in zip(conc["buyer_org"], conc["procurements"])],
         conc["top_supplier_share"].values * 100, highlight=lambda i: conc["top_supplier_share"].iloc[i] >= 0.5,
         fmt=lambda x: f"{x:.0f}%")
    ax.set_xlim(0, 115)
    ax.set_title("Share of each buyer's spending won by its single biggest supplier")
    ax.set_xlabel("% of the buyer's awarded value (number of procurements in brackets)")
    save(fig, "06_supplier_concentration.png", "Orange = one supplier won half or more of that buyer's value.")

    # ---- 7. what is bought (CPV) -------------------------------------------
    cpv = I["cpv_division"].value_counts()
    say("\n7. What is bought (items by CPV division)")
    for code, n in cpv.head(3).items():
        say(f"   {code} {CPV_NAMES.get(code, 'CPV ' + code)}: {n} items ({n / len(I):.0%})")
    t = cpv.head(10)
    fig, ax = plt.subplots(figsize=(8, 4.6))
    hbar(ax, [f"{c} {CPV_NAMES.get(c, '')}"[:40] for c in t.index], t.values)
    ax.set_title(f"{cpv.iloc[0] / len(I):.0%} of items are {CPV_NAMES.get(cpv.index[0], cpv.index[0]).lower()}")
    ax.set_xlabel("Items")
    save(fig, "07_cpv_divisions.png", "CPV = Common Procurement Vocabulary, the EU category codes PROMISe uses.")

    # ---- 8. time from closing to award -------------------------------------
    d = P["days_close_to_award"].dropna()
    say("\n8. Time from bid closing to award")
    say(f"   median {d.median():.0f} days | over 90 days: {(d > 90).sum()} | over 180 days: {(d > 180).sum()}")
    fig, ax = plt.subplots(figsize=(8, 4))
    ax.hist(d.clip(upper=200), bins=40, color=BLUE, edgecolor="white", linewidth=1)
    ax.set_title(f"Awards usually follow bid closing within about {d.median():.0f} days")
    ax.set_xlabel("Days from bid closing to first award (200+ grouped at the end)")
    ax.set_ylabel("Procurements")
    save(fig, "08_close_to_award.png")

    # ---- 9. unit prices (reliable subset) ----------------------------------
    u = P.loc[P["unit_price_status"] == "single_item_single_award", "unit_price_lkr"].dropna()
    u = u[u > 0]
    say("\n9. Unit prices (single-item, single-award procurements only)")
    say(f"   {len(u)} reliable unit prices | median {lkr(u.median())} | range {lkr(u.min())} to {lkr(u.max())}")
    if len(u):
        fig, ax = plt.subplots(figsize=(8, 4))
        ax.hist(u, bins=np.logspace(np.log10(u.min()), np.log10(u.max()), 25),
                color=BLUE, edgecolor="white", linewidth=1)
        ax.set_xscale("log")
        ax.set_title("Unit prices span many orders of magnitude")
        ax.set_xlabel("Price per unit (LKR, log scale)")
        ax.set_ylabel("Procurements")
        save(fig, "09_unit_prices.png", f"Only the {len(u)} procurements where a unit price is unambiguous. "
                                        "Compare prices within one item type, not across all.")

    # ---- 10. data-quality flags --------------------------------------------
    say("\n10. Data-quality flags (rows were kept; filter on these)")
    for col, label in [("flag_value_disagree_lots", "procurements with portal value columns that disagree"),
                       ("flag_vat_added_lots", "procurements with VAT added in the LKR column"),
                       ("flag_unit_price_typed_as_value_lots",
                        "procurements where a unit price was typed in a value column (official total used)"),
                       ("flag_items_recalled", "procurements with recalled/cancelled items"),
                       ("flag_pdf_needs_review", "procurements whose PDF extraction needs review")]:
        say(f"   {int((P[col] > 0).sum()) if P[col].dtype != bool else int(P[col].sum())}  {label}")

    finish()


def finish():
    (OUT / "eda_summary.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"\nWrote charts and tables to {OUT}")


if __name__ == "__main__":
    main()
