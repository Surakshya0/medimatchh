"""Calibration and selective prediction for symptom-based disease classifiers.

Uses the same setup as reeval.py:
  * the deduplicated dataset (305 rows, 41 diseases);
  * stratified 5-fold cross-validation repeated with 5 seeds;
  * the same symptom-dropout masks (the same RNG seeds as reeval.py) at 100%,
    75%, 50% and 25% of symptoms kept. Models are always trained on complete rows;
  * Bernoulli Naive Bayes (alpha=1) and logistic regression (max_iter=5000).

Each test fold is scored by three variants of each model:
  full_uncal  trained on the whole training fold, no calibration (the reeval.py model)
  sub_uncal   trained on 80% of the training fold, no calibration
  sub_ts      the sub_uncal model with temperature scaling. A single temperature T
              is fitted by minimising log-loss on the held-out 20% of the training
              fold. That hold-out is split within each disease, and at least one
              row of every disease stays in the 80%.
Comparing sub_uncal with sub_ts isolates the effect of T. Comparing full_uncal with
sub_uncal shows the cost of giving up 20% of the training data.

The temperature is fitted on complete calibration rows (--calib-keep 1.0, the
default), so the same T is applied at every keep-rate. Lower keep-rates are
therefore a distribution shift that T was not fitted for.

Metrics, computed per (seed, fold) and reported as mean and standard deviation
over the 25 seed-fold pairs:
  accuracy, mean top-1 confidence, overconfidence (confidence minus accuracy),
  ECE (10 equal-width bins on top-1 confidence), Brier score (sum over classes
  of squared error, averaged over rows; range 0-2), negative log-likelihood,
  selective accuracy at 100%, 80% and 50% coverage (abstain on the
  least-confident rows), and AURC (area under the risk-coverage curve, where
  risk = error rate among accepted rows; lower is better). Tied confidences are
  handled by their expected value under random tie-breaking.

Run from the repo root:

    python research/src/calibration.py
    python research/src/calibration.py --seeds 5 --folds 5 --no-plots
"""

from __future__ import annotations

import argparse
import csv
import sys
import time
from pathlib import Path

import numpy as np
from scipy.optimize import minimize_scalar
from scipy.special import log_softmax

sys.path.insert(0, str(Path(__file__).resolve().parent))
from reeval import (  # noqa: E402  (same data, dropout and model settings)
    DEFAULT_OUT,
    DEFAULT_TEST,
    DEFAULT_TRAIN,
    KEEP_FRACTIONS,
    MODELS as REEVAL_MODELS,
    drop_symptoms,
    unique_dataset,
)
from sklearn.model_selection import StratifiedKFold  # noqa: E402

MODEL_NAMES = ("bernoulli_nb", "logistic_regression")
VARIANTS = ("full_uncal", "sub_uncal", "sub_ts")
COVERAGES = (1.0, 0.8, 0.5)
N_BINS = 10
CALIB_FRACTION = 0.2
T_BOUNDS = (0.01, 100.0)
METRICS = ("accuracy", "mean_confidence", "overconfidence", "ece", "brier", "nll",
           *(f"acc_at_{int(c * 100)}cov" for c in COVERAGES), "aurc")


# ------------------------------------------------------------------- calibration
def calibration_split(y: np.ndarray, fraction: float, rng: np.random.Generator):
    """Split indices into (fit, calib), drawing round(fraction * n_c) rows of each
    disease c into calib but always leaving at least one row of it in fit."""
    fit, cal = [], []
    for c in np.unique(y):
        rows = rng.permutation(np.flatnonzero(y == c))
        n_cal = min(len(rows) - 1, int(np.floor(fraction * len(rows) + 0.5)))
        cal.extend(rows[:n_cal])
        fit.extend(rows[n_cal:])
    return np.sort(np.array(fit)), np.sort(np.array(cal))


def fit_temperature(logits: np.ndarray, true_idx: np.ndarray) -> float:
    """Single temperature minimising mean negative log-likelihood, searched in log T."""
    rows = np.arange(len(true_idx))

    def nll(log_t):
        return -log_softmax(logits / np.exp(log_t), axis=1)[rows, true_idx].mean()

    res = minimize_scalar(nll, bounds=np.log(T_BOUNDS), method="bounded",
                          options={"xatol": 1e-4})
    return float(np.exp(res.x))


