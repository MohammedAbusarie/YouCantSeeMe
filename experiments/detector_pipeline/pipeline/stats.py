"""Deterministic statistics for the detector-reliability pipeline.

Standard library only -- no numpy, no scipy. The same module therefore runs on a
laptop, on a cluster login node and inside a compute allocation without a venv,
and every number it prints can be reproduced byte-for-byte.

The design goal is *measurement honesty*: every claim the pipeline emits has an
interval attached, and every interval is computed by an exact or explicitly
approximated method that is named in the docstring.

Unit-tested in ``tests/test_stats.py``.
"""

from __future__ import annotations

import math
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

# --------------------------------------------------------------------------- #
# Small helpers
# --------------------------------------------------------------------------- #


def clamp(x: float, lo: float, hi: float) -> float:
    return lo if x < lo else (hi if x > hi else x)


def mean(xs: Sequence[float]) -> float:
    return sum(xs) / len(xs) if xs else float("nan")


def pstdev(xs: Sequence[float]) -> float:
    if len(xs) < 2:
        return 0.0
    m = mean(xs)
    return math.sqrt(sum((x - m) ** 2 for x in xs) / len(xs))


def stdev(xs: Sequence[float]) -> float:
    if len(xs) < 2:
        return 0.0
    m = mean(xs)
    return math.sqrt(sum((x - m) ** 2 for x in xs) / (len(xs) - 1))


def zscore(xs: Sequence[float]) -> List[float]:
    """Standardise; a constant vector becomes all zeros instead of NaN."""
    m = mean(xs)
    s = stdev(xs)
    if not s or math.isnan(s):
        return [0.0] * len(xs)
    return [(x - m) / s for x in xs]


def quantile(xs: Sequence[float], q: float) -> float:
    """Linear-interpolation quantile (Hyndman-Fan type 7, same as R's default)."""
    if not xs:
        return float("nan")
    s = sorted(xs)
    if len(s) == 1:
        return s[0]
    h = (len(s) - 1) * clamp(q, 0.0, 1.0)
    lo = int(math.floor(h))
    hi = min(lo + 1, len(s) - 1)
    return s[lo] + (h - lo) * (s[hi] - s[lo])


# --------------------------------------------------------------------------- #
# Binomial / beta machinery
# --------------------------------------------------------------------------- #


def binom_pmf(k: int, n: int, p: float) -> float:
    if k < 0 or k > n:
        return 0.0
    if p <= 0.0:
        return 1.0 if k == 0 else 0.0
    if p >= 1.0:
        return 1.0 if k == n else 0.0
    return math.comb(n, k) * (p ** k) * ((1.0 - p) ** (n - k))


def binom_cdf(k: int, n: int, p: float) -> float:
    """P(X <= k) exactly, by summation (n stays small in this project)."""
    if k < 0:
        return 0.0
    if k >= n:
        return 1.0
    return min(1.0, sum(binom_pmf(i, n, p) for i in range(0, k + 1)))


def binom_sf(k: int, n: int, p: float) -> float:
    """P(X >= k) exactly."""
    if k <= 0:
        return 1.0
    if k > n:
        return 0.0
    return min(1.0, sum(binom_pmf(i, n, p) for i in range(k, n + 1)))


def wilson_interval(k: int, n: int, z: float = 1.959963984540054) -> Tuple[float, float]:
    """Wilson score interval for a binomial proportion (no continuity correction)."""
    if n <= 0:
        return (0.0, 1.0)
    p = k / n
    d = 1.0 + z * z / n
    centre = (p + z * z / (2 * n)) / d
    half = (z / d) * math.sqrt(max(0.0, p * (1 - p) / n + z * z / (4 * n * n)))
    return (clamp(centre - half, 0.0, 1.0), clamp(centre + half, 0.0, 1.0))


