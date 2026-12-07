"""
Stage 7b: check the 15 Isolation Forest features against each other (correlation, variance, PCA)
and fix the final feature list.

Reads:   data/model_inputs/iforest_features_real.csv
         data/model_inputs/iforest_features_synthetic.csv + data/synthetic/labels.csv  (sanity check only)
Writes:  data/model_inputs/pca/
           feature_profile.csv        spread, missing share, share of the most common value
           correlation_spearman.csv   15 x 15 rank correlation
           pca_eigenvalues.csv        eigenvalue, explained and cumulative variance (all 15, and final set)
           pca_loadings.csv           how strongly each feature loads on each component (all 15)
           final_features.csv         the final list with keep / drop and the reason
           pca_model.csv              scaler mean / sd and component weights of the final PCA (to reproduce it)
           iforest_pca_real.csv       model input: PCA scores of the final features, real data
           iforest_pca_synthetic.csv  same, synthetic copy (score with the model trained on real)
           iforest_check.csv          planted anomalies caught: all 15 vs final set vs PCA components

How
  * counts and day spans are right-skewed, so log1p is applied before PCA; then every feature is
    standardised (mean 0, sd 1), because PCA on raw units would be driven by whichever feature has
    the largest numbers (days_close_to_award, validity_days)
  * features are dropped for a reason that holds without the labels (a duplicate, or a value that is
    almost never set); PCA then keeps the components that explain 80% of the variance and those
    components are the Isolation Forest input (rotating the axes lets the forest see features that
    move together, e.g. min_bids with single_bid, as one extreme value)
  * an auditor still gets reasons: for a flagged tender, report which ORIGINAL features are extreme
    (their z-scores, see pca_model.csv for the scaler)
  * the synthetic labels are only used to check the result (iforest_check.csv), never to pick features

Run:  python step7b_pca_feature_selection.py      Needs: pandas, numpy, scikit-learn
"""

from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.decomposition import PCA
from sklearn.ensemble import IsolationForest
from sklearn.metrics import roc_auc_score
from sklearn.preprocessing import StandardScaler

BASE = Path(__file__).parent / "data"
IN = BASE / "model_inputs"
OUT = IN / "pca"

ALL = ["log_total_value", "value_vs_cpv_median", "log_unit_price_vs_cpv", "n_items", "n_awards",
       "n_suppliers", "min_bids", "single_bid", "bidding_window_days", "days_close_to_award",
       "validity_days", "brand_named_share", "brand_lockout_words", "cpv_frequency", "top_supplier_wins"]
TYPES = ["price_inflation", "short_window", "single_bidder", "brand_lockout"]
SKEWED = ["n_items", "n_awards", "n_suppliers", "min_bids", "bidding_window_days",
          "days_close_to_award", "validity_days", "top_supplier_wins"]

# decision for every feature: (keep?, reason, where the signal goes if dropped)
DECISION = {
    "value_vs_cpv_median":   (True,  "value against the normal value for the same category; the clearest overpricing signal", ""),
    "log_total_value":       (False, "rank correlation 0.945 with value_vs_cpv_median: the same information twice", "kept through value_vs_cpv_median"),
    "log_unit_price_vs_cpv": (True,  "most direct overpricing signal where a reliable unit price exists (31%); the rest sit at the median, so they look normal", "also checked item by item by the pricing agent"),
    "n_items":               (True,  "size and complexity of the tender", ""),
    "n_awards":              (True,  "how the contract was split into lots", ""),
    "n_suppliers":           (False, "rank correlation 0.996 with n_awards: a near-duplicate", "kept through n_awards"),
    "min_bids":              (True,  "level of competition (1 = single bid)", ""),
    "single_bid":            (True,  "equals min_bids == 1, but 1 bid is not an extreme min_bids value (25% of tenders have 3 or fewer), so the yes/no flag is what makes a single bid stand out", "also a Cardinal rule"),
    "bidding_window_days":   (True,  "time bidders had to respond; short windows favour insiders", ""),
    "days_close_to_award":   (True,  "unusually fast or slow award after bids close", ""),
    "validity_days":         (True,  "bid validity period; unusual terms can be tailored", ""),
    "brand_named_share":     (True,  "share of items whose specification names a brand", ""),
    "brand_lockout_words":   (True,  "rare (1 of 621) but a direct red flag; rarity is exactly what an Isolation Forest isolates", "also a fixed rule"),
    "cpv_frequency":         (True,  "how rare the purchase category is", ""),
    "top_supplier_wins":     (True,  "how often the winning supplier wins; favoured-supplier signal", ""),
}
FINAL = [f for f in ALL if DECISION[f][0]]


def prep(X, cols):
    Z = X[cols].astype(float).copy()
    for c in cols:
        if c in SKEWED:
            Z[c] = np.log1p(Z[c])
    return Z


def pca_table(Z, label):
    Zs = StandardScaler().fit_transform(Z)
    p = PCA().fit(Zs)
    t = pd.DataFrame({"set": label, "component": [f"PC{i+1}" for i in range(len(p.explained_variance_))],
                      "eigenvalue": p.explained_variance_, "explained_variance": p.explained_variance_ratio_})
    t["cumulative"] = t["explained_variance"].cumsum()
    return p, t