def softmax_t(logits: np.ndarray, t: float = 1.0) -> np.ndarray:
    return np.exp(log_softmax(logits / t, axis=1))


# ----------------------------------------------------------------------- metrics
def ece_score(conf: np.ndarray, correct: np.ndarray, n_bins: int = N_BINS) -> float:
    """Expected calibration error with equal-width bins on top-1 confidence."""
    bins = np.clip(np.ceil(conf * n_bins).astype(int) - 1, 0, n_bins - 1)
    total = 0.0
    for b in range(n_bins):
        in_bin = bins == b
        if in_bin.any():
            total += in_bin.sum() * abs(correct[in_bin].mean() - conf[in_bin].mean())
    return total / len(conf)


def brier_score(proba: np.ndarray, true_idx: np.ndarray) -> float:
    onehot = np.zeros_like(proba)
    onehot[np.arange(len(true_idx)), true_idx] = 1.0
    return float(((proba - onehot) ** 2).sum(axis=1).mean())


def risk_coverage(conf: np.ndarray, correct: np.ndarray):
    """Expected risk among the k most confident rows, for k = 1..n.

    Rows are ranked by confidence, highest first. Within a group of tied
    confidences, the expected number of errors grows linearly, which equals
    the average over all random tie-breaking orders."""
    order = np.argsort(-conf, kind="stable")
    c, err = conf[order], (~correct[order]).astype(float)
    n = len(c)
    starts = np.flatnonzero(np.r_[True, c[1:] != c[:-1]])
    ends = np.r_[starts[1:], n]
    expected_err = np.empty(n)
    errors_before = 0.0
    for s, e in zip(starts, ends):
        group_rate = err[s:e].mean()
        expected_err[s:e] = errors_before + group_rate * np.arange(1, e - s + 1)
        errors_before += err[s:e].sum()
    k = np.arange(1, n + 1)
    return k / n, expected_err / k


def selective_accuracy(risk: np.ndarray, coverage: float) -> float:
    n = len(risk)
    k = max(1, int(np.ceil(coverage * n - 1e-9)))
    return float(1.0 - risk[k - 1])


def evaluate(proba: np.ndarray, true_idx: np.ndarray) -> dict:
    pred = proba.argmax(axis=1)
    conf = proba.max(axis=1)
    correct = pred == true_idx
    _, risk = risk_coverage(conf, correct)
    p_true = np.clip(proba[np.arange(len(true_idx)), true_idx], 1e-300, None)
    out = {
        "accuracy": float(correct.mean()),
        "mean_confidence": float(conf.mean()),
        "overconfidence": float(conf.mean() - correct.mean()),
        "ece": ece_score(conf, correct),
        "brier": brier_score(proba, true_idx),
        "nll": float(-np.log(p_true).mean()),
        "aurc": float(risk.mean()),
    }
    for c in COVERAGES:
        out[f"acc_at_{int(c * 100)}cov"] = selective_accuracy(risk, c)
    return out


