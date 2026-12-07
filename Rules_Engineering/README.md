# Rule-Based Detection Engine (Cardinal)

**Component owner:** Thinuda Weththasingha
**Layer:** Tier 2, Detection & Risk Layer (rule-based half; the Isolation Forest is in `ML_Engineering/`)

Flags procurement contracts that show known red flags, using the Open Contracting Partnership's **Cardinal** indicators plus six custom Sri Lankan rules. Every flag comes with an evidence sentence. Flags are risk signals for an auditor to review, **not findings of fraud**.

## Rules

| Code | Rule | Source | Weight |
|---|---|---|---|
| R003 | Short submission period (< 3 days) | Cardinal | 3 |
| R018 | Single bid received | Cardinal | 3 |
| R048 | Supplier active in many unrelated categories | Cardinal | 0.5 |
| SL01 | Only two bids on a lot | Custom | 1 |
| SL02 | Brand lock-out wording ("only", "no equivalent") | Custom | 3 |
| SL03 | Unit price ≥ 4× the median of similar purchases | Custom | 2 |
| SL04 | Contract value above its category's outlier fence | Custom | 1 |
| SL05 | Buyer depends on one supplier | Custom | 1.5 |
| SL06 | Possible contract splitting | Custom | 1.5 |

Each contract gets a risk score (sum of the weights) and a level: **High**, **Medium**, **Low** or **None**.

## How to run

Open `notebooks/Rule_Based_Engine_Cardinal.ipynb` in Google Colab and choose **Run all**. The notebook:

1. downloads the Cardinal 0.0.8 program;
2. pulls the final dataset from the `Deshini---Data-Engineering` branch (set `DATA_SOURCE = "drive"` to use a Drive copy instead);
3. runs the rules, scores and explains every contract;
4. validates the engine and writes the outputs to `outputs/` in Drive.

`notebooks/Feature_Engineering_Cardinal.ipynb` is the earlier feature-engineering notebook, kept for reference. The main notebook does not need it.

## Results (final dataset, 7 Dec 2026)

* 621 contracts checked: **63 High**, 20 Medium, 138 Low.
* 14/14 rule tests passed.
* **31 of 32** planted anomalies caught, with no flag changes on the 589 untouched contracts.
* ROC AUC on the planted anomalies: rules **0.913**, Isolation Forest 0.896, both combined **0.929**.

## Outputs

| File | Used by |
|---|---|
| `rule_scores.csv` | Dashboard and scoring layer (`rule_score_0_1`) |
| `rule_flags.jsonl` | RAG layer: every flag with its evidence |
| `rule_catalogue.json` | RAG layer: rule names, rationale and thresholds |
| `combined_scores.csv` | Rule score next to the Isolation Forest score |
| `evaluation/` | Tests, planted-anomaly results, threshold sensitivity |

Data is not stored in this folder; it comes from `Data_Engineering/`.