def iforest_check(real, syn, labels, cols, use_pca=None, seeds=range(20)):
    types = syn["ref_no"].map(labels).fillna("").values
    y = (types != "").astype(int)
    aucs, hits, per = [], [], {t: [] for t in TYPES}
    for s in seeds:
        A, B = prep(real, cols), prep(syn, cols)
        sc = StandardScaler().fit(A)
        A, B = sc.transform(A), sc.transform(B)
        if use_pca:
            p = PCA(n_components=use_pca).fit(A)
            A, B = p.transform(A), p.transform(B)
        m = IsolationForest(n_estimators=300, random_state=s).fit(A)
        score = -m.score_samples(B)
        aucs.append(roc_auc_score(y, score))
        pct = pd.Series(score).rank(pct=True).values
        for t in TYPES:
            per[t].append(pct[types == t].mean())
        top = np.argsort(-score)[: y.sum()]
        hits.append(y[top].sum())
    return np.mean(aucs), np.mean(hits), {t: np.mean(v) for t, v in per.items()}


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    real = pd.read_csv(IN / "iforest_features_real.csv", dtype={"ref_no": str})
    syn = pd.read_csv(IN / "iforest_features_synthetic.csv", dtype={"ref_no": str})
    lab = pd.read_csv(BASE / "synthetic" / "labels.csv", dtype={"ref_no": str})
    labels = dict(zip(lab["ref_no"], lab["anomaly_type"].fillna("")))

    # 1. profile
    miss = {"log_total_value": real["log_total_value_missing"].mean(),
            "value_vs_cpv_median": real["value_vs_cpv_median_missing"].mean(),
            "log_unit_price_vs_cpv": real["log_unit_price_vs_cpv_missing"].mean()}
    prof = pd.DataFrame({
        "feature": ALL,
        "distinct_values": [real[c].nunique() for c in ALL],
        "most_common_share": [real[c].value_counts(normalize=True).iloc[0] for c in ALL],
        "filled_in_share": [miss.get(c, 0.0) for c in ALL],
    })
    prof.round(3).to_csv(OUT / "feature_profile.csv", index=False)

    # 2. correlation
    corr = prep(real, ALL).corr(method="spearman")
    corr.round(3).to_csv(OUT / "correlation_spearman.csv")
    print("Pairs with |rank correlation| >= 0.8:")
    for i, a in enumerate(ALL):
        for b in ALL[i + 1:]:
            if abs(corr.loc[a, b]) >= 0.8:
                print(f"  {a:22s} {b:22s} {corr.loc[a, b]:+.3f}")

    # 3. PCA on all 15, then on the final set
    p_all, t_all = pca_table(prep(real, ALL), "all_15")
    p_fin, t_fin = pca_table(prep(real, FINAL), f"final_{len(FINAL)}")
    pd.concat([t_all, t_fin]).round(4).to_csv(OUT / "pca_eigenvalues.csv", index=False)
    load = pd.DataFrame(p_all.components_.T, index=ALL,
                        columns=[f"PC{i+1}" for i in range(len(ALL))])
    load.round(3).to_csv(OUT / "pca_loadings.csv")
    for name, t in [("all 15", t_all), (f"final {len(FINAL)}", t_fin)]:
        k80 = int((t["cumulative"] < 0.80).sum() + 1)
        print(f"\nPCA {name}: eigenvalue > 1 for {int((t['eigenvalue'] > 1).sum())} components; "
              f"{k80} components reach 80%; smallest eigenvalue {t['eigenvalue'].min():.3f}")
        print(t.round(3).to_string(index=False))

    # 4. final list
    fin = pd.DataFrame([{"feature": f, "decision": "keep" if DECISION[f][0] else "drop",
                         "reason": DECISION[f][1], "signal_goes_to": DECISION[f][2]} for f in ALL])
    fin.to_csv(OUT / "final_features.csv", index=False, encoding="utf-8-sig")

    # 4b. model input: standardise the final features, keep the components that reach 80%
    k_fin = int((t_fin["cumulative"] < 0.80).sum() + 1)
    sc = StandardScaler().fit(prep(real, FINAL))
    pca = PCA(n_components=k_fin).fit(sc.transform(prep(real, FINAL)))
    model = pd.DataFrame(pca.components_.T, index=FINAL, columns=[f"PC{i+1}" for i in range(k_fin)])
    model.insert(0, "log1p_applied", [f in SKEWED for f in FINAL])
    model.insert(1, "mean", sc.mean_)
    model.insert(2, "sd", sc.scale_)
    model.round(6).to_csv(OUT / "pca_model.csv")
    for name, df in [("real", real), ("synthetic", syn)]:
        Zp = pca.transform(sc.transform(prep(df, FINAL)))
        o = pd.DataFrame(Zp, columns=[f"PC{i+1}" for i in range(k_fin)]).round(5)
        o.insert(0, "ref_no", df["ref_no"].values)
        o.to_csv(OUT / f"iforest_pca_{name}.csv", index=False, encoding="utf-8-sig")
    print(f"\nFinal: {len(FINAL)} features -> {k_fin} PCA components "
          f"({t_fin['cumulative'].iloc[k_fin - 1]:.1%} of variance)")

    # 5. sanity check on the planted anomalies (not used to choose features)
    k = int((t_all["cumulative"] < 0.80).sum() + 1)
    rows = []
    for label, cols, pc in [("all 15 features", ALL, None),
                            (f"final {len(FINAL)} features", FINAL, None),
                            (f"PCA: {k} components of all 15", ALL, k),
                            (f"PCA: {k_fin} components of final {len(FINAL)} (chosen)", FINAL, k_fin)]:
        auc, hit, per = iforest_check(real, syn, labels, cols, pc)
        rows.append({"input": label, "roc_auc": round(auc, 3), "planted_in_top_32": round(hit, 1),
                     **{f"pct_rank_{t}": round(v, 3) for t, v in per.items()}})
    chk = pd.DataFrame(rows)
    chk.to_csv(OUT / "iforest_check.csv", index=False)
    print("\nIsolation Forest, trained on real, scored on synthetic (mean of 20 seeds):")
    print(chk.to_string(index=False))


if __name__ == "__main__":
    main()
