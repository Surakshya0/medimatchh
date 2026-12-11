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
- **Models:** majority class (class prior), Bernoulli Naive Bayes (alpha = 1), logistic regression, and histogram gradient boosting (`max_iter=100`), run twice: with `min_samples_leaf=5` and with `min_samples_leaf=1`. Otherwise default hyperparameters; nothing is tuned.
- **Symptom dropout:** test rows are also scored with only 100%, 75%, 50% or 25% of their symptoms kept (at least one). Models are always trained on complete rows.
- **Metrics:** top-1 accuracy, top-3 accuracy and macro-F1. Each is reported as the mean over seeds, the standard deviation over seeds, and a 95% bootstrap confidence interval. The bootstrap resamples rows within each disease, so every disease keeps its row count in every resample.
- **Near-duplicate check:** for each test row, the script reports the Hamming distance (number of differing symptoms) to the closest training row, and whether that row has the same disease. Deduplicating removes exact copies, but the remaining patterns of one disease can still differ by only one or two symptoms.

> **Small-data caveat.** Only 305 unique symptom patterns exist for 41 diseases, about 7 per disease. Each test fold therefore holds only 1–2 rows per disease. Per-disease scores are unreliable and the confidence intervals are wide. If two models' intervals overlap, the difference between them is inconclusive.

## Results (first run)

> **Out of date.** These tables come from the first run, which used a plain row bootstrap and had no `min_samples_leaf=1` gradient-boosting model. The script now resamples within each disease and includes that model. Rerun `src/reeval.py` to refresh these tables.

305 unique rows, 41 diseases, stratified 5-fold cross-validation repeated with 5 seeds. Each cell shows the mean over seeds, followed by the 95% bootstrap confidence interval over rows. The column headers give the share of each test row's symptoms that were kept.

**Near-duplicate check.**
- 91% of test rows are **one symptom** away from their closest training row, and 8% are two symptoms away.
- One row, the new Fungal infection case from Testing.csv, is five symptoms away.
- In 100% of cases, the closest training row has the same disease.

So deduplication removes exact copies, but almost every test row still has a near-copy in training.

**Top-1 accuracy**

| Model | 100% | 75% | 50% | 25% |
|---|---|---|---|---|
| Majority class | 0.033 [0.013, 0.056] | 0.033 [0.016, 0.056] | 0.033 [0.013, 0.056] | 0.033 [0.013, 0.052] |
| Bernoulli NB | 0.972 [0.957, 0.986] | 0.915 [0.892, 0.937] | 0.786 [0.753, 0.818] | 0.288 [0.249, 0.325] |
| Logistic regression | 1.000 [1.000, 1.000] | 0.988 [0.982, 0.994] | 0.910 [0.890, 0.928] | 0.440 [0.401, 0.481] |
| Gradient boosting | 0.683 [0.632, 0.721] | 0.514 [0.476, 0.551] | 0.310 [0.277, 0.343] | 0.147 [0.123, 0.171] |

**Top-3 accuracy**

| Model | 100% | 75% | 50% | 25% |
|---|---|---|---|---|
| Majority class | 0.092 [0.063, 0.124] | 0.092 [0.064, 0.125] | 0.092 [0.062, 0.123] | 0.092 [0.062, 0.125] |
| Bernoulli NB | 0.999 [0.998, 1.000] | 0.982 [0.970, 0.991] | 0.948 [0.930, 0.965] | 0.471 [0.420, 0.515] |
| Logistic regression | 1.000 [1.000, 1.000] | 1.000 [1.000, 1.000] | 0.993 [0.987, 0.997] | 0.717 [0.680, 0.755] |
| Gradient boosting | 0.799 [0.757, 0.836] | 0.657 [0.618, 0.694] | 0.463 [0.427, 0.498] | 0.252 [0.224, 0.283] |

**Macro-F1**

| Model | 100% | 75% | 50% | 25% |
|---|---|---|---|---|
| Majority class | 0.002 [0.001, 0.003] | 0.002 [0.001, 0.003] | 0.002 [0.001, 0.003] | 0.002 [0.001, 0.002] |
| Bernoulli NB | 0.967 [0.942, 0.980] | 0.895 [0.861, 0.913] | 0.767 [0.729, 0.780] | 0.239 [0.209, 0.254] |
| Logistic regression | 1.000 [1.000, 1.000] | 0.990 [0.983, 0.994] | 0.914 [0.893, 0.924] | 0.420 [0.380, 0.434] |
| Gradient boosting | 0.666 [0.603, 0.691] | 0.523 [0.467, 0.543] | 0.334 [0.287, 0.349] | 0.159 [0.127, 0.172] |

**Interpretation**

- **Deduplication alone does not make the benchmark hard.** With all symptoms present, Bernoulli NB reaches 97.2% and logistic regression 100%. This is because 91% of test rows differ from a same-disease training row by a single symptom. Even without exact leakage, the dataset is too easy to separate models or to support accuracy claims.
- **The symptom-dropout curve is the informative result.**
  - With half of each patient's symptoms kept, NB falls to 78.6% and logistic regression to 91.0%. With a quarter kept, they fall to 28.8% and 44.0%.
  - Top-3 accuracy degrades more slowly: logistic regression still reaches 71.7% at 25%.
  - Logistic regression beats NB at every level, and their confidence intervals do not overlap.
- **Gradient boosting's low scores probably reflect the configuration, not the method.** `min_samples_leaf=5` is set while each disease has only about 4–8 training rows per fold. This explanation has not been tested: the model is untuned, and a small hyperparameter sweep is needed before comparing it with the others.
- **The majority-class baseline sets the chance floor** at 3.3% top-1 and 9.2% top-3.

**Caveats**

- Only about 7 unique rows exist per disease. The intervals are wide, and per-disease results are not meaningful.
- **In this run, the bootstrap intervals for macro-F1 are biased downward**, which is why each mean sits near the top of its interval. Resampling rows with replacement left some diseases with few or no test rows. The script now resamples within each disease, which keeps every disease in every resample and reduces most of this bias. On simulated data with 41 diseases and 7 rows each, the gap between the true macro-F1 and the bootstrap average fell from 0.010 to 0.003. A small bias remains because F1 is not a linear function of the resampled counts.
- The intervals resample test rows only. Seed-to-seed variation appears separately as `seed_std` in `results/reeval_results.csv`.
- This first run's CSV and JSON were not committed. Re-running `src/reeval.py` regenerates them.
