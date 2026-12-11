"""Leakage-free re-evaluation of symptom-based disease classifiers on the Kaggle dataset.

Protocol
  * Pool data/Training.csv and data/Testing.csv and keep each distinct
    (symptom vector, disease) row exactly once (305 rows: 304 from Training.csv
    plus the one Testing.csv row that is not in it). No row can then sit in
    both a training and a test fold.
  * Repeated stratified k-fold cross-validation (default 5 folds x 5 seeds).
    Every row is predicted once per seed by a model that never saw it.
  * Models: majority class (class prior), Bernoulli Naive Bayes, multinomial
    logistic regression, histogram gradient boosting with min_samples_leaf=5
    and with min_samples_leaf=1. Otherwise default hyperparameters, no tuning.
  * Robustness: test rows are also scored with only a fraction of their
    symptoms kept (symptom dropout), simulating patients who report some of
    their symptoms. Models are always trained on complete rows.
  * Metrics: top-1 accuracy, top-3 accuracy, macro-F1. Each is reported as the
    mean over seeds, the standard deviation over seeds, and a 95% bootstrap
    confidence interval over rows, resampled within each disease.

Run from the repo root:

    python research/src/reeval.py
    python research/src/reeval.py --seeds 5 --folds 5 --bootstrap 1000
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
import time
from pathlib import Path

import numpy as np
from sklearn.dummy import DummyClassifier
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import f1_score
from sklearn.model_selection import StratifiedKFold
from sklearn.naive_bayes import BernoulliNB

sys.path.insert(0, str(Path(__file__).resolve().parent))
from audit_kaggle import DEFAULT_TEST, DEFAULT_TRAIN, REPO_ROOT, load  # noqa: E402

DEFAULT_OUT = REPO_ROOT / "research" / "results"
KEEP_FRACTIONS = (1.0, 0.75, 0.5, 0.25)
METRICS = ("top1", "top3", "macro_f1")

MODELS = {
    "majority_class": lambda seed: DummyClassifier(strategy="prior"),
    "bernoulli_nb": lambda seed: BernoulliNB(alpha=1.0),
    "logistic_regression": lambda seed: LogisticRegression(max_iter=5000),
    "gradient_boosting": lambda seed: HistGradientBoostingClassifier(
        max_iter=100, min_samples_leaf=5, early_stopping=False, random_state=seed
    ),
    # Same model with min_samples_leaf=1: with only about 4-8 training rows per
    # disease in each fold, a minimum of 5 rows per leaf may stop trees from
    # separating diseases.
    "gradient_boosting_leaf1": lambda seed: HistGradientBoostingClassifier(
        max_iter=100, min_samples_leaf=1, early_stopping=False, random_state=seed
    ),
}

SMALL_DATA_NOTE = (
    "Only {n} unique symptom patterns exist for {c} diseases (about {per:.0f} per "
    "disease), so each test fold holds 1-2 rows per disease. Per-disease scores "
    "are unreliable and the 95% confidence intervals are wide; treat differences "
    "between models that fall inside each other's intervals as inconclusive."
)


# --------------------------------------------------------------------------- data
def unique_dataset(train_path: Path, test_path: Path):
    names, train = load(train_path)
    test_names, test = load(test_path)
    if names != test_names:
        sys.exit("Training and Testing CSVs have different symptom columns")
    seen, X, y, source = set(), [], [], []
    for src, rows in (("Training.csv", train), ("Testing.csv", test)):
        for vector, label in rows:
            if (vector, label) in seen:
                continue
            seen.add((vector, label))
            X.append(vector)
            y.append(label)
            source.append(src)
    if len({tuple(v) for v in X}) != len(X):
        sys.exit("A symptom vector carries more than one disease label; stopping")
    return names, np.array(X, dtype=np.int8), np.array(y), source


def drop_symptoms(X: np.ndarray, keep_fraction: float, rng: np.random.Generator):
    """Keep round(keep_fraction * k) of each row's k present symptoms (at least 1)."""
    if keep_fraction >= 1.0:
        return X
    Xd = X.copy()
    for i in range(len(Xd)):
        present = np.flatnonzero(Xd[i])
        if len(present) == 0:
            continue
        keep = max(1, int(round(keep_fraction * len(present))))
        Xd[i, rng.choice(present, size=len(present) - keep, replace=False)] = 0
    return Xd


