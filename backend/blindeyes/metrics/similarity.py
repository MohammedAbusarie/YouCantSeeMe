"""Text similarity, shingle/Winnowing, and word-recovery metrics for Blind Eyes."""

from __future__ import annotations

from bisect import bisect_left
from collections import Counter
from difflib import SequenceMatcher
import hashlib
import re
from typing import Dict, List, Sequence, Set, Tuple

try:
    from rapidfuzz import fuzz as _rf_fuzz
    from rapidfuzz.distance import Levenshtein as _rf_levenshtein
    _HAS_RAPIDFUZZ = True
except ImportError:  # pragma: no cover
    _HAS_RAPIDFUZZ = False


# Split on whitespace and standard punctuation, while intentionally keeping
# Unicode format/invisible characters (Cf, Mn) attached to the surrounding word
# so that inserting a zero-width character inside a word breaks the word token
# rather than artificially splitting it into shorter sub-tokens.
_WORD_SPLIT_RE = re.compile(
    r"[\s!\"#$%&'()*+,\-./:;<=>?@\[\\\]^_`{|}~«»“”‘’—–…·•¡¿§¶]+"
)
_ALNUM_RE = re.compile(r"[0-9A-Za-z]")


def _tokenize_recovery_words(text: str) -> List[str]:
    """Tokenize text into lowercased word tokens for word-recovery scoring.

    Preserves embedded invisible/format characters inside tokens so that
    `c\\u200bat` does NOT falsely split into `["c", "at"]`, while splitting on
    whitespace and standard punctuation.
    """
    if not text:
        return []
    raw_tokens = _WORD_SPLIT_RE.split(text.lower())
    return [tok for tok in raw_tokens if tok]


def _lcs_length(seq_a: Sequence[str], seq_b: Sequence[str]) -> int:
    """Compute exact Longest Common Subsequence length via Hunt-Szymanski."""
    if not seq_a or not seq_b:
        return 0

    # Map each token in seq_b to its positions in descending order
    positions: Dict[str, List[int]] = {}
    for idx, tok in enumerate(seq_b):
        positions.setdefault(tok, []).append(idx)
    for pos_list in positions.values():
        pos_list.reverse()

    tails: List[int] = []
    for tok in seq_a:
        pos_list = positions.get(tok)
        if not pos_list:
            continue
        for pos in pos_list:
            i = bisect_left(tails, pos)
            if i == len(tails):
                tails.append(pos)
            else:
                tails[i] = pos
    return len(tails)


def exact_match_rate(original: str, encoded: str) -> float:
    """Fraction of original whitespace-delimited words matching identically in order."""
    orig_words = original.split()
    enc_words = encoded.split()
    if not orig_words:
        return 1.0 if not enc_words else 0.0
    if not enc_words:
        return 0.0
    lcs = _lcs_length(orig_words, enc_words)
    return round(lcs / len(orig_words), 6)


def word_overlap(original: str, encoded: str) -> float:
    """Multiset Jaccard overlap of exact whitespace-delimited words."""
    c_orig = Counter(original.split())
    c_enc = Counter(encoded.split())
    if not c_orig and not c_enc:
        return 1.0
    union_count = sum((c_orig | c_enc).values())
    if union_count == 0:
        return 0.0
    inter_count = sum((c_orig & c_enc).values())
    return round(inter_count / union_count, 6)


def char_ngram_jaccard(original: str, encoded: str, n: int = 5) -> float:
    """Character n-gram (default 5-gram) Jaccard similarity."""
    if not original and not encoded:
        return 1.0
    if not original or not encoded:
        return 0.0

    def _ngrams(s: str) -> Set[str]:
        if len(s) < n:
            return {s}
        return {s[i : i + n] for i in range(len(s) - n + 1)}

    set_a = _ngrams(original)
    set_b = _ngrams(encoded)
    union = len(set_a | set_b)
    if union == 0:
        return 0.0
    return round(len(set_a & set_b) / union, 6)


def _hash64(shingle: str) -> int:
    """Deterministic 64-bit hash for a character shingle."""
    digest = hashlib.blake2b(shingle.encode("utf-8", errors="surrogatepass"), digest_size=8).digest()
    return int.from_bytes(digest, "big")


def _shingle_hashes(text: str, k: int = 5) -> List[int]:
    """Return ordered list of 64-bit hashes for all character k-grams."""
    if not text:
        return []
    if len(text) < k:
        return [_hash64(text)]
    return [_hash64(text[i : i + k]) for i in range(len(text) - k + 1)]


def winnowing_fingerprints(text: str, k: int = 5, w: int = 4) -> Set[int]:
    """Compute Schleimer-Wilkerson-Aiken (2003) Winnowing fingerprint set.

    Parameters
    ----------
    text:
        Input string.
    k:
        Shingle (k-gram) length (default 5).
    w:
        Window size (default 4). Guarantees every match of length >= k + w - 1
        shares at least one fingerprint.
    """
    hashes = _shingle_hashes(text, k=k)
    if not hashes:
        return set()
    if len(hashes) <= w:
        return {min(hashes)}

    fingerprints: Set[int] = set()
    prev_min_idx = -1
    for start in range(len(hashes) - w + 1):
        end = start + w
        # Select the rightmost minimum in window [start, end)
        min_val = hashes[start]
        min_idx = start
        for idx in range(start + 1, end):
            if hashes[idx] <= min_val:
                min_val = hashes[idx]
                min_idx = idx
        if min_idx != prev_min_idx:
            fingerprints.add(min_val)
            prev_min_idx = min_idx
    return fingerprints