def clopper_pearson(k: int, n: int, alpha: float = 0.05) -> Tuple[float, float]:
    """Exact (Clopper-Pearson) two-sided interval by bisection on the binomial."""
    if n <= 0:
        return (0.0, 1.0)
    lo = 0.0
    if k > 0:
        lo_a, lo_b = 0.0, k / n
        for _ in range(200):
            mid = (lo_a + lo_b) / 2
            if binom_sf(k, n, mid) < alpha / 2:  # too improbable -> move up
                lo_a = mid
            else:
                lo_b = mid
        lo = (lo_a + lo_b) / 2
    hi = 1.0
    if k < n:
        hi_a, hi_b = k / n, 1.0
        for _ in range(200):
            mid = (hi_a + hi_b) / 2
            if binom_cdf(k, n, mid) < alpha / 2:  # too few successes to be plausible
                hi_b = mid
            else:
                hi_a = mid
        hi = (hi_a + hi_b) / 2
    return (clamp(lo, 0.0, 1.0), clamp(hi, 0.0, 1.0))


def all_pass_lower_bound(n: int, alpha: float = 0.05) -> float:
    """One-sided lower confidence bound on theta given n passes out of n.

    Closed form of the Clopper-Pearson lower limit when k == n:  alpha ** (1/n).
    This is the number that answers "how many clean scans certify 90 %?".
    """
    if n <= 0:
        return 0.0
    return alpha ** (1.0 / n)


def cert_scans(target: float, alpha: float = 0.05) -> int:
    """Fewest all-pass scans whose lower bound reaches ``target``."""
    if not 0.0 < target < 1.0:
        raise ValueError("target must be in (0,1)")
    n = max(1, int(math.ceil(math.log(alpha) / math.log(target))))
    while all_pass_lower_bound(n, alpha) < target:
        n += 1
    return n


def cert_scans_with_failures(
    target: float, alpha: float = 0.05, max_failures: int = 0
) -> Dict[int, Dict[str, float]]:
    """For each tolerated number of failed scans, how many scans are needed.

    ``{0: {scans: 29, lower: 0.902}, 1: {...}}``. Tolerating failures never makes
    the experiment cheaper -- it makes it longer but more forgiving of bad luck,
    which matters because every real scan is expensive and slightly noisy.
    """
    out: Dict[int, Dict[str, float]] = {}
    for f in range(0, max_failures + 1):
        n = f
        while True:
            n += 1
            lo = clopper_pearson(n - f, n, alpha * 2)[0] if n > f else 0.0
            if lo >= target:
                out[f] = {"scans": float(n), "lower_bound": lo}
                break
            if n > 5000:
                out[f] = {"scans": float("inf"), "lower_bound": 0.0}
                break
    return out


def _betacf(a: float, b: float, x: float, itmax: int = 300, eps: float = 3e-14) -> float:
    """Continued fraction for the incomplete beta (modified Lentz)."""
    tiny = 1e-300
    qab, qap, qam = a + b, a + 1.0, a - 1.0
    c = 1.0
    d = 1.0 - qab * x / qap
    if abs(d) < tiny:
        d = tiny
    d = 1.0 / d
    h = d
    for m in range(1, itmax + 1):
        m2 = 2 * m
        aa = m * (b - m) * x / ((qam + m2) * (a + m2))
        d = 1.0 + aa * d
        if abs(d) < tiny:
            d = tiny
        c = 1.0 + aa / c
        if abs(c) < tiny:
            c = tiny
        d = 1.0 / d
        h *= d * c
        aa = -(a + m) * (qab + m) * x / ((a + m2) * (qap + m2))
        d = 1.0 + aa * d
        if abs(d) < tiny:
            d = tiny
        c = 1.0 + aa / c
        if abs(c) < tiny:
            c = tiny
        d = 1.0 / d
        de = d * c
        h *= de
        if abs(de - 1.0) < eps:
            break
    return h


def beta_cdf(x: float, a: float, b: float) -> float:
    """Regularised incomplete beta I_x(a,b)."""
    if x <= 0.0:
        return 0.0
    if x >= 1.0:
        return 1.0
    ln_bt = (
        math.lgamma(a + b)
        - math.lgamma(a)
        - math.lgamma(b)
        + a * math.log(x)
        + b * math.log(1.0 - x)
    )
    bt = math.exp(ln_bt)
    if x < (a + 1.0) / (a + b + 2.0):
        return bt * _betacf(a, b, x) / a
    return 1.0 - bt * _betacf(b, a, 1.0 - x) / b