# -------------------------------------------------------------------- experiment
def run(args):
    _, X, y, _ = unique_dataset(args.train, args.test)
    classes = np.unique(y)
    true_idx = np.searchsorted(classes, y)
    n, n_classes = len(y), len(classes)
    if np.bincount(true_idx).min() < args.folds:
        sys.exit("Smallest disease has fewer rows than --folds")

    n_pairs = args.seeds * args.folds
    shape = (len(MODEL_NAMES), len(KEEP_FRACTIONS), len(VARIANTS))
    scores = {m: np.zeros(shape + (n_pairs,)) for m in METRICS}
    temperatures = np.zeros((len(MODEL_NAMES), n_pairs))
    # Pooled test probabilities for the plots: one full pass over the data per seed.
    pooled = np.zeros(shape + (args.seeds, n, n_classes), dtype=np.float32)

    for s in range(args.seeds):
        skf = StratifiedKFold(n_splits=args.folds, shuffle=True, random_state=s)
        for f, (tr, te) in enumerate(skf.split(X, y)):
            pair = s * args.folds + f
            split_rng = np.random.default_rng([s, f, 999])
            fit_rel, cal_rel = calibration_split(y[tr], CALIB_FRACTION, split_rng)
            fit, cal = tr[fit_rel], tr[cal_rel]
            X_cal = drop_symptoms(X[cal], args.calib_keep,
                                  np.random.default_rng([s, f, 998]))
            # Same dropout masks as reeval.py: one RNG per (seed, fold, keep-rate).
            X_te = [drop_symptoms(X[te], frac, np.random.default_rng([s, f, k]))
                    for k, frac in enumerate(KEEP_FRACTIONS)]

            for m, name in enumerate(MODEL_NAMES):
                full = REEVAL_MODELS[name](s).fit(X[tr], y[tr])
                sub = REEVAL_MODELS[name](s).fit(X[fit], y[fit])
                for model in (full, sub):
                    if not np.array_equal(model.classes_, classes):
                        sys.exit(f"{name}: a training split is missing some diseases")
                # Log-probabilities serve as logits: softmax is unchanged by a
                # per-row constant, so softmax(log p / T) is temperature scaling.
                t = fit_temperature(sub.predict_log_proba(X_cal), true_idx[cal])
                temperatures[m, pair] = t

                for k, Xk in enumerate(X_te):
                    sub_logits = sub.predict_log_proba(Xk)
                    variants = (full.predict_proba(Xk), softmax_t(sub_logits),
                                softmax_t(sub_logits, t))
                    for v, proba in enumerate(variants):
                        pooled[m, k, v, s, te] = proba
                        for metric, value in evaluate(proba, true_idx[te]).items():
                            scores[metric][m, k, v, pair] = value

    rows = []
    for m, name in enumerate(MODEL_NAMES):
        for k, frac in enumerate(KEEP_FRACTIONS):
            for v, variant in enumerate(VARIANTS):
                for metric in METRICS:
                    vals = scores[metric][m, k, v]
                    rows.append({"model": name, "symptoms_kept": frac, "variant": variant,
                                 "metric": metric, "mean": float(vals.mean()),
                                 "std": float(vals.std(ddof=1)) if n_pairs > 1 else 0.0,
                                 "n": n_pairs})
        t = temperatures[m]
        at_bound = np.isclose(t, T_BOUNDS[0], rtol=1e-3) | np.isclose(t, T_BOUNDS[1], rtol=1e-3)
        for metric, value in (("temperature", t.mean()),
                              ("temperature_median", np.median(t)),
                              ("temperature_at_bound_share", at_bound.mean())):
            rows.append({"model": name, "symptoms_kept": "", "variant": "sub_ts",
                         "metric": metric, "mean": float(value),
                         "std": float(t.std(ddof=1)) if metric == "temperature" else "",
                         "n": n_pairs})
    return {"rows": rows, "scores": scores, "temperatures": temperatures,
            "pooled": pooled, "true_idx": true_idx, "n": n, "n_classes": n_classes}


# ------------------------------------------------------------------------ output
def print_report(r, args):
    sc, T = r["scores"], r["temperatures"]
    v_full, v_sub, v_ts = (VARIANTS.index(v) for v in VARIANTS)

    def cell(metric, m, k, v, width=13):
        vals = sc[metric][m, k, v]
        return f"{vals.mean():.3f}±{vals.std(ddof=1):.3f}".rjust(width)

    def pair(metric, m, k):
        a, b = sc[metric][m, k, v_sub].mean(), sc[metric][m, k, v_ts].mean()
        return f"{a:.3f} → {b:.3f}".rjust(16)

    print("Calibration and selective prediction (deduplicated rows, "
          f"{args.folds} folds x {args.seeds} seeds; mean±std over seed-fold pairs)")
    print("=" * 92)
    for m, name in enumerate(MODEL_NAMES):
        t = T[m]
        print(f"{name}: temperature T mean {t.mean():.2f}, median {np.median(t):.2f}, "
              f"range [{t.min():.2f}, {t.max():.2f}] "
              f"(fitted on calibration rows with {args.calib_keep:.0%} of symptoms kept)")
    print()

    print("1. Accuracy vs confidence (model trained on the full training fold)")
    head = f"{'model':<21}{'kept':>5}" + "".join(
        h.rjust(13) for h in ("accuracy", "confidence", "conf - acc", "ECE", "Brier"))
    print(head + "\n" + "-" * len(head))
    for m, name in enumerate(MODEL_NAMES):
        for k, frac in enumerate(KEEP_FRACTIONS):
            print(f"{name:<21}{frac:>5.0%}" + "".join(
                cell(x, m, k, v_full)
                for x in ("accuracy", "mean_confidence", "overconfidence", "ece", "brier")))
    print()

    print("2. Temperature scaling, before → after (both use the model trained on 80%)")
    head = f"{'model':<21}{'kept':>5}" + "".join(
        h.rjust(16) for h in ("ECE", "Brier", "acc@80%cov", "acc@50%cov", "AURC"))
    print(head + "\n" + "-" * len(head))
    for m, name in enumerate(MODEL_NAMES):
        for k, frac in enumerate(KEEP_FRACTIONS):
            print(f"{name:<21}{frac:>5.0%}" + "".join(
                pair(x, m, k) for x in ("ece", "brier", "acc_at_80cov", "acc_at_50cov", "aurc")))
    print()
    print("Accuracy at 100% coverage equals plain accuracy and is in the CSV, together "
          "with every\nvariant's standard deviations. One temperature does not change "
          "which disease ranks first,\nbut it can reorder confidences across rows, so "
          "selective accuracy and AURC can change.")


