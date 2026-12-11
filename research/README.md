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

## Results

The data has 305 unique rows and 41 diseases, evaluated with stratified 5-fold cross-validation repeated over 5 seeds. Each cell shows the mean over seeds, followed by the 95% bootstrap confidence interval. Column headers give the share of each test row's symptoms that were kept. Gradient boosting appears twice: with `min_samples_leaf=5` and with `min_samples_leaf=1`.

**Near-duplicate check.**
- 91% of test rows are **one symptom** away from their closest training row, and 8% are two symptoms away.
- One row, the new Fungal infection case from Testing.csv, is five symptoms away.
- In 100% of cases, the closest training row has the same disease.

So deduplication removes exact copies, but almost every test row still has a near-copy in training.

**Top-1 accuracy**

| Model | 100% | 75% | 50% | 25% |
|---|---|---|---|---|
| Majority class | 0.033 [0.033, 0.033] | 0.033 [0.033, 0.033] | 0.033 [0.033, 0.033] | 0.033 [0.033, 0.033] |
| Bernoulli NB | 0.972 [0.961, 0.984] | 0.915 [0.902, 0.929] | 0.786 [0.769, 0.803] | 0.288 [0.269, 0.308] |
| Logistic regression | 1.000 [1.000, 1.000] | 0.988 [0.983, 0.993] | 0.910 [0.896, 0.924] | 0.440 [0.420, 0.460] |
| Gradient boosting (leaf 5) | 0.683 [0.644, 0.723] | 0.514 [0.480, 0.548] | 0.310 [0.283, 0.337] | 0.147 [0.128, 0.167] |
| Gradient boosting (leaf 1) | 0.759 [0.722, 0.795] | 0.620 [0.585, 0.656] | 0.476 [0.442, 0.506] | 0.292 [0.265, 0.319] |

**Top-3 accuracy**

| Model | 100% | 75% | 50% | 25% |
|---|---|---|---|---|
| Majority class | 0.092 [0.086, 0.098] | 0.092 [0.087, 0.098] | 0.092 [0.087, 0.098] | 0.092 [0.087, 0.098] |
| Bernoulli NB | 0.999 [0.998, 1.000] | 0.982 [0.974, 0.989] | 0.948 [0.936, 0.960] | 0.471 [0.450, 0.492] |
| Logistic regression | 1.000 [1.000, 1.000] | 1.000 [1.000, 1.000] | 0.993 [0.988, 0.997] | 0.717 [0.700, 0.733] |
| Gradient boosting (leaf 5) | 0.799 [0.764, 0.833] | 0.657 [0.620, 0.691] | 0.463 [0.433, 0.494] | 0.252 [0.229, 0.276] |
| Gradient boosting (leaf 1) | 0.871 [0.840, 0.902] | 0.753 [0.723, 0.784] | 0.606 [0.575, 0.636] | 0.394 [0.367, 0.421] |

**Macro-F1**

| Model | 100% | 75% | 50% | 25% |
|---|---|---|---|---|
| Majority class | 0.002 [0.002, 0.002] | 0.002 [0.002, 0.002] | 0.002 [0.002, 0.002] | 0.002 [0.002, 0.002] |
| Bernoulli NB | 0.967 [0.948, 0.981] | 0.895 [0.871, 0.913] | 0.767 [0.738, 0.782] | 0.239 [0.216, 0.254] |
| Logistic regression | 1.000 [1.000, 1.000] | 0.990 [0.985, 0.994] | 0.914 [0.900, 0.926] | 0.420 [0.395, 0.436] |
| Gradient boosting (leaf 5) | 0.666 [0.618, 0.700] | 0.523 [0.478, 0.544] | 0.334 [0.295, 0.349] | 0.159 [0.132, 0.172] |
| Gradient boosting (leaf 1) | 0.747 [0.702, 0.782] | 0.620 [0.573, 0.648] | 0.490 [0.448, 0.512] | 0.315 [0.276, 0.332] |

**Interpretation**

- **Deduplication alone does not make the benchmark hard.** With all symptoms present, Bernoulli NB reaches 97.2% and logistic regression 100%. This is because 91% of test rows differ from a same-disease training row by a single symptom. Even without exact leakage, the dataset is too easy to separate models or to support accuracy claims.
- **The symptom-dropout curve is the informative result.**
  - With half of each patient's symptoms kept, NB falls to 78.6% and logistic regression to 91.0%. With a quarter kept, they fall to 28.8% and 44.0%.
  - Top-3 accuracy degrades more slowly: logistic regression still reaches 71.7% at 25%.
  - Logistic regression beats NB at every level, and their confidence intervals do not overlap.
- **Gradient boosting fits this tiny dataset poorly.** Relaxing `min_samples_leaf` from 5 to 1 helps only partly: top-1 accuracy with all symptoms rises from 68.3% to 75.9%, still far below NB and logistic regression. The leaf-1 model degrades more slowly under heavy dropout. At 25% kept, its top-1 (29.2%) matches NB's (28.8%), and its macro-F1 is higher (0.315 vs 0.239, non-overlapping intervals). It still trails logistic regression at every level.
- **The majority-class baseline sets the chance floor** at 3.3% top-1 and 9.2% top-3.

**Caveats**

- Only about 7 unique rows exist per disease. The intervals are wide relative to what the data can support, and per-disease results are not meaningful.
- **The intervals come from a bootstrap that resamples rows within each disease.** Every disease keeps its row count in every resample. As a result:
  - **The majority-class intervals have zero width** for top-1 accuracy and macro-F1. That model always predicts the same disease, and with fixed row counts per disease its score cannot change between resamples. These intervals do not show real uncertainty.
  - **The intervals do not account for variation in how many rows each disease has.** They treat the dataset's per-disease row counts, from 5 to 10, as fixed rather than as a sample.
- **Macro-F1 intervals are still slightly biased downward.** For example, NB at 50% kept scores 0.767 with an interval of [0.738, 0.782]. Resampling within each disease removed most of the bias of the earlier plain row bootstrap. On simulated data with 41 diseases and 7 rows each, the gap between the true macro-F1 and the bootstrap average fell from 0.010 to 0.003. A small bias remains because F1 is not a linear function of the resampled counts.
- The intervals resample test rows only. Seed-to-seed variation appears separately as `seed_std` in `results/reeval_results.csv`.
- The CSV and JSON from this run were not committed. Re-running `src/reeval.py` regenerates them.