def beta_quantile(p: float, a: float, b: float) -> float:
    lo, hi = 0.0, 1.0
    for _ in range(200):
        mid = (lo + hi) / 2
        if beta_cdf(mid, a, b) < p:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2


def beta_binom_posterior(
    k: int, n: int, a: float = 0.5, b: float = 0.5, alpha: float = 0.05
) -> Dict[str, float]:
    """Posterior over the pass rate after k passes in n scans.

    Jeffreys prior Beta(1/2, 1/2) by default: it is the reference prior for a
    binomial proportion and yields intervals with nominal coverage at small n,
    which is exactly the regime here (n is in the tens, not the thousands).
    """
    A, B = a + k, b + (n - k)
    return {
        "mean": A / (A + B),
        "lo": beta_quantile(alpha / 2, A, B),
        "hi": beta_quantile(1 - alpha / 2, A, B),
        "n": n,
        "passes": k,
    }


def posterior_prob_above(k: int, n: int, threshold: float, a: float = 0.5, b: float = 0.5) -> float:
    """P(theta > threshold | data), the quantity the stopping rule uses."""
    A, B = a + k, b + (n - k)
    return 1.0 - beta_cdf(threshold, A, B)


def sequential_verdict(
    k: int,
    n: int,
    p0: float = 0.20,
    target: float = 0.90,
    hi_conf: float = 0.95,
    lo_conf: float = 0.05,
    max_scans: int = 40,
) -> Dict[str, object]:
    """Beta-binomial stopping rule for real detector scans.

    A *pass* is "the percentage was suppressed (below the detector's threshold) and
    no integrity flag fired". ``target`` is the pass rate we claim; ``p0`` is the
    rate we consider unacceptable, so the two decisions are:

    * ``certified`` -- P(pass rate > ``target`` | data) >= ``hi_conf``;
    * ``rejected``  -- P(pass rate > ``p0``     | data) <= ``lo_conf``.

    Both are read off the same Beta(Jeffreys) posterior, so the rule is consistent
    and needs no look-up table.
    """
    p_target = posterior_prob_above(k, n, target)
    p_floor = posterior_prob_above(k, n, p0)
    posterior = beta_binom_posterior(k, n)
    if n == 0:
        decision = "continue"
    elif p_target >= hi_conf:
        decision = "certified"
    elif p_floor <= lo_conf:
        decision = "rejected"
    else:
        decision = "continue"
    return {
        "decision": decision,
        "n": n,
        "passes": k,
        "pass_rate": (k / n) if n else float("nan"),
        "p_above_target": p_target,
        "p_above_floor": p_floor,
        "posterior": posterior,
        "wilson": wilson_interval(k, n),
        "exhausted": n >= max_scans,
        "scans_left_hint": max(0, cert_scans(target) - n),
    }


# --------------------------------------------------------------------------- #
# Normal / rank statistics
# --------------------------------------------------------------------------- #


def normal_cdf(z: float) -> float:
    return 0.5 * (1.0 + math.erf(z / math.sqrt(2.0)))


def normal_ppf(p: float) -> float:
    """Acklam's rational approximation to the inverse normal CDF (|err| < 1.15e-9)."""
    if not 0.0 < p < 1.0:
        return float("-inf") if p <= 0 else float("inf")
    a = [
        -3.969683028665376e01, 2.209460984245205e02, -2.759285104469687e02,
        1.383577518672690e02, -3.066479806614716e01, 2.506628277459239e00,
    ]
    b = [
        -5.447609879822406e01, 1.615858368580409e02, -1.556989798598866e02,
        6.680131188771972e01, -1.328068155288572e01,
    ]
    c = [
        -7.784894002430293e-03, -3.223964580411365e-01, -2.400758277161838e00,
        -2.549732539343734e00, 4.374664141464968e00, 2.938163982698783e00,
    ]
    d = [
        7.784695709041462e-03, 3.224671290700398e-01, 2.445134137142996e00,
        3.754408661907416e00,
    ]
    plow, phigh = 0.02425, 1 - 0.02425
    if p < plow:
        q = math.sqrt(-2 * math.log(p))
        return (((((c[0] * q + c[1]) * q + c[2]) * q + c[3]) * q + c[4]) * q + c[5]) / (
            (((d[0] * q + d[1]) * q + d[2]) * q + d[3]) * q + 1
        )
    if p > phigh:
        q = math.sqrt(-2 * math.log(1 - p))
        return -(((((c[0] * q + c[1]) * q + c[2]) * q + c[3]) * q + c[4]) * q + c[5]) / (
            (((d[0] * q + d[1]) * q + d[2]) * q + d[3]) * q + 1
        )
    q = p - 0.5
    r = q * q
    return (((((a[0] * r + a[1]) * r + a[2]) * r + a[3]) * r + a[4]) * r + a[5]) * q / (
        ((((b[0] * r + b[1]) * r + b[2]) * r + b[3]) * r + b[4]) * r + 1
    )


