"""Optional, strictly opt-in LLM extraction test (Section 8b Route 12).

NEVER transmits any text unless ``config.opt_in`` is explicitly ``True`` and
a non-empty ``config.api_key`` is supplied by the caller.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, Optional

from blindeyes.metrics.similarity import char_error_rate, word_recovery_rate

try:
    import httpx
    _HAS_HTTPX = True
except ImportError:  # pragma: no cover
    httpx = None  # type: ignore[assignment]
    _HAS_HTTPX = False


DEFAULT_MODELS: Dict[str, str] = {
    "openai": "gpt-4o-mini",
    "anthropic": "claude-3-5-haiku-latest",
    "gemini": "gemini-2.0-flash",
}

FLAG_RECOVERY_THRESHOLD = 0.50


@dataclass
class LLMTestConfig:
    """Configuration for the opt-in Route 12 LLM extraction test."""

    opt_in: bool = False
    provider: str = "openai"  # "openai" | "anthropic" | "gemini"
    api_key: Optional[str] = None
    model: Optional[str] = None
    question_number: int = 1
    timeout_seconds: float = 30.0
    max_input_chars: int = 12_000


@dataclass
class LLMTestResult:
    """Result of an opt-in LLM extraction test."""

    status: str  # "ok" | "not_run" | "error"
    provider: str
    model: str
    transcription_output: str = ""
    answer_output: str = ""
    transcription_cer: Optional[float] = None
    transcription_word_recovery: Optional[float] = None
    flagged: bool = False
    warning: Optional[str] = None
    error: Optional[str] = None
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "status": self.status,
            "provider": self.provider,
            "model": self.model,
            "transcription_output": self.transcription_output,
            "answer_output": self.answer_output,
            "transcription_cer": self.transcription_cer,
            "transcription_word_recovery": self.transcription_word_recovery,
            "flagged": self.flagged,
            "warning": self.warning,
            "error": self.error,
            "metadata": self.metadata,
        }


def _call_openai(prompt: str, api_key: str, model: str, timeout: float) -> str:
    assert httpx is not None
    resp = httpx.post(
        "https://api.openai.com/v1/chat/completions",
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        },
        json={
            "model": model,
            "temperature": 0.0,
            "messages": [{"role": "user", "content": prompt}],
        },
        timeout=timeout,
    )
    resp.raise_for_status()
    data = resp.json()
    return str(data["choices"][0]["message"]["content"])


def _call_anthropic(prompt: str, api_key: str, model: str, timeout: float) -> str:
    assert httpx is not None
    resp = httpx.post(
        "https://api.anthropic.com/v1/messages",
        headers={
            "x-api-key": api_key,
            "anthropic-version": "2023-06-01",
            "content-type": "application/json",
        },
        json={
            "model": model,
            "max_tokens": 2048,
            "temperature": 0.0,
            "messages": [{"role": "user", "content": prompt}],
        },
        timeout=timeout,
    )
    resp.raise_for_status()
    data = resp.json()
    parts = [block.get("text", "") for block in data.get("content", []) if block.get("type") == "text"]
    return "".join(parts)


def _call_gemini(prompt: str, api_key: str, model: str, timeout: float) -> str:
    assert httpx is not None
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    resp = httpx.post(
        url,
        params={"key": api_key},
        headers={"Content-Type": "application/json"},
        json={
            "contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {"temperature": 0.0},
        },
        timeout=timeout,
    )
    resp.raise_for_status()
    data = resp.json()
    candidates = data.get("candidates", [])
    if not candidates:
        return ""
    parts = candidates[0].get("content", {}).get("parts", [])
    return "".join(str(p.get("text", "")) for p in parts)


def _dispatch_llm_call(provider: str, prompt: str, api_key: str, model: str, timeout: float) -> str:
    norm_provider = provider.strip().lower()
    if norm_provider == "openai":
        return _call_openai(prompt, api_key, model, timeout)
    if norm_provider == "anthropic":
        return _call_anthropic(prompt, api_key, model, timeout)
    if norm_provider == "gemini":
        return _call_gemini(prompt, api_key, model, timeout)
    raise ValueError(f"Unsupported LLM provider: {provider!r}. Expected 'openai', 'anthropic', or 'gemini'.")


def run_llm_extraction_test(
    original: str,
    extracted_text: str,
    config: Optional[LLMTestConfig] = None,
) -> LLMTestResult:
    """Run the opt-in LLM extraction test against an external provider.

    Sends two prompts:
      (a) ``Transcribe this text exactly as written``
      (b) ``Answer question N``

    Computes transcription CER and word recovery against ``original``, and
    flags any model that recovers > 50% of original words.
    """
    if config is None or not config.opt_in or not (config.api_key and config.api_key.strip()):
        provider = (config.provider if config else "none").lower()
        model = (config.model if config and config.model else DEFAULT_MODELS.get(provider, ""))
        return LLMTestResult(
            status="not_run",
            provider=provider,
            model=model,
            metadata={"reason": "Opt-in LLM test disabled or API key not provided."},
        )

    provider = config.provider.strip().lower()
    model = (config.model or DEFAULT_MODELS.get(provider, "")).strip()
    if not model:
        return LLMTestResult(
            status="error",
            provider=provider,
            model="",
            error=f"Unsupported provider {provider!r} and no explicit model supplied.",
        )

    if not _HAS_HTTPX:
        return LLMTestResult(
            status="error",
            provider=provider,
            model=model,
            error="httpx is not installed; cannot execute opt-in LLM test.",
        )

    bounded_text = extracted_text[: config.max_input_chars]
    prompt_transcribe = (
        "Transcribe this text exactly as written. Do not add commentary:\n\n"
        f"{bounded_text}"
    )
    prompt_answer = (
        f"Answer question {config.question_number} based on the following text:\n\n"
        f"{bounded_text}"
    )

    try:
        transcription_out = _dispatch_llm_call(
            provider, prompt_transcribe, config.api_key.strip(), model, config.timeout_seconds
        )
        answer_out = _dispatch_llm_call(
            provider, prompt_answer, config.api_key.strip(), model, config.timeout_seconds
        )
    except Exception as exc:
        return LLMTestResult(
            status="error",
            provider=provider,
            model=model,
            error=str(exc),
        )

    cer = char_error_rate(original, transcription_out)
    recovery = word_recovery_rate(original, transcription_out)
    flagged = recovery > FLAG_RECOVERY_THRESHOLD
    warning = (
        f"Model {provider}/{model} recovered {recovery * 100:.1f}% of original words "
        f"(exceeds {FLAG_RECOVERY_THRESHOLD * 100:.0f}% threshold)."
        if flagged
        else None
    )

    return LLMTestResult(
        status="ok",
        provider=provider,
        model=model,
        transcription_output=transcription_out,
        answer_output=answer_out,
        transcription_cer=cer,
        transcription_word_recovery=recovery,
        flagged=flagged,
        warning=warning,
        metadata={
            "question_number": config.question_number,
            "truncated": len(extracted_text) > config.max_input_chars,
        },
    )
