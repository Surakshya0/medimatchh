# Research track

Reproducible Python code for the MediMatchPro paper. It only reads `data/` and never touches the app.

## Setup

```bash
python -m venv research/.venv
research/.venv/Scripts/activate        # Windows (Git Bash); use research\.venv\Scripts\activate in cmd/PowerShell
pip install -r research/requirements.txt
```

## 1. Leakage audit (`src/audit_kaggle.py`)

Uses the standard library only.

```bash
python research/src/audit_kaggle.py
python research/src/audit_kaggle.py --json research/results/audit_kaggle.json
```

Result: `data/Training.csv` has 4,920 rows but only 304 unique ones. 41 of the 42 rows in `data/Testing.csv` appear verbatim in the training set.

## 2. Leakage-free re-evaluation (`src/reeval.py`)

```bash
python research/src/reeval.py            # writes research/results/reeval_results.{csv,json}
```

- **Data:** the two CSVs are pooled and each distinct row is kept once. That gives 305 rows: 304 from Training.csv and 1 from Testing.csv. No row can appear in both a training fold and a test fold.
- **Splits:** stratified 5-fold cross-validation, repeated with 5 seeds.
- **Models:** majority class (class prior), Bernoulli Naive Bayes (alpha = 1), logistic regression, and histogram gradient boosting. All use default hyperparameters with no tuning.
- **Symptom dropout:** test rows are also scored with only 100%, 75%, 50% or 25% of their symptoms kept (at least one). Models are always trained on complete rows.
- **Metrics:** top-1 accuracy, top-3 accuracy and macro-F1. Each is reported as the mean over seeds, the standard deviation over seeds, and a 95% bootstrap confidence interval over rows.
- **Near-duplicate check:** for each test row, the script reports the Hamming distance (number of differing symptoms) to the closest training row, and whether that row has the same disease. Deduplicating removes exact copies, but the remaining patterns of one disease can still differ by only one or two symptoms.

> **Small-data caveat.** Only 305 unique symptom patterns exist for 41 diseases, about 7 per disease. Each test fold therefore holds only 1–2 rows per disease. Per-disease scores are unreliable and the confidence intervals are wide. If two models' intervals overlap, the difference between them is inconclusive.

Results: *pending the first run.*