def auc(scores: Sequence[float], labels: Sequence[int]) -> float:
    """Rank AUC (Mann-Whitney U) with tie averaging; 0.5 = chance."""
    pairs = sorted(zip(scores, labels), key=lambda kv: kv[0])
    n_pos = sum(1 for _, y in pairs if y)
    n_neg = len(pairs) - n_pos
    if n_pos == 0 or n_neg == 0:
        return float("nan")
    rank_sum = 0.0
    i = 0
    while i < len(pairs):
        j = i
        while j + 1 < len(pairs) and pairs[j + 1][0] == pairs[i][0]:
            j += 1
        avg_rank = (i + j) / 2.0 + 1.0
        for k in range(i, j + 1):
            if pairs[k][1]:
                rank_sum += avg_rank
        i = j + 1
    return (rank_sum - n_pos * (n_pos + 1) / 2.0) / (n_pos * n_neg)


def auc_ci(scores: Sequence[float], labels: Sequence[int], alpha: float = 0.05) -> Tuple[float, float]:
    """Hanley-McNeil standard error for the AUC, normal interval."""
    a = auc(scores, labels)
    n_pos = sum(1 for y in labels if y)
    n_neg = len(labels) - n_pos
    if math.isnan(a) or n_pos < 2 or n_neg < 2:
        return (float("nan"), float("nan"))
    q1 = a / (2 - a)
    q2 = 2 * a * a / (1 + a)
    var = (
        a * (1 - a)
        + (n_pos - 1) * (q1 - a * a)
        + (n_neg - 1) * (q2 - a * a)
    ) / (n_pos * n_neg)
    se = math.sqrt(max(0.0, var))
    z = normal_ppf(1 - alpha / 2)
    return (clamp(a - z * se, 0.0, 1.0), clamp(a + z * se, 0.0, 1.0))


def tpr_at_fpr(
    scores: Sequence[float], labels: Sequence[int], fpr: float = 0.05
) -> Dict[str, float]:
    """Operating point a detector can actually reach at a fixed false-positive rate.

    This is the metric that matters for a proxy: Turnitin suppresses AI below
    its own threshold, so a proxy is only useful if it keeps its false-flag rate
    on *known human* text near zero at the threshold we intend to use.
    """
    neg = sorted((s for s, y in zip(scores, labels) if not y), reverse=True)
    pos = [s for s, y in zip(scores, labels) if y]
    if not neg or not pos:
        return {"threshold": float("nan"), "tpr": float("nan"), "fpr": float("nan")}
    allowed = int(math.floor(fpr * len(neg)))
    threshold = neg[allowed] if allowed < len(neg) else neg[-1]
    tp = sum(1 for s in pos if s >= threshold)
    fp = sum(1 for s in neg if s > threshold)
    return {
        "threshold": threshold,
        "tpr": tp / len(pos),
        "fpr": fp / len(neg),
    }


