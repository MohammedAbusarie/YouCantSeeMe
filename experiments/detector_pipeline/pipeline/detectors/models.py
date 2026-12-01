"""Model-backed detectors: t2 perplexity, t3 curvature, t4 classifiers/ensembles.

Everything here is lazily imported and lazily loaded. ``available()`` only checks
that ``torch``/``transformers`` import; the weights are fetched on first
``score()`` call, into whatever ``HF_HOME`` points at (the job sets it inside the
pipeline root, so no shared cache is written).

Why these particular detectors: they span the three families that current
published detectors are built from -- conditional probability (perplexity),
probability curvature under perturbation (DetectGPT family), and supervised
classification (fine-tuned RoBERTa detectors). A proxy battery that is all one
family has correlated errors and its fusion adds nothing; that is exactly the
failure seen earlier when three lexical signals agreed with each other and none
agreed with the real detector.
"""

from __future__ import annotations

import math
import os
import statistics
from typing import Any, Dict, List, Optional, Sequence, Tuple

from .. import textio
from .base import BaseDetector


# --------------------------------------------------------------------------- #
# weight bookkeeping
# --------------------------------------------------------------------------- #


def _approx_weight_bytes(repo: str) -> int:
    """Coarse parameter-count table so the runner can budget before downloading."""
    table = {
        "gpt2": 548_000_000,
        "gpt2-medium": 1_500_000_000,
        "gpt2-large": 3_200_000_000,
        "gpt2-xl": 6_400_000_000,
        "distilgpt2": 350_000_000,
        "roberta-base": 500_000_000,
        "roberta-large": 1_400_000_000,
        "microsoft/deberta-v3-base": 700_000_000,
        "microsoft/deberta-v3-large": 1_700_000_000,
        "t5-small": 250_000_000,
    }
    return table.get(repo, 1_000_000_000)


def _lazy() -> Tuple[Any, Any, Any]:
    import torch  # noqa: F401
    from transformers import AutoModelForCausalLM, AutoTokenizer

    return torch, AutoModelForCausalLM, AutoTokenizer


class _LMDetector(BaseDetector):
    """Common loading logic for causal-LM detectors."""

    requires: Sequence[str] = ("torch", "transformers")
    model_id = "gpt2"
    max_tokens = 1024
    _cache: Dict[str, Tuple[Any, Any]] = {}

    def available(self) -> bool:
        try:
            import importlib.util

            return importlib.util.find_spec("torch") is not None and importlib.util.find_spec("transformers") is not None
        except Exception:  # noqa: BLE001
            return False

    def weight_bytes(self) -> int:
        return _approx_weight_bytes(self.model_id)

    def _load(self) -> Tuple[Any, Any, str]:
        torch, AutoModelForCausalLM, AutoTokenizer = _lazy()
        key = self.model_id
        if key not in _LMDetector._cache:
            tok = AutoTokenizer.from_pretrained(self.model_id)
            if tok.pad_token is None:
                tok.pad_token = tok.eos_token
            model = AutoModelForCausalLM.from_pretrained(self.model_id)
            model.eval()
            device = "cuda" if torch.cuda.is_available() else "cpu"
            model.to(device)
            _LMDetector._cache[key] = (model, tok)
        model, tok = _LMDetector._cache[key]
        device = next(model.parameters()).device.type
        return model, tok, device

    # -- shared numeric helpers ------------------------------------------- #

    def _token_nll(self, model, tok, device: str, text: str) -> Tuple[float, int]:
        torch, _, _ = _lazy()
        enc = tok(text, return_tensors="pt", truncation=True, max_length=self.max_tokens)
        ids = enc["input_ids"].to(device)
        if ids.shape[1] < 8:
            return (float("nan"), int(ids.shape[1]))
        with torch.no_grad():
            out = model(ids, labels=ids)
        return (float(out.loss.item()), int(ids.shape[1]))


