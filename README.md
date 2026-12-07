
# Automated Public Procurement Risk & Fraud Detection System (CM2603)

End-to-end data engineering and AI decision-support platform designed to ingest unstructured Sri Lankan public procurement records (`promise.lk`, EPMS, COPE audit reports), standardize them into Open Contracting Data Standard (OCDS 1.1) JSON, detect anomalies without labeled training data, and provide cited audit justifications.

## 4-Tier Modular Architecture

1. **Tier 1 — Data Processing Layer (`pipeline/`):** Headless browser scraping (Playwright), schedule table extraction (`pdfplumber`), fuzzy vendor entity resolution (`RapidFuzz`), and OCDS 1.1 standardization.
2. **Tier 2 — Detection & Risk Layer (`engines/`):** Deterministic procedural red flags (OCP Cardinal), CPV-clustered unsupervised anomaly detection (Isolation Forest), and an inflation-adjusted AI Market Pricing Agent.
3. **Tier 3 — Dashboard & Scoring Layer (`frontend/`):** Unified risk aggregation queue and auditor triage interface operating on an Observe–Orient–Decide–Act (OODA) loop.
4. **Tier 4 — OKF & RAG Explanation Layer (`okf_rag/`):** Open Knowledge Format entity graph paired with vector retrieval (`pgvector`) to generate cited plain-English explanations and interactive Q&A.

## Component Distribution

The project is divided into four main components, with each team member responsible for developing a specific component of the system.

| Component | Assigned Member | Responsibilities |
|---|---|---|
| Data Engineering | Deshini | Data collection, data cleaning, preprocessing, data standardization and feature engineering. |
| Rules-Based Machine Learning | Thinuda | Development of rule-based procurement risk detection using the OCP Cardinal library. |
| ML Engineering | Akash | Development of the Isolation Forest anomaly detection model, model training, evaluation and identification of procurement anomalies. |
| AI, RAG & Agentic Systems | Samson | Development of the auditor chatbot, Retrieval-Augmented Generation (RAG), document-based question answering and agentic AI functionality. |

### Component Integration

The four components work together to provide an integrated procurement risk and fraud detection platform. The Data Engineering component prepares and standardizes procurement data, which is then processed by the Rules-Based ML and ML Engineering components to identify potential procurement risks. The AI, RAG & Agentic Systems component provides explanations and interactive question-answering capabilities to support auditors in understanding the detected risks.

## Why the Frontend Uses a Single-Page Architecture (`frontend/index.html`)

The frontend prototype is intentionally engineered as a zero-dependency Single-Page Application (SPA) using vanilla HTML5, Tailwind CSS, and modular JavaScript within `index.html`:

* **Zero Build-Step Friction:** Eliminates Node/Webpack/React dependency overhead so any teammate or evaluator can open and test the UI immediately in any browser or serve it statically.
* **Unified Client-Side State:** Switching between the *Audit Queue*, *Data Ingestion Pipeline*, *Risk Engine Thresholds*, and the *OKF Audit Assistant* happens instantaneously without page reloads or lost chat/audit context.
* **Clean Backend Decoupling:** All UI panels communicate via standard asynchronous JSON payloads (`fetch`), allowing the Python FastAPI/Flask microservices in Tiers 1, 2, and 4 to plug directly into the frontend endpoints as each sub-team completes their sprint.

## Local Setup
# Rule-Based Detection Engine (Cardinal)

**Component owner:** Thinuda Weththasingha
**Layer:** Tier 2, Detection & Risk Layer (rule-based half; Isolation Forest is in `ML_Engineering/`)

Flags unusual procurement contracts with OCP Cardinal red-flag rules plus custom Sri Lanka rules. Flags are descriptive signals for auditors, not findings of fraud.

## Notebooks (run in this order, in Google Colab)
1. `notebooks/Feature_Engineering_Cardinal.ipynb` builds the per-contract feature table from the clean data in `Data_Engineering/`.
2. `notebooks/Rule_Based_Engine_Cardinal.ipynb` runs the Cardinal rules (R003, R018) and the custom rules (SL01 to SL06), scores each contract and tests the rules.

## Data
The input data is not stored here. It comes from the Data Engineering pipeline (`Data_Engineering/`). The notebooks read it from the team Google Drive folder.


```bash
python -m venv DSGP_env
.\DSGP_env\Scripts\activate
pip install -r requirements.txt
playwright install chromium
```