# Deterministic MinHash permutation coefficients (64 permutations over Mersenne prime 2^61 - 1)
_MINHASH_PRIME = (1 << 61) - 1
_MINHASH_NUM_PERM = 64
_MINHASH_COEFFS: List[Tuple[int, int]] = [
    (
        ((i * 0x9E3779B97F4A7C15 + 0xBF58476D1CE4E5B9) % (_MINHASH_PRIME - 1)) + 1,
        (i * 0x94D049BB133111EB + 0x2545F4914F6CDD1D) % _MINHASH_PRIME,
    )
    for i in range(1, _MINHASH_NUM_PERM + 1)
]


def minhash_signature(shingle_hashes: Sequence[int]) -> List[int]:
    """Compute a deterministic 64-permutation MinHash signature over shingle hashes."""
    if not shingle_hashes:
        return []
    unique_hashes = set(shingle_hashes)
    sig: List[int] = []
    for a, b in _MINHASH_COEFFS:
        min_h = _MINHASH_PRIME
        for h in unique_hashes:
            val = (a * (h % _MINHASH_PRIME) + b) % _MINHASH_PRIME
            if val < min_h:
                min_h = val
        sig.append(min_h)
    return sig


def winnowing_shingle_similarity(
    original: str,
    encoded: str,
    k: int = 5,
    w: int = 4,
) -> float:
    """Text matching-detector style similarity combining Winnowing (k=5, w=4) and MinHash.

    Computes both authentic Winnowing fingerprint Jaccard similarity and
    64-permutation MinHash shingle similarity, returning the conservative
    maximum so similarity leakage is never under-reported.
    """
    if not original and not encoded:
        return 1.0
    if not original or not encoded:
        return 0.0

    fp_a = winnowing_fingerprints(original, k=k, w=w)
    fp_b = winnowing_fingerprints(encoded, k=k, w=w)
    union_fp = len(fp_a | fp_b)
    winnow_jaccard = (len(fp_a & fp_b) / union_fp) if union_fp else 0.0

    sig_a = minhash_signature(_shingle_hashes(original, k=k))
    sig_b = minhash_signature(_shingle_hashes(encoded, k=k))
    if sig_a and sig_b:
        matches = sum(1 for x, y in zip(sig_a, sig_b) if x == y)
        minhash_sim = matches / len(sig_a)
    else:
        minhash_sim = 0.0

    return round(max(winnow_jaccard, minhash_sim), 6)


def levenshtein_similarity(original: str, encoded: str) -> float:
    """Normalized Levenshtein similarity ratio in [0.0, 1.0]."""
    if not original and not encoded:
        return 1.0
    if not original or not encoded:
        return 0.0
    if _HAS_RAPIDFUZZ:
        return round(_rf_fuzz.ratio(original, encoded) / 100.0, 6)
    return round(SequenceMatcher(None, original, encoded).ratio(), 6)


def char_error_rate(original: str, encoded: str) -> float:
    """Character Error Rate: Levenshtein edit distance / max(1, len(original))."""
    if not original and not encoded:
        return 0.0
    denom = max(1, len(original))
    if _HAS_RAPIDFUZZ:
        dist = _rf_levenshtein.distance(original, encoded)
    else:
        # Fallback edit distance via SequenceMatcher opcodes
        sm = SequenceMatcher(None, original, encoded)
        dist = 0
        for tag, i1, i2, j1, j2 in sm.get_opcodes():
            if tag == "replace":
                dist += max(i2 - i1, j2 - j1)
            elif tag == "delete":
                dist += i2 - i1
            elif tag == "insert":
                dist += j2 - j1
    return round(dist / denom, 6)


def word_recovery_rate(original: str, target: str) -> float:
    """Share of original words (lowercased alphanumeric tokens) appearing intact,
    in order (LCS), in the target text.
    """
    orig_tokens = [t for t in _tokenize_recovery_words(original) if _ALNUM_RE.search(t)]
    if not orig_tokens:
        return 1.0 if not _tokenize_recovery_words(target) else 0.0
    target_tokens = _tokenize_recovery_words(target)
    if not target_tokens:
        return 0.0
    lcs = _lcs_length(orig_tokens, target_tokens)
    return round(lcs / len(orig_tokens), 6)


def compute_similarity_metrics(original: str, encoded: str) -> Dict[str, float]:
    """Compute the full Blind Eyes similarity metrics suite."""
    return {
        "exact_match_rate": exact_match_rate(original, encoded),
        "word_overlap": word_overlap(original, encoded),
        "char_ngram_jaccard": char_ngram_jaccard(original, encoded, n=5),
        "winnowing_shingle_similarity": winnowing_shingle_similarity(original, encoded, k=5, w=4),
        "levenshtein_similarity": levenshtein_similarity(original, encoded),
        "word_recovery_rate": word_recovery_rate(original, encoded),
        "char_error_rate": char_error_rate(original, encoded),
    }