def write_csv(rows, path: Path):
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["model", "symptoms_kept", "variant", "metric",
                                          "mean", "std", "n"])
        w.writeheader()
        for row in rows:
            w.writerow({k: (round(v, 5) if isinstance(v, float) else v)
                        for k, v in row.items()})


# ------------------------------------------------------------------------- plots
INK, INK_2, GRID = "#191919", "#666666", "#e5e5e5"
BAR = "#257de0"
# Sequential blue ramp for keep-rate (an ordered magnitude): darkest = all symptoms.
KEEP_COLORS = {1.0: "#0e3d7e", 0.75: "#1b64be", 0.5: "#519ced", 0.25: "#84b9f3"}


def _style(ax):
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    for side in ("left", "bottom"):
        ax.spines[side].set_color(INK_2)
    ax.tick_params(colors=INK_2, labelsize=9)
    ax.grid(True, color=GRID, linewidth=0.8)
    ax.set_axisbelow(True)


def plot_reliability(r, out: Path, plt):
    true_idx = r["true_idx"]
    edges = np.linspace(0, 1, N_BINS + 1)
    centers = (edges[:-1] + edges[1:]) / 2
    shown = (("sub_uncal", "Before temperature scaling"),
             ("sub_ts", "After temperature scaling"))
    for m, name in enumerate(MODEL_NAMES):
        for k, frac in enumerate(KEEP_FRACTIONS):
            fig, axes = plt.subplots(2, 2, figsize=(9, 5.6), sharex=True,
                                     gridspec_kw={"height_ratios": [3, 1]})
            for col, (variant, title) in enumerate(shown):
                proba = r["pooled"][m, k, VARIANTS.index(variant)].reshape(-1, r["n_classes"])
                truth = np.tile(true_idx, r["pooled"].shape[3])
                conf = proba.max(axis=1)
                correct = proba.argmax(axis=1) == truth
                bins = np.clip(np.ceil(conf * N_BINS).astype(int) - 1, 0, N_BINS - 1)
                counts = np.bincount(bins, minlength=N_BINS)
                acc = np.array([correct[bins == b].mean() if counts[b] else np.nan
                                for b in range(N_BINS)])
                ax, axh = axes[0, col], axes[1, col]
                _style(ax)
                _style(axh)
                ax.plot([0, 1], [0, 1], color=INK_2, linewidth=1, linestyle="--",
                        label="Perfect calibration")
                filled = counts > 0  # draw no bar for an empty bin
                ax.bar(centers[filled], acc[filled], width=1 / N_BINS - 0.01, color=BAR,
                       edgecolor="white", linewidth=1, label="Accuracy in bin")
                ax.set_xlim(0, 1)
                ax.set_ylim(0, 1)
                ax.set_title(f"{title}\nECE {ece_score(conf, correct):.3f} · "
                             f"Brier {brier_score(proba, truth):.3f} (pooled)",
                             fontsize=10, color=INK)
                axh.bar(centers, counts / counts.sum(), width=1 / N_BINS - 0.01,
                        color=INK_2, edgecolor="white", linewidth=1)
                axh.set_xlabel("Top-1 confidence", fontsize=9, color=INK)
                if col == 0:
                    ax.set_ylabel("Accuracy", fontsize=9, color=INK)
                    axh.set_ylabel("Share of rows", fontsize=9, color=INK)
                    ax.legend(frameon=False, fontsize=8, loc="upper left")
            fig.suptitle(f"Reliability: {name}, {frac:.0%} of symptoms kept "
                         f"(test predictions pooled over all folds and seeds)",
                         fontsize=11, color=INK)
            fig.tight_layout()
            fig.savefig(out / f"reliability_{name}_{int(frac * 100)}.png", dpi=150)
            plt.close(fig)