def wilcoxon_signed_rank(diffs: Sequence[float]) -> Dict[str, float]:
    """Exact two-sided signed-rank test for paired differences.

    Zeros are dropped (Wilcoxon's original treatment); ties share average ranks.
    The null distribution is computed exactly by a DP over rank sums for
    n <= 24, and by normal approximation above that.
    """
    d = [x for x in diffs if x != 0]
    n = len(d)
    if n == 0:
        return {"n": 0, "w_plus": 0.0, "p": 1.0, "method": "empty"}
    order = sorted(range(n), key=lambda i: abs(d[i]))
    ranks = [0.0] * n
    i = 0
    while i < n:
        j = i
        while j + 1 < n and abs(d[order[j + 1]]) == abs(d[order[i]]):
            j += 1
        avg = (i + j) / 2.0 + 1.0
        for k in range(i, j + 1):
            ranks[order[k]] = avg
        i = j + 1
    w_plus = sum(r for r, x in zip(ranks, d) if x > 0)
    w_minus = sum(ranks) - w_plus

    if n <= 24:
        # counts[s] = number of sign assignments summing to s (each rank used once)
        counts = [0] * (int(sum(ranks)) + 1)
        counts[0] = 1
        for r in ranks:
            ri = int(round(r))
            for s in range(len(counts) - 1, ri - 1, -1):
                counts[s] += counts[s - ri]
        total = 2 ** n
        lo = int(round(min(w_plus, w_minus)))
        p_le = sum(counts[: lo + 1]) / total
        p = min(1.0, 2 * p_le)
        method = "exact"
    else:
        mu = n * (n + 1) / 4.0
        sigma = math.sqrt(n * (n + 1) * (2 * n + 1) / 24.0)
        z = (min(w_plus, w_minus) - mu + 0.5) / sigma
        p = min(1.0, 2 * normal_cdf(z))
        method = "normal"
    return {"n": n, "w_plus": w_plus, "p": p, "method": method}


def sign_test(diffs: Sequence[float]) -> Dict[str, float]:
    pos = sum(1 for x in diffs if x > 0)
    n = sum(1 for x in diffs if x != 0)
    if n == 0:
        return {"n": 0, "pos": 0, "p": 1.0}
    k = min(pos, n - pos)
    return {"n": n, "pos": pos, "p": min(1.0, 2 * binom_cdf(k, n, 0.5))}


def cohens_dz(diffs: Sequence[float]) -> float:
    s = stdev(diffs)
    return mean(diffs) / s if s else 0.0


def min_detectable_dz(n: int, alpha: float = 0.05, power: float = 0.8) -> float:
    """Smallest paired effect detectable with n documents (two-sided, normal)."""
    if n <= 0:
        return float("inf")
    return (normal_ppf(1 - alpha / 2) + normal_ppf(power)) / math.sqrt(n)


def required_n_dz(dz: float, alpha: float = 0.05, power: float = 0.8) -> int:
    if dz <= 0:
        return -1
    k = (normal_ppf(1 - alpha / 2) + normal_ppf(power)) / dz
    return int(math.ceil(k * k))


def cohens_kappa(a: Sequence[int], b: Sequence[int]) -> float:
    if len(a) != len(b) or not a:
        return float("nan")
    n = len(a)
    po = sum(1 for x, y in zip(a, b) if x == y) / n
    pa, pb = sum(a) / n, sum(b) / n
    pe = pa * pb + (1 - pa) * (1 - pb)
    return (po - pe) / (1 - pe) if pe < 1 else float("nan")


def holm(pvals: Sequence[float]) -> List[float]:
    """Holm-Bonferroni adjusted p-values, same order as the input."""
    m = len(pvals)
    order = sorted(range(m), key=lambda i: pvals[i])
    adj = [0.0] * m
    running = 0.0
    for rank, idx in enumerate(order):
        val = min(1.0, (m - rank) * pvals[idx])
        running = max(running, val)
        adj[idx] = running
    return adj


# --------------------------------------------------------------------------- #
# Isotonic calibration (pool-adjacent-violators) and conformal prediction
# --------------------------------------------------------------------------- #


def pava(y: Sequence[float], w: Optional[Sequence[float]] = None) -> List[float]:
    """Pool-adjacent-violators: least-squares non-decreasing fit, equal weights by default."""
    ys = list(y)
    ws = list(w) if w is not None else [1.0] * len(ys)
    blocks: List[List[float]] = []  # [value, weight, count]
    for v, ww in zip(ys, ws):
        blocks.append([v, ww, 1.0])
        while len(blocks) > 1 and blocks[-2][0] > blocks[-1][0]:
            v2, w2, c2 = blocks.pop()
            v1, w1, c1 = blocks.pop()
            tw = w1 + w2
            blocks.append([(v1 * w1 + v2 * w2) / tw, tw, c1 + c2])
    out: List[float] = []
    for v, _, cnt in blocks:
        out.extend([v] * int(round(cnt)))
    return out


