# Rule-Based Detection Engine (Cardinal)

**Component owner:** Thinuda Weththasingha
**Layer:** Tier 2, Detection & Risk Layer (rule-based half; Isolation Forest is in `ML_Engineering/`)

Flags unusual procurement contracts with OCP Cardinal red-flag rules plus custom Sri Lanka rules. Flags are descriptive signals for auditors, not findings of fraud.

## Notebooks (run in this order, in Google Colab)
1. `notebooks/Feature_Engineering_Cardinal.ipynb` builds the per-contract feature table from the clean data in `Data_Engineering/`.
2. `notebooks/Rule_Based_Engine_Cardinal.ipynb` runs the Cardinal rules (R003, R018) and the custom rules (SL01 to SL06), scores each contract and tests the rules.

## Data
The input data is not stored here. It comes from the Data Engineering pipeline (`Data_Engineering/`). The notebooks read it from the team Google Drive folder.
