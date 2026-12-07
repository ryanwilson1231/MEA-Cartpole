"""The decodability control: is game information reaching the decode region?

This is the one measurement that does not depend on the culture learning
anything.  It asks a narrower question:

    We stimulate the encode band with a pattern that depends on ball height.
    If we look only at the decode regions, which sit 1 mm away, can we tell
    which level was presented?

Better than chance means the information crossed the network.  At chance, the
closed-loop experiment cannot work no matter how good the feedback is, and we
would know that before spending cultures on it.

Two ways it gets used:

  probe (open loop)   every level presented equally often, no game running.
                      This is the clean measurement and the one to report.

  during play         the same classifier applied to the activity recorded in
                      ordinary game steps, where we also know the level.
                      Tells us whether the mapping holds up once feedback is
                      in the loop, or decays as the network reorganises.

Three nulls, all of which must behave:

  label shuffle   shuffle the level labels and refit. The real score has to
                  sit outside that distribution.
  saline          the same probe with no cells must come out at chance.
                  Otherwise we are classifying stimulation artifact.
  rest            spontaneous activity carries no level labels at all, so a
                  rest recording scored against shuffled labels is a second
                  check on the pipeline itself.
"""

import math
import random

import numpy as np

import config
import layout

try:
    from sklearn.linear_model import LogisticRegression
    from sklearn.model_selection import StratifiedKFold
    _HAVE_SKLEARN = True
except Exception:                                   # pragma: no cover
    _HAVE_SKLEARN = False


# --------------------------------------------------------------- features
def features_from_window(counts, mirrored=False, use_all_sites=False):
    """Spike counts -> one feature vector.

    counts: length-60 array of spike counts for this step, in layout.SITES
            order.
    Returns the decode-region entries only, unless use_all_sites.

    Using only the decode regions is the honest version of the question: the
    encode band is being driven directly, so including it would let the
    classifier read the stimulus rather than the network's response to it.
    """
    counts = np.asarray(counts, dtype=float)
    if use_all_sites:
        return counts
    up, down = layout.decode_indices(mirrored=mirrored)
    return counts[np.array(up + down, dtype=int)]


# ------------------------------------------------------------- classifier
def _fit_predict_cv(X, y, folds=5, seed=0):
    """Cross-validated predictions for every sample."""
    X = np.asarray(X, float)
    y = np.asarray(y, int)
    pred = np.empty_like(y)

    if _HAVE_SKLEARN:
        skf = StratifiedKFold(n_splits=folds, shuffle=True, random_state=seed)
        for tr, te in skf.split(X, y):
            # Standardise on the training fold only. Spike counts across
            # electrodes differ by an order of magnitude, and unscaled
            # features make the solver crawl without converging.
            mu = X[tr].mean(0)
            sd = X[tr].std(0) + 1e-9
            clf = LogisticRegression(max_iter=1000)
            clf.fit((X[tr] - mu) / sd, y[tr])
            pred[te] = clf.predict((X[te] - mu) / sd)
        return pred

    # Fallback: nearest class centroid on z-scored features. Weaker than
    # logistic regression, but it needs nothing beyond numpy and it is enough
    # to answer "is anything there at all".
    rng = np.random.default_rng(seed)
    idx = rng.permutation(len(y))
    for k in range(folds):
        te = idx[k::folds]
        tr = np.setdiff1d(idx, te)
        mu, sd = X[tr].mean(0), X[tr].std(0) + 1e-9
        Z, Zt = (X[tr] - mu) / sd, (X[te] - mu) / sd
        classes = np.unique(y[tr])
        cents = np.stack([Z[y[tr] == c].mean(0) for c in classes])
        d = ((Zt[:, None, :] - cents[None, :, :]) ** 2).sum(-1)
        pred[te] = classes[d.argmin(1)]
    return pred


def _confusion(y, pred, n_classes):
    m = np.zeros((n_classes, n_classes), dtype=int)
    for t, p in zip(y, pred):
        m[t, p] += 1
    return m


def _mutual_information_bits(conf):
    """I(true; predicted) in bits, from the confusion matrix."""
    n = conf.sum()
    if n == 0:
        return 0.0
    p = conf / n
    px = p.sum(1, keepdims=True)
    py = p.sum(0, keepdims=True)
    nz = p > 0
    return float((p[nz] * np.log2(p[nz] / (px @ py)[nz])).sum())