class PerplexityDetector(_LMDetector):
    """Mean token NLL under a causal LM, expressed as perplexity.

    Low perplexity = the model finds the text unsurprising = machine-like. This is
    the oldest and weakest signal, kept because it is the reference the rest of
    the literature is calibrated against.
    """

    name = "ppl"
    family = "perplexity"
    tier = "t2"
    higher_means_more_machine = False
    cost_note = "one forward pass per 1024 tokens"

    def _run(self, text: str) -> tuple[Optional[float], Dict[str, Any]]:
        model, tok, device = self._load()
        nll, ntok = self._token_nll(model, tok, device, text)
        if math.isnan(nll):
            return None, {"tokens": ntok}
        return math.exp(min(20.0, nll)), {"tokens": ntok, "nll": nll}


class BurstinessPerplexityDetector(_LMDetector):
    """Standard deviation of sentence-level perplexity.

    The signal most humanizer tools attack: they push sentence-level surprise up
    and down deliberately. Measuring the *variance* rather than the mean makes the
    detector more robust to that manipulation than plain perplexity.
    """

    name = "ppl_sigma"
    family = "perplexity"
    tier = "t2"
    higher_means_more_machine = False
    cost_note = "one forward pass per sentence (batched by sentence)"

    def _run(self, text: str) -> tuple[Optional[float], Dict[str, Any]]:
        model, tok, device = self._load()
        sents = [s for s in textio.sentences(text) if textio.word_count(s) >= 6]
        if len(sents) < 4:
            return None, {"sentences": len(sents)}
        ppls: List[float] = []
        for s in sents[:60]:
            nll, _ = self._token_nll(model, tok, device, s)
            if not math.isnan(nll):
                ppls.append(math.exp(min(20.0, nll)))
        if len(ppls) < 4:
            return None, {"sentences": len(ppls)}
        return statistics.pstdev(ppls), {"sentences": len(ppls), "mean_ppl": statistics.fmean(ppls)}