def isotonic_calibration(scores: Sequence[float], targets: Sequence[float]) -> Dict[str, object]:
    """Monotone map from a proxy score onto the observed Turnitin AI percentage.

    Returns the fitted knots so the map can be applied to future scores without
    re-fitting, plus the residual scale used for the prediction band.
    """
    if len(scores) != len(targets) or not scores:
        raise ValueError("scores and targets must be non-empty and equal length")
    order = sorted(range(len(scores)), key=lambda i: scores[i])
    xs = [scores[i] for i in order]
    ys = [targets[i] for i in order]
    fitted = pava(ys)
    knots_x: List[float] = []
    knots_y: List[float] = []
    for x, y in zip(xs, fitted):
        if knots_x and abs(x - knots_x[-1]) < 1e-12:
            knots_y[-1] = y
        else:
            knots_x.append(x)
            knots_y.append(y)
    resid = [t - f for t, f in zip(ys, fitted)]
    return {
        "x": knots_x,
        "y": knots_y,
        "residual_sd": stdev(resid) if len(resid) > 1 else 0.0,
        "n": len(scores),
        "monotone_violations": sum(1 for a, b in zip(knots_y, knots_y[1:]) if b < a),
    }


def apply_isotonic(cal: Dict[str, object], score: float) -> float:
    xs: List[float] = cal["x"]  # type: ignore[assignment]
    ys: List[float] = cal["y"]  # type: ignore[assignment]
    if not xs:
        return float("nan")
    if score <= xs[0]:
        return ys[0]
    if score >= xs[-1]:
        return ys[-1]
    for i in range(1, len(xs)):
        if score <= xs[i]:
            span = xs[i] - xs[i - 1]
            t = 0.0 if span == 0 else (score - xs[i - 1]) / span
            return ys[i - 1] + t * (ys[i] - ys[i - 1])
    return ys[-1]


def conformal_quantile(scores: Sequence[float], alpha: float = 0.05) -> float:
    """Split-conformal threshold: the ceil((n+1)(1-alpha))-th smallest score."""
    if not scores:
        return float("inf")
    s = sorted(scores)
    k = int(math.ceil((len(s) + 1) * (1 - alpha)))
    return s[min(k, len(s)) - 1]


# --------------------------------------------------------------------------- #
# Tiny linear algebra + logistic regression (IRLS with ridge)
# --------------------------------------------------------------------------- #


def solve(A: List[List[float]], b: List[float]) -> List[float]:
    """Gaussian elimination with partial pivoting for small dense systems."""
    n = len(A)
    M = [row[:] + [b[i]] for i, row in enumerate(A)]
    for col in range(n):
        piv = max(range(col, n), key=lambda r: abs(M[r][col]))
        if abs(M[piv][col]) < 1e-12:
            continue
        M[col], M[piv] = M[piv], M[col]
        pv = M[col][col]
        for r in range(col + 1, n):
            f = M[r][col] / pv
            if f:
                for c in range(col, n + 1):
                    M[r][c] -= f * M[col][c]
    x = [0.0] * n
    for r in range(n - 1, -1, -1):
        if abs(M[r][r]) < 1e-12:
            continue
        acc = M[r][n] - sum(M[r][c] * x[c] for c in range(r + 1, n))
        x[r] = acc / M[r][r]
    return x


def sigmoid(z: float) -> float:
    if z >= 0:
        return 1.0 / (1.0 + math.exp(-z))
    e = math.exp(z)
    return e / (1.0 + e)


def logit(p: float) -> float:
    p = clamp(p, 1e-9, 1 - 1e-9)
    return math.log(p / (1 - p))