# ------------------------------------------------------------------------ metrics
def macro_f1(true_idx: np.ndarray, pred_idx: np.ndarray, n_classes: int) -> float:
    """Macro-F1 over labels present in y_true or y_pred (matches sklearn)."""
    tp = np.bincount(true_idx[true_idx == pred_idx], minlength=n_classes)
    support = np.bincount(true_idx, minlength=n_classes)
    predicted = np.bincount(pred_idx, minlength=n_classes)
    denom = support + predicted
    used = denom > 0
    return float(np.mean(2 * tp[used] / denom[used]))


def summarise(true_idx, pred_idx, top3_hit, n_classes, n_boot, rng):
    """true_idx: (n,); pred_idx, top3_hit: (seeds, n). Returns metric -> stats."""
    n_seeds, n = pred_idx.shape
    top1_hit = pred_idx == true_idx[None, :]

    def per_seed(rows):
        return {
            "top1": top1_hit[:, rows].mean(axis=1),
            "top3": top3_hit[:, rows].mean(axis=1),
            "macro_f1": np.array(
                [macro_f1(true_idx[rows], pred_idx[s, rows], n_classes) for s in range(n_seeds)]
            ),
        }

    # Class-stratified bootstrap: resample rows within each disease, keeping every
    # disease's row count fixed. A plain row bootstrap can leave diseases with few
    # or no rows, which biases macro-F1 downward.
    groups = [np.flatnonzero(true_idx == c) for c in np.unique(true_idx)]
    point = per_seed(np.arange(n))
    boot = {m: np.empty(n_boot) for m in METRICS}
    for b in range(n_boot):
        rows = np.concatenate([rng.choice(g, size=len(g), replace=True) for g in groups])
        for m, values in per_seed(rows).items():
            boot[m][b] = values.mean()
    return {
        m: {
            "mean": float(point[m].mean()),
            "seed_std": float(point[m].std(ddof=1)) if n_seeds > 1 else 0.0,
            "ci_low": float(np.percentile(boot[m], 2.5)),
            "ci_high": float(np.percentile(boot[m], 97.5)),
        }
        for m in METRICS
    }


# ---------------------------------------------------------------------- experiment
def run(args):
    names, X, y, source = unique_dataset(args.train, args.test)
    classes = np.unique(y)
    true_idx = np.searchsorted(classes, y)
    n, n_classes = len(y), len(classes)
    per_class = np.bincount(true_idx)
    if per_class.min() < args.folds:
        sys.exit(f"Smallest disease has {per_class.min()} rows; use --folds <= that")
    models = {k: MODELS[k] for k in args.models}

    shape = (len(models), len(KEEP_FRACTIONS), args.seeds, n)
    pred_idx = np.full(shape, -1, dtype=np.int16)
    top3_hit = np.zeros(shape, dtype=bool)
    nearest_dist = np.zeros((args.seeds, n), dtype=np.int16)
    nearest_same_label = np.zeros((args.seeds, n), dtype=bool)

    for s in range(args.seeds):
        skf = StratifiedKFold(n_splits=args.folds, shuffle=True, random_state=s)
        for f, (tr, te) in enumerate(skf.split(X, y)):
            # Near-duplicate diagnostic: Hamming distance to the closest training row.
            dist = (X[te][:, None, :] != X[tr][None, :, :]).sum(axis=2)
            nn = dist.argmin(axis=1)
            nearest_dist[s, te] = dist[np.arange(len(te)), nn]
            nearest_same_label[s, te] = y[tr][nn] == y[te]

            for m, (name, make) in enumerate(models.items()):
                model = make(s).fit(X[tr], y[tr])
                if not np.array_equal(model.classes_, classes):
                    sys.exit(f"{name}: a training fold is missing some diseases")
                for k, frac in enumerate(KEEP_FRACTIONS):
                    rng = np.random.default_rng([s, f, k])  # same mask for every model
                    proba = model.predict_proba(drop_symptoms(X[te], frac, rng))
                    order = np.argsort(-proba, axis=1, kind="stable")
                    pred_idx[m, k, s, te] = order[:, 0]
                    top3_hit[m, k, s, te] = (order[:, :3] == true_idx[te, None]).any(axis=1)

    assert (pred_idx >= 0).all(), "some rows were never predicted"

    # Cross-check the fast macro-F1 against sklearn once.
    ref = f1_score(true_idx, pred_idx[0, 0, 0], average="macro")
    assert abs(ref - macro_f1(true_idx, pred_idx[0, 0, 0], n_classes)) < 1e-9

    boot_rng = np.random.default_rng(12345)
    rows = []
    for m, name in enumerate(models):
        for k, frac in enumerate(KEEP_FRACTIONS):
            stats = summarise(true_idx, pred_idx[m, k], top3_hit[m, k], n_classes,
                              args.bootstrap, boot_rng)
            for metric, st in stats.items():
                rows.append({"model": name, "symptoms_kept": frac, "metric": metric, **st})

    return {
        "config": {
            "seeds": args.seeds, "folds": args.folds, "bootstrap": args.bootstrap,
            "keep_fractions": list(KEEP_FRACTIONS), "models": list(models),
        },
        "data": {
            "unique_rows": n,
            "from_training_csv": source.count("Training.csv"),
            "from_testing_csv": source.count("Testing.csv"),
            "diseases": n_classes,
            "rows_per_disease": {"min": int(per_class.min()), "max": int(per_class.max()),
                                 "mean": float(per_class.mean())},
            "symptom_features": len(names),
        },
        "near_duplicates": {
            "hamming_to_nearest_train_row": {
                str(d): float(c) / nearest_dist.size
                for d, c in zip(*np.unique(nearest_dist, return_counts=True))
            },
            "nearest_train_row_has_same_disease": float(nearest_same_label.mean()),
        },
        "results": rows,
    }