def plot_risk_coverage(r, out: Path, plt):
    true_idx = r["true_idx"]
    fig, axes = plt.subplots(1, len(MODEL_NAMES), figsize=(11, 4.6), sharey=True)
    for m, (name, ax) in enumerate(zip(MODEL_NAMES, axes)):
        _style(ax)
        end_labels = []
        for k, frac in enumerate(KEEP_FRACTIONS):
            for variant, style in (("sub_uncal", "-"), ("sub_ts", "--")):
                proba = r["pooled"][m, k, VARIANTS.index(variant)].reshape(-1, r["n_classes"])
                truth = np.tile(true_idx, r["pooled"].shape[3])
                cov, risk = risk_coverage(proba.max(axis=1), proba.argmax(axis=1) == truth)
                ax.plot(cov, risk, color=KEEP_COLORS[frac], linestyle=style, linewidth=2)
                if variant == "sub_uncal":
                    end_labels.append([risk[-1], f"{frac:.0%} kept"])
        # Spread the line-end labels so that they don't overlap.
        end_labels.sort()
        for i in range(1, len(end_labels)):
            end_labels[i][0] = max(end_labels[i][0], end_labels[i - 1][0] + 0.06)
        for y_pos, text in end_labels:
            ax.annotate(text, (1.0, y_pos), xytext=(4, 0), textcoords="offset points",
                        va="center", fontsize=8, color=INK, annotation_clip=False)
        ax.set_title(name, fontsize=10, color=INK)
        ax.set_xlabel("Coverage (share of rows answered)", fontsize=9, color=INK)
        ax.set_xlim(0, 1)
    axes[0].set_ylabel("Risk (error rate among answered rows)", fontsize=9, color=INK)
    handles = [plt.Line2D([], [], color=INK_2, linestyle="-", linewidth=2),
               plt.Line2D([], [], color=INK_2, linestyle="--", linewidth=2)]
    fig.legend(handles, ["Before temperature scaling", "After temperature scaling"],
               loc="upper center", bbox_to_anchor=(0.5, 0.93), ncol=2, frameon=False,
               fontsize=9)
    fig.suptitle("Risk-coverage curves (80% training-fold model; pooled over folds "
                 "and seeds)", fontsize=11, color=INK, y=0.99)
    fig.tight_layout(rect=(0, 0, 0.96, 0.86))
    fig.savefig(out / "risk_coverage.png", dpi=150)
    plt.close(fig)


# -------------------------------------------------------------------------- main
def main():
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--train", type=Path, default=DEFAULT_TRAIN)
    p.add_argument("--test", type=Path, default=DEFAULT_TEST)
    p.add_argument("--out", type=Path, default=DEFAULT_OUT)
    p.add_argument("--seeds", type=int, default=5)
    p.add_argument("--folds", type=int, default=5)
    p.add_argument("--calib-keep", type=float, default=1.0,
                   help="share of symptoms kept on calibration rows when fitting T")
    p.add_argument("--no-plots", action="store_true", help="skip the PNG figures")
    args = p.parse_args()

    start = time.time()
    result = run(args)
    print_report(result, args)

    args.out.mkdir(parents=True, exist_ok=True)
    write_csv(result["rows"], args.out / "calibration_results.csv")
    written = ["calibration_results.csv"]
    if not args.no_plots:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        plot_reliability(result, args.out, plt)
        plot_risk_coverage(result, args.out, plt)
        written += ["reliability_<model>_<keep>.png x8", "risk_coverage.png"]
    print(f"\nWrote {', '.join(written)} to {args.out} ({time.time() - start:.0f}s)")


if __name__ == "__main__":
    main()
