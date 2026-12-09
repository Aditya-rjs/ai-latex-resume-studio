"""Gemini-powered LaTeX resume tailoring service with strict token optimization."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Callable, Optional

from google import genai

from .config import ALLOWED_MODEL_IDS, Settings
from .storage import Storage, compute_tailor_hash

SYSTEM_INSTRUCTION = (
    "You are an expert ATS resume optimizer and LaTeX editor. "
    "Return ONLY complete, compilable LaTeX matching the input document structure, "
    "with zero markdown fences and zero commentary.\n"
    "Rules:\n"
    "1. Preserve the exact LaTeX preamble, packages, custom macros, layout, dates, "
    "employers, job titles, degrees, and contact info from BASE_LATEX.\n"
    "2. Tailor summary, skills, and existing bullet points to naturally integrate "
    "relevant keywords, tools, and domain terms from COMPACTED_JD for >95 ATS match.\n"
    "3. Use crisp human phrasing (Action + Method/Tool + Impact). Never fabricate "
    "credentials, employers, or unsupported metrics, and avoid cliché buzzwords.\n"
    "4. Escape LaTeX specials (\\%, \\&, \\_, \\$, \\#) and keep all braces and "
    "environments strictly balanced.\n"
    "5. Strict 1-Page Fit: Keep every rewritten bullet concise and within +/-10% of "
    "the character count of its corresponding bullet in BASE_LATEX, avoiding 1-3 word "
    "orphan wrap lines so the compiled resume fits on the same single page without "
    "dropping ATS keywords."
)

_FENCE_START_RE = re.compile(r"^\s*```(?:latex|tex)?\s*\n?", re.IGNORECASE)
_FENCE_END_RE = re.compile(r"\n?\s*```\s*$")


class TailorServiceError(RuntimeError):
    """Raised when AI tailoring fails or configuration is invalid."""


@dataclass(frozen=True)
class TokenUsage:
    """Token accounting returned for each tailoring request."""

    input_tokens: int = 0
    output_tokens: int = 0
    thought_tokens: int = 0
    total_tokens: int = 0


@dataclass(frozen=True)
class TailorResult:
    """Output from a resume tailoring request."""

    working_tex: str
    model_id: str
    cache_hash: str
    cached: bool
    usage: TokenUsage


def _supports_sampling_temperature(model_id: str) -> bool:
    """Gemini 4 and 3.6+ deprecate temperature/top_p/top_k in favor of thinking_level."""
    modern_prefixes = ("gemini-4-", "gemini-3.6-", "gemini-3.7-", "gemini-3.8-")
    return not model_id.startswith(modern_prefixes)


def clean_latex_response(raw_output: str, base_tex: str) -> str:
    """Strip accidental markdown wrappers and validate LaTeX boundaries."""
    text = raw_output.strip()
    text = _FENCE_START_RE.sub("", text)
    text = _FENCE_END_RE.sub("", text).strip()

    if "\\documentclass" in base_tex and "\\documentclass" in text:
        doc_start = text.find("\\documentclass")
        if doc_start > 0:
            text = text[doc_start:]

    if "\\end{document}" in base_tex and "\\end{document}" in text:
        doc_end = text.rfind("\\end{document}")
        text = text[: doc_end + len("\\end{document}")]

    text = text.strip()
    if not text:
        raise TailorServiceError("Model returned an empty LaTeX response.")
    if "\\documentclass" in base_tex and "\\documentclass" not in text:
        raise TailorServiceError(
            "Model response omitted \\documentclass; rejected to protect resume structure."
        )
    if "\\end{document}" in base_tex and "\\end{document}" not in text:
        raise TailorServiceError(
            "Model response omitted \\end{document}; rejected incomplete LaTeX output."
        )
    return text


def _extract_usage(interaction: object) -> TokenUsage:
    usage = getattr(interaction, "usage", None)
    if usage is None:
        return TokenUsage()
    return TokenUsage(
        input_tokens=int(getattr(usage, "total_input_tokens", 0) or 0),
        output_tokens=int(getattr(usage, "total_output_tokens", 0) or 0),
        thought_tokens=int(getattr(usage, "total_thought_tokens", 0) or 0),
        total_tokens=int(getattr(usage, "total_tokens", 0) or 0),
    )


def tailor_resume(
    *,
    base_tex: str,
    compacted_jd: str,
    model_id: str,
    storage: Storage,
    settings: Settings,
    client_factory: Optional[Callable[[str], genai.Client]] = None,
) -> TailorResult:
    """Tailor locked base_tex against compacted_jd, returning cached result on hash hit."""
    if not base_tex.strip():
        raise TailorServiceError(
            "Base LaTeX is empty. Save your Base LaTeX before tailoring."
        )
    if not compacted_jd.strip():
        raise TailorServiceError("Compacted job description is empty.")

    selected_model = model_id.strip() or settings.default_model
    if selected_model not in ALLOWED_MODEL_IDS:
        allowed = ", ".join(ALLOWED_MODEL_IDS)
        raise TailorServiceError(
            f"Unsupported model '{selected_model}'. Choose one of: {allowed}."
        )

    cache_hash = compute_tailor_hash(base_tex, compacted_jd, selected_model)
    cached_entry = storage.get_cached_tailor(cache_hash)
    if cached_entry is not None:
        storage.save_working_tex(cached_entry.working_tex)
        return TailorResult(
            working_tex=cached_entry.working_tex,
            model_id=selected_model,
            cache_hash=cache_hash,
            cached=True,
            usage=TokenUsage(),
        )

    if not settings.gemini_api_key:
        raise TailorServiceError(
            "GEMINI_API_KEY is not configured. Add it to your .env file to tailor resumes."
        )

    client = (
        client_factory(settings.gemini_api_key)
        if client_factory
        else genai.Client(api_key=settings.gemini_api_key)
    )

    generation_config: dict[str, object] = {
        "thinking_level": settings.thinking_level,
        "max_output_tokens": settings.max_output_tokens,
    }
    if _supports_sampling_temperature(selected_model):
        generation_config["temperature"] = settings.temperature

    user_prompt = f"BASE_LATEX:\n{base_tex}\n\nCOMPACTED_JD:\n{compacted_jd}"

    try:
        interaction = client.interactions.create(
            model=selected_model,
            system_instruction=SYSTEM_INSTRUCTION,
            input=user_prompt,
            generation_config=generation_config,
            store=False,
        )
    except Exception as exc:
        raise TailorServiceError(f"Gemini API call failed: {exc}") from exc

    raw_output = interaction.output_text or ""
    cleaned_tex = clean_latex_response(raw_output, base_tex)
    usage = _extract_usage(interaction)

    storage.save_cached_tailor(
        cache_hash=cache_hash,
        model_id=selected_model,
        base_tex=base_tex,
        compacted_jd=compacted_jd,
        working_tex=cleaned_tex,
    )
    storage.save_working_tex(cleaned_tex)

    return TailorResult(
        working_tex=cleaned_tex,
        model_id=selected_model,
        cache_hash=cache_hash,
        cached=False,
        usage=usage,
    )