def evaluate(X, y, n_classes=None, shuffles=None, folds=5, seed=0):
    """Score how well level can be read out of decode-region activity.

    Returns a dict with accuracy, the shuffled-label null, a p-value, mutual
    information in bits, and the confusion matrix.
    """
    X = np.asarray(X, float)
    y = np.asarray(y, int)
    n_classes = n_classes or int(y.max()) + 1
    shuffles = config.PROBE_SHUFFLES if shuffles is None else shuffles

    if len(y) < folds * n_classes:
        raise ValueError(
            f"need at least {folds * n_classes} windows for {n_classes} levels "
            f"at {folds}-fold CV; got {len(y)}")

    pred = _fit_predict_cv(X, y, folds=folds, seed=seed)
    conf = _confusion(y, pred, n_classes)
    acc = float((pred == y).mean())
    mi = _mutual_information_bits(conf)

    rng = np.random.default_rng(seed + 1)
    null = np.empty(shuffles)
    for i in range(shuffles):
        ys = y.copy()
        rng.shuffle(ys)
        null[i] = (_fit_predict_cv(X, ys, folds=folds, seed=seed) == ys).mean()

    p_value = float((null >= acc).sum() + 1) / (shuffles + 1)

    return {
        "n_windows": int(len(y)),
        "n_levels": n_classes,
        "accuracy": acc,
        "chance_nominal": 1.0 / n_classes,
        "chance_shuffled_mean": float(null.mean()),
        "chance_shuffled_p95": float(np.percentile(null, 95)),
        "p_value": p_value,
        "mutual_info_bits": mi,
        "max_info_bits": math.log2(n_classes),
        "confusion": conf.tolist(),
        "classifier": "logistic" if _HAVE_SKLEARN else "nearest-centroid",
    }


def verdict(result, expect_chance=False):
    """One line a human can act on."""
    acc, p = result["accuracy"], result["p_value"]
    above = acc > result["chance_shuffled_p95"] and p < 0.05
    if expect_chance:
        return ("PASS - at chance, as a no-cells or rest run must be"
                if not above else
                "FAIL - decoding above chance with no cells. Stimulation "
                "artifact is reaching the decode region; fix before trusting "
                "anything else in this session.")
    return ("information reaches the decode region "
            f"({acc:.1%} vs {result['chance_shuffled_mean']:.1%} shuffled, "
            f"p={p:.3f}, {result['mutual_info_bits']:.2f} bits)"
            if above else
            "NOT above chance - the decode region cannot see the game state. "
            "Closed-loop play cannot work until this does.")


# ------------------------------------------------------------------ probe
def run_probe(backend, encoder, control, n_repeats=None, seed=0):
    """Open-loop probe: present every level equally often and score it.

    backend must provide stimulate_and_read(spec) -> length-60 spike counts.
    No game runs, no feedback is given, and level order is shuffled so slow
    drift cannot masquerade as decodability.
    """
    n_repeats = n_repeats or config.PROBE_REPEATS_PER_LEVEL
    order = [lv for lv in range(encoder.n_levels) for _ in range(n_repeats)]
    random.Random(seed).shuffle(order)

    X, y = [], []
    encoder.new_game()
    for lv in order:
        spec = encoder.encode(lv)
        counts = backend.stimulate_and_read(spec)
        X.append(features_from_window(counts, mirrored=control.mirrored))
        y.append(lv)

    result = evaluate(np.array(X), np.array(y), n_classes=encoder.n_levels, seed=seed)
    result["expect_chance"] = control.expects_chance
    result["verdict"] = verdict(result, expect_chance=control.expects_chance)
    return result


if __name__ == "__main__":
    rng = np.random.default_rng(0)
    n_lv, reps, n_feat = 6, 20, 28

    # a network that does carry the signal
    signal = rng.normal(size=(n_lv, n_feat)) * 1.2
    X, y = [], []
    for lv in range(n_lv):
        for _ in range(reps):
            X.append(signal[lv] + rng.normal(scale=1.0, size=n_feat))
            y.append(lv)
    good = evaluate(np.array(X), np.array(y), shuffles=50)
    print("with signal   :", verdict(good))

    # a network that does not
    Xn = rng.normal(size=(n_lv * reps, n_feat))
    yn = np.repeat(np.arange(n_lv), reps)
    bad = evaluate(Xn, yn, shuffles=50)
    print("no signal     :", verdict(bad))
    print("saline framing:", verdict(bad, expect_chance=True))

    assert good["accuracy"] > bad["accuracy"]
    assert bad["p_value"] > 0.01, bad["p_value"]
    print("decodability OK  (classifier:", good["classifier"] + ")")