# -------------------------------------------------------------------------- output
def print_report(r):
    d, nd = r["data"], r["near_duplicates"]
    print("Leakage-free re-evaluation (deduplicated rows, repeated stratified k-fold)")
    print("=" * 74)
    print(f"Unique rows: {d['unique_rows']} ({d['from_training_csv']} from Training.csv, "
          f"{d['from_testing_csv']} from Testing.csv); {d['diseases']} diseases; "
          f"{r['config']['folds']} folds x {r['config']['seeds']} seeds")
    print()
    print(SMALL_DATA_NOTE.format(n=d["unique_rows"], c=d["diseases"],
                                 per=d["rows_per_disease"]["mean"]))
    print()
    hist = ", ".join(f"{k}: {v:.0%}" for k, v in nd["hamming_to_nearest_train_row"].items())
    print(f"Hamming distance from each test row to its nearest training row: {hist}")
    print(f"Nearest training row has the same disease: "
          f"{nd['nearest_train_row_has_same_disease']:.0%}")
    print()
    header = f"{'model':<25}{'kept':>6}  " + "".join(f"{m:>26}" for m in METRICS)
    print(header)
    print("-" * len(header))
    table = {}
    for row in r["results"]:
        table.setdefault((row["model"], row["symptoms_kept"]), {})[row["metric"]] = row
    for (model, frac), cells in table.items():
        line = f"{model:<25}{frac:>6.0%}  "
        for m in METRICS:
            c = cells[m]
            line += f"{c['mean']:>8.3f} [{c['ci_low']:.3f}, {c['ci_high']:.3f}]".rjust(26)
        print(line)
    print()
    print("Cells: mean over seeds [95% bootstrap CI, rows resampled within each "
          "disease]. Seed standard "
          "deviations are in the CSV.")


def main():
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--train", type=Path, default=DEFAULT_TRAIN)
    p.add_argument("--test", type=Path, default=DEFAULT_TEST)
    p.add_argument("--out", type=Path, default=DEFAULT_OUT)
    p.add_argument("--seeds", type=int, default=5)
    p.add_argument("--folds", type=int, default=5)
    p.add_argument("--bootstrap", type=int, default=1000)
    p.add_argument("--models", nargs="+", choices=list(MODELS), default=list(MODELS))
    args = p.parse_args()

    start = time.time()
    result = run(args)
    print_report(result)

    args.out.mkdir(parents=True, exist_ok=True)
    with (args.out / "reeval_results.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["model", "symptoms_kept", "metric", "mean",
                                          "seed_std", "ci_low", "ci_high"])
        w.writeheader()
        for row in result["results"]:
            w.writerow({k: (round(v, 4) if isinstance(v, float) else v)
                        for k, v in row.items()})
    (args.out / "reeval_results.json").write_text(json.dumps(result, indent=2),
                                                  encoding="utf-8")
    print(f"\nWrote {args.out / 'reeval_results.csv'} and reeval_results.json "
          f"({time.time() - start:.0f}s)")


if __name__ == "__main__":
    main()
