"""Leakage audit of the Kaggle disease-prediction dataset (data/Training.csv, data/Testing.csv).

Reproduces the core findings behind contribution C1 of the paper:
  * how many of the 4,920 training rows are exact duplicates,
  * how many test rows appear verbatim in the training set,
  * whether any symptom vector maps to more than one disease (label conflicts),
  * how far each test row is from its nearest training row (Hamming distance).

Uses only the Python standard library, so it runs without installing anything:

    python research/src/audit_kaggle.py
    python research/src/audit_kaggle.py --json research/results/audit_kaggle.json

The app is not touched; the script only reads the CSVs in data/.
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_TRAIN = REPO_ROOT / "data" / "Training.csv"
DEFAULT_TEST = REPO_ROOT / "data" / "Testing.csv"
LABEL_COLUMN = "prognosis"


def load(path: Path) -> tuple[list[str], list[tuple[tuple[int, ...], str]]]:
    """Return (symptom names, rows); each row is (0/1 symptom vector, disease label).

    Empty columns (Training.csv ends with a trailing comma) are dropped, and
    labels are whitespace-stripped so 'Disease ' and 'Disease' compare equal.
    """
    with path.open(newline="", encoding="utf-8") as f:
        reader = csv.reader(f)
        header = next(reader)
        keep = [i for i, name in enumerate(header) if name.strip()]
        names = [header[i].strip() for i in keep]
        if LABEL_COLUMN not in names:
            sys.exit(f"{path}: no '{LABEL_COLUMN}' column")
        label_pos = names.index(LABEL_COLUMN)
        symptom_names = [n for n in names if n != LABEL_COLUMN]

        rows = []
        for line_no, raw in enumerate(reader, start=2):
            if not any(cell.strip() for cell in raw):
                continue
            values = [raw[i].strip() if i < len(raw) else "" for i in keep]
            label = values[label_pos]
            try:
                vector = tuple(int(v) for j, v in enumerate(values) if j != label_pos)
            except ValueError:
                sys.exit(f"{path}:{line_no}: non-binary symptom value")
            rows.append((vector, label))
    return symptom_names, rows


def hamming(a: tuple[int, ...], b: tuple[int, ...]) -> int:
    return sum(x != y for x, y in zip(a, b))


def audit(train_path: Path, test_path: Path) -> dict:
    train_symptoms, train = load(train_path)
    test_symptoms, test = load(test_path)
    if train_symptoms != test_symptoms:
        sys.exit("Training and Testing CSVs have different symptom columns")

    # --- Training-set duplication -------------------------------------------
    row_counts = Counter(train)                       # (vector, label) -> copies
    vector_labels: dict[tuple[int, ...], set[str]] = defaultdict(set)
    for vector, label in train:
        vector_labels[vector].add(label)
    conflicts = {v: sorted(ls) for v, ls in vector_labels.items() if len(ls) > 1}

    per_disease_total = Counter(label for _, label in train)
    per_disease_unique = Counter(label for _, label in row_counts)
    copies = sorted(row_counts.values())

    # --- Train/test overlap ---------------------------------------------------
    unique_train_rows = set(row_counts)
    unique_train_vectors = list(vector_labels)
    exact_row_overlap = sum((v, l) in unique_train_rows for v, l in test)
    vector_overlap = sum(v in vector_labels for v, _ in test)

    nearest = []
    for vector, label in test:
        best = min(unique_train_vectors, key=lambda u: hamming(vector, u))
        nearest.append({
            "test_label": label,
            "hamming_to_nearest_train": hamming(vector, best),
            "nearest_train_labels": sorted(vector_labels[best]),
        })
    unseen = [n for n in nearest if n["hamming_to_nearest_train"] > 0]

    return {
        "files": {"train": str(train_path), "test": str(test_path)},
        "n_symptoms": len(train_symptoms),
        "train": {
            "rows": len(train),
            "unique_rows": len(row_counts),
            "unique_symptom_vectors": len(vector_labels),
            "duplicate_rows": len(train) - len(row_counts),
            "duplicate_fraction": round(1 - len(row_counts) / len(train), 4),
            "copies_per_unique_row": {
                "min": copies[0],
                "median": copies[len(copies) // 2],
                "max": copies[-1],
            },
            "n_diseases": len(per_disease_total),
            "rows_per_disease": dict(sorted(per_disease_total.items())),
            "unique_rows_per_disease": dict(sorted(per_disease_unique.items())),
            "label_conflicts": len(conflicts),
        },
        "test": {
            "rows": len(test),
            "unique_rows": len(set(test)),
            "n_diseases": len({l for _, l in test}),
            "rows_found_in_train_exact": exact_row_overlap,
            "symptom_vectors_found_in_train": vector_overlap,
            "rows_not_in_train": [
                {k: n[k] for k in ("test_label", "hamming_to_nearest_train",
                                   "nearest_train_labels")}
                for n in unseen
            ],
            "hamming_to_nearest_train_histogram": dict(
                sorted(Counter(n["hamming_to_nearest_train"] for n in nearest).items())
            ),
        },
    }


def print_report(r: dict) -> None:
    tr, te = r["train"], r["test"]
    c = tr["copies_per_unique_row"]
    print("Kaggle disease-prediction dataset: leakage audit")
    print("=" * 52)
    print(f"Symptom features:              {r['n_symptoms']}")
    print()
    print("Training.csv")
    print(f"  rows:                        {tr['rows']:,}")
    print(f"  unique rows (symptoms+label):{tr['unique_rows']:>6,}")
    print(f"  unique symptom vectors:      {tr['unique_symptom_vectors']:,}")
    print(f"  duplicate rows:              {tr['duplicate_rows']:,} "
          f"({tr['duplicate_fraction']:.1%})")
    print(f"  copies per unique row:       min {c['min']}, median {c['median']}, "
          f"max {c['max']}")
    print(f"  diseases:                    {tr['n_diseases']}")
    u = list(tr["unique_rows_per_disease"].values())
    print(f"  unique rows per disease:     min {min(u)}, max {max(u)}")
    print(f"  vectors with >1 label:       {tr['label_conflicts']}")
    print()
    print("Testing.csv")
    print(f"  rows:                        {te['rows']}")
    print(f"  diseases:                    {te['n_diseases']}")
    print(f"  rows found verbatim in train:{te['rows_found_in_train_exact']:>4} / {te['rows']}")
    print(f"  symptom vectors in train:    {te['symptom_vectors_found_in_train']} / {te['rows']}")
    print(f"  Hamming distance to nearest train vector: "
          f"{te['hamming_to_nearest_train_histogram']}")
    for n in te["rows_not_in_train"]:
        print(f"    not in train: '{n['test_label']}' (distance "
              f"{n['hamming_to_nearest_train']}, nearest train label(s): "
              f"{', '.join(n['nearest_train_labels'])})")
    print()
    overlap = te["rows_found_in_train_exact"] / te["rows"]
    print(f"=> {overlap:.1%} of the test set appears verbatim in the training set; "
          "test/CV accuracy on these splits measures lookup, not generalisation.")


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--train", type=Path, default=DEFAULT_TRAIN)
    p.add_argument("--test", type=Path, default=DEFAULT_TEST)
    p.add_argument("--json", type=Path, help="also write the full results to this JSON file")
    args = p.parse_args()

    result = audit(args.train, args.test)
    print_report(result)
    if args.json:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(json.dumps(result, indent=2), encoding="utf-8")
        print(f"\nWrote {args.json}")


if __name__ == "__main__":
    main()