def logistic_fit(
    X: Sequence[Sequence[float]],
    y: Sequence[int],
    l2: float = 1.0,
    iters: int = 60,
    standardise: bool = True,
) -> Dict[str, object]:
    """Ridge-penalised logistic regression via IRLS; intercept is not penalised.

    ``standardise=True`` z-scores each column first and returns the centre/scale
    so the model can be applied to fresh rows identically.
    """
    if not X or len(X) != len(y):
        raise ValueError("X and y must be non-empty and equal length")
    k = len(X[0])
    cols = [[row[j] for row in X] for j in range(k)]
    if standardise:
        centres = [mean(c) for c in cols]
        scales = [stdev(c) or 1.0 for c in cols]
    else:
        centres = [0.0] * k
        scales = [1.0] * k
    Z = [[1.0] + [(row[j] - centres[j]) / scales[j] for j in range(k)] for row in X]
    w = [0.0] * (k + 1)
    for _ in range(iters):
        g = [0.0] * (k + 1)
        H = [[0.0] * (k + 1) for _ in range(k + 1)]
        for row, target in zip(Z, y):
            p = sigmoid(sum(wi * zi for wi, zi in zip(w, row)))
            r = p - target
            s = max(p * (1 - p), 1e-6)
            for a in range(k + 1):
                g[a] += r * row[a]
                for b_ in range(k + 1):
                    H[a][b_] += s * row[a] * row[b_]
        for a in range(1, k + 1):
            g[a] += l2 * w[a]
            H[a][a] += l2
        for a in range(k + 1):
            H[a][a] += 1e-9
        step = solve(H, g)
        w = [wi - si for wi, si in zip(w, step)]
        if max(abs(s) for s in step) < 1e-8:
            break
    return {"coef": w, "centres": centres, "scales": scales, "l2": l2}


def logistic_predict(model: Dict[str, object], row: Sequence[float]) -> float:
    w: List[float] = model["coef"]  # type: ignore[assignment]
    centres: List[float] = model["centres"]  # type: ignore[assignment]
    scales: List[float] = model["scales"]  # type: ignore[assignment]
    z = w[0]
    for j, v in enumerate(row):
        z += w[j + 1] * ((v - centres[j]) / scales[j])
    return sigmoid(z)


def brier(y: Sequence[int], p: Sequence[float]) -> float:
    return mean([(pi - yi) ** 2 for pi, yi in zip(p, y)]) if y else float("nan")


def log_loss(y: Sequence[int], p: Sequence[float]) -> float:
    if not y:
        return float("nan")
    return -mean([yi * math.log(clamp(pi, 1e-9, 1)) + (1 - yi) * math.log(clamp(1 - pi, 1e-9, 1)) for pi, yi in zip(p, y)])


def spearman(x: Sequence[float], y: Sequence[float]) -> float:
    if len(x) != len(y) or len(x) < 3:
        return float("nan")
    rx = _ranks(x)
    ry = _ranks(y)
    mx, my = mean(rx), mean(ry)
    num = sum((a - mx) * (b - my) for a, b in zip(rx, ry))
    den = math.sqrt(sum((a - mx) ** 2 for a in rx) * sum((b - my) ** 2 for b in ry))
    return num / den if den else float("nan")


def _ranks(xs: Sequence[float]) -> List[float]:
    order = sorted(range(len(xs)), key=lambda i: xs[i])
    ranks = [0.0] * len(xs)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and xs[order[j + 1]] == xs[order[i]]:
            j += 1
        avg = (i + j) / 2.0 + 1.0
        for k in range(i, j + 1):
            ranks[order[k]] = avg
        i = j + 1
    return ranks


def bootstrap_ci(
    values: Sequence[float],
    stat,
    n_boot: int = 2000,
    alpha: float = 0.05,
    seed: int = 20240501,
) -> Tuple[float, float]:
    """Percentile bootstrap with a deterministic LCG (reproducible without numpy)."""
    import random as _random

    rng = _random.Random(seed)
    n = len(values)
    if n < 3:
        return (float("nan"), float("nan"))
    stats = []
    for _ in range(n_boot):
        sample = [values[rng.randrange(n)] for _ in range(n)]
        stats.append(stat(sample))
    return (quantile(stats, alpha / 2), quantile(stats, 1 - alpha / 2))