class FastDetectGptDetector(_LMDetector):
    """Probability-curvature detector (Fast-DetectGPT style).

    For a text x and a sampling model, compare the conditional log-likelihood of
    the observed tokens with the average over K sampled continuations from the
    same model. Machine text sits closer to the model's own mode than human text
    does, so ``original - mean(sampled)`` is the criterion. Value is the negation
    of that ratio, so higher = more machine-like.

    Sampling is seeded: reruns must give the same number or the calibration table
    is worthless.
    """

    name = "fast_detectgpt"
    family = "curvature"
    tier = "t3"
    cost_note = "1 + K forward passes (default K=8), GPU strongly recommended"
    samples = 8
    seed = 1234

    def _run(self, text: str) -> tuple[Optional[float], Dict[str, Any]]:
        torch, _, _ = _lazy()
        model, tok, device = self._load()
        enc = tok(text, return_tensors="pt", truncation=True, max_length=512)
        ids = enc["input_ids"].to(device)
        if ids.shape[1] < 16:
            return None, {"tokens": int(ids.shape[1])}
        torch.manual_seed(self.seed)
        prefix_len = max(4, ids.shape[1] // 2)
        prefix = ids[:, :prefix_len]
        with torch.no_grad():
            base = model(ids, labels=ids).loss.item()
            gen = model.generate(
                prefix,
                max_new_tokens=ids.shape[1] - prefix_len,
                do_sample=True,
                top_p=0.95,
                temperature=0.8,
                num_return_sequences=self.samples,
                pad_token_id=tok.pad_token_id or tok.eos_token_id,
            )
            sampled = [model(seq.unsqueeze(0), labels=seq.unsqueeze(0)).loss.item() for seq in gen]
        mu = statistics.fmean(sampled)
        sd = statistics.pstdev(sampled) or 1e-6
        curvature = (mu - base) / sd
        return -curvature, {"base_nll": base, "sampled_mean_nll": mu, "sampled_sd": sd, "tokens": int(ids.shape[1])}


class ClassifierDetector(BaseDetector):
    """Generic supervised detector: a HF sequence classifier with an AI class.

    ``ai_label`` is the index (or label name substring) of the machine class; the
    registry knows the index for the two detectors used in this project.
    """

    requires: Sequence[str] = ("torch", "transformers")
    family = "classifier"
    tier = "t4"
    model_id = "roberta-base"
    ai_label: object = 1
    max_tokens = 512
    _cache: Dict[str, Tuple[Any, Any]] = {}

    def available(self) -> bool:
        try:
            import importlib.util

            return importlib.util.find_spec("torch") is not None and importlib.util.find_spec("transformers") is not None
        except Exception:  # noqa: BLE001
            return False

    def weight_bytes(self) -> int:
        return _approx_weight_bytes(self.model_id)

    def _load(self):
        torch, _, AutoTokenizer = _lazy()
        from transformers import AutoModelForSequenceClassification

        if self.model_id not in ClassifierDetector._cache:
            tok = AutoTokenizer.from_pretrained(self.model_id)
            model = AutoModelForSequenceClassification.from_pretrained(self.model_id)
            model.eval()
            device = "cuda" if torch.cuda.is_available() else "cpu"
            model.to(device)
            ClassifierDetector._cache[self.model_id] = (model, tok)
        model, tok = ClassifierDetector._cache[self.model_id]
        return model, tok, next(model.parameters()).device.type

    def _run(self, text: str) -> tuple[Optional[float], Dict[str, Any]]:
        torch, _, _ = _lazy()
        model, tok, device = self._load()
        enc = tok(text, return_tensors="pt", truncation=True, max_length=self.max_tokens)
        with torch.no_grad():
            logits = model(**{k: v.to(device) for k, v in enc.items()}).logits[0]
        probs = torch.softmax(logits, dim=-1).tolist()
        idx = self._resolve_label(model)
        return float(probs[idx]), {"probs": probs, "label_index": idx, "config_id": model.config.id2label.get(idx)}

    def _resolve_label(self, model) -> int:
        """Find the machine class by name; fall back to index 1 only if nothing matches."""
        id2label = getattr(model.config, "id2label", {}) or {}
        if isinstance(self.ai_label, str):
            needle = self.ai_label.lower()
            for idx, name in id2label.items():
                if needle in str(name).lower():
                    return int(idx)
            for idx, name in id2label.items():
                if any(k in str(name).lower() for k in ("fake", "machine", "chatgpt", "ai", "generated")):
                    return int(idx)
            return 1
        return int(self.ai_label)


class OpenAIDetector(ClassifierDetector):
    """roberta-base-openai-detector.

    Its config maps label 0 to ``fake`` and label 1 to ``real``, so the machine
    class must be found by name. Hard-coding index 1 would return P(human) and
    invert every downstream number.
    """

    name = "roberta_openai"
    model_id = "roberta-base-openai-detector"
    ai_label = "fake"
    cost_note = "one 512-token forward pass"


class ChatGptDetector(ClassifierDetector):
    """Hello-SimpleAI/chatgpt-detector-roberta: the machine class is named ChatGPT."""

    name = "roberta_chatgpt"
    model_id = "Hello-SimpleAI/chatgpt-detector-roberta"
    ai_label = "chatgpt"
    cost_note = "one 512-token forward pass"


class BinocularsDetector(BaseDetector):
    """Binoculars: ratio of perplexities from a performer/observer pair.

    Gated by ``BE_ENABLE_BINOCULARS=1`` because it costs two 7B-class models plus
    a long download. Formula: ``ppl(observer)/ppl(performer) < threshold`` means
    machine-ish; the value returned is the *negated* ratio so higher = machine.
    """

    requires: Sequence[str] = ("torch", "transformers")
    name = "binoculars"
    family = "ensemble"
    tier = "t4"
    cost_note = "two models resident (tens of GB); enable with BE_ENABLE_BINOCULARS=1"

    def available(self) -> bool:
        if os.environ.get("BE_ENABLE_BINOCULARS", "0") != "1":
            return False
        return super().available()

    def weight_bytes(self) -> int:
        return 30_000_000_000

    def _run(self, text: str) -> tuple[Optional[float], Dict[str, Any]]:
        performer = _LMDetector._cache.get("tiiuae/falcon-7b")
        raise NotImplementedError(
            "enable per-site: set BE_PERFORMER and BE_OBSERVER model ids and implement the pair forward pass"
        )
