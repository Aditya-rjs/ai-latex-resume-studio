"""Multi-format Job Description (JD) ingestion and deterministic token-saving compaction."""

from __future__ import annotations

import base64
import hashlib
import io
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

from docx import Document
from google import genai
from pypdf import PdfReader

from .storage import Storage

TEXT_EXTENSIONS = {".txt", ".md"}
PDF_EXTENSIONS = {".pdf"}
DOCX_EXTENSIONS = {".docx"}
IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png"}
SUPPORTED_EXTENSIONS = TEXT_EXTENSIONS | PDF_EXTENSIONS | DOCX_EXTENSIONS | IMAGE_EXTENSIONS

IMAGE_MIME_TYPES = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
}

_BOILERPLATE_HEADING_RE = re.compile(
    r"^\s*(?:#{1,4}\s*)?(?:"
    r"about\s+(?:us|the\s+company|our\s+company|team)|"
    r"who\s+we\s+are|"
    r"our\s+(?:mission|vision|values|culture|story)|"
    r"company\s+(?:overview|culture|benefits)|"
    r"benefits(?:\s+(?:&|and)\s+perks)?|"
    r"perks(?:\s+(?:&|and)\s+benefits)?|"
    r"what\s+we\s+offer|"
    r"compensation(?:\s+(?:&|and)\s+benefits)?|"
    r"why\s+(?:join\s+us|work\s+(?:with|for)\s+us)|"
    r"equal\s+(?:opportunity|employment)\b.*|"
    r"eeo\b.*|"
    r"diversity(?:\s*(?:,|&|and)\s*inclusion|\s+statement)?|"
    r"accommodations?(?:\s+for\s+applicants)?|"
    r"applicant\s+privacy\b.*|"
    r"legal\s+(?:notice|disclaimer)"
    r")\s*:?\s*$",
    re.IGNORECASE,
)

_RELEVANT_HEADING_RE = re.compile(
    r"^\s*(?:#{1,4}\s*)?(?:"
    r"(?:job|role|position)\s*(?:summary|overview|description|title)?|"
    r"(?:key\s+|core\s+|primary\s+)?responsibilities|"
    r"what\s+you(?:'ll|\s+will)\s+(?:do|own|build)|"
    r"(?:minimum|basic|required|preferred|desired|bonus|nice\s+to\s+have)\s+"
    r"(?:qualifications|requirements|skills|experience)|"
    r"requirements|qualifications|skills|tech(?:nical)?\s+stack|"
    r"tools\s*(?:&|and)\s*technologies|must\s+have|"
    r"about\s+the\s+role"
    r")\s*:?\s*$",
    re.IGNORECASE,
)

_BOILERPLATE_LINE_RE = re.compile(
    r"(?:"
    r"equal\s+opportunity\s+employer|"
    r"without\s+regard\s+to\s+race|"
    r"protected\s+veteran|veteran\s+status|"
    r"sexual\s+orientation|gender\s+identity|national\s+origin|"
    r"reasonable\s+accommodation|"
    r"e-?verify|drug[- ]free\s+workplace|"
    r"background\s+check\s+(?:will\s+be|is)\s+required|"
    r"401\s*\(\s*k\s*\)|medical,\s*dental,\s*(?:and\s+)?vision|"
    r"unlimited\s+pto|paid\s+time\s+off|parental\s+leave|tuition\s+reimbursement|"
    r"free\s+(?:snacks|lunch|catered\s+meals)|gym\s+membership|"
    r"privacy\s+(?:policy|notice)|cookie\s+policy|"
    r"click\s+here\s+to\s+apply|submit\s+your\s+application|"
    r"we\s+encourage\s+you\s+to\s+apply\s+even\s+if"
    r")",
    re.IGNORECASE,
)

_URL_RE = re.compile(r"https?://\S+|www\.\S+", re.IGNORECASE)
_BULLET_PREFIX_RE = re.compile(r"^\s*[\u2022\u25cf\u25aa\u25e6\*\-\+>]+\s*")
_MULTI_SPACE_RE = re.compile(r"[ \t]+")


class JDParseError(ValueError):
    """Raised when a JD file or payload cannot be parsed."""


@dataclass(frozen=True)
class CompactedJD:
    """Compacted JD text plus token-saving metrics."""

    text: str
    original_chars: int
    compacted_chars: int
    reduction_pct: float
    source_type: str
    image_cache_hit: bool = False


def extract_text_from_txt(raw_bytes: bytes) -> str:
    """Decode plain text or markdown JD bytes."""
    for encoding in ("utf-8", "utf-8-sig", "cp1252", "latin-1"):
        try:
            return raw_bytes.decode(encoding)
        except UnicodeDecodeError:
            continue
    return raw_bytes.decode("utf-8", errors="ignore")


def extract_text_from_pdf(raw_bytes: bytes) -> str:
    """Extract selectable text locally from a PDF JD without spending AI tokens."""
    try:
        reader = PdfReader(io.BytesIO(raw_bytes))
    except Exception as exc:  # pragma: no cover - pypdf wraps varied parse exceptions
        raise JDParseError(f"Failed to read PDF job description: {exc}") from exc

    pages: list[str] = []
    for page in reader.pages:
        extracted = page.extract_text() or ""
        if extracted.strip():
            pages.append(extracted)
    return "\n".join(pages).strip()


def extract_text_from_docx(raw_bytes: bytes) -> str:
    """Extract paragraph and table text locally from a DOCX JD without spending AI tokens."""
    try:
        doc = Document(io.BytesIO(raw_bytes))
    except Exception as exc:
        raise JDParseError(f"Failed to read DOCX job description: {exc}") from exc

    parts: list[str] = []
    for paragraph in doc.paragraphs:
        if paragraph.text.strip():
            parts.append(paragraph.text.strip())

    for table in doc.tables:
        for row in table.rows:
            cells = [cell.text.strip() for cell in row.cells if cell.text.strip()]
            if cells:
                parts.append(" | ".join(cells))

    text = "\n".join(parts).strip()
    if not text:
        raise JDParseError("The uploaded DOCX file contains no readable text.")
    return text


def _extract_jd_via_gemini_media(
    *,
    raw_bytes: bytes,
    content_type: str,
    mime_type: str,
    api_key: str,
    model_id: str,
    client_factory: Optional[Callable[[str], genai.Client]] = None,
) -> str:
    """Extract compact JD requirements from an image or non-selectable PDF via Gemini."""
    if not api_key:
        raise JDParseError(
            "GEMINI_API_KEY is required to extract text from image or scanned PDF uploads."
        )

    client = client_factory(api_key) if client_factory else genai.Client(api_key=api_key)
    encoded = base64.b64encode(raw_bytes).decode("utf-8")

    prompt = (
        "Extract ONLY the job title, required/preferred skills, tools/technologies, "
        "qualifications, and core responsibilities from this job description as concise "
        "plain text lines. Omit company bio, perks, benefits, legal disclaimers, and EEO text."
    )

    thinking = "minimal" if "flash-lite" in model_id else "low"

    try:
        interaction = client.interactions.create(
            model=model_id,
            input=[
                {"type": "text", "text": prompt},
                {"type": content_type, "data": encoded, "mime_type": mime_type},
            ],
            generation_config={
                "thinking_level": thinking,
                "max_output_tokens": 2048,
            },
            store=False,
            timeout=45.0,
        )
    except Exception as exc:
        raise JDParseError(f"Failed to extract JD via Gemini: {exc}") from exc

    extracted = (interaction.output_text or "").strip()
    if not extracted:
        raise JDParseError("Gemini returned empty text for the uploaded JD file.")
    return extracted


def extract_text_from_image_with_gemini(
    raw_bytes: bytes,
    mime_type: str,
    api_key: str,
    model_id: str,
    client_factory: Optional[Callable[[str], genai.Client]] = None,
) -> str:
    """Use Gemini multimodal vision once to extract compact JD requirements from an image."""
    return _extract_jd_via_gemini_media(
        raw_bytes=raw_bytes,
        content_type="image",
        mime_type=mime_type,
        api_key=api_key,
        model_id=model_id,
        client_factory=client_factory,
    )


def compact_jd_text(raw_text: str, max_chars: int = 6000) -> tuple[str, int, int, float]:
    """Strip boilerplate, EEO/benefits fluff, URLs, and duplicate lines locally."""
    original_chars = len(raw_text)
    normalized = (
        raw_text.replace("\r\n", "\n")
        .replace("\r", "\n")
        .replace("\u200b", "")
        .replace("\xa0", " ")
    )

    lines = normalized.split("\n")
    kept_lines: list[str] = []
    seen_lines: set[str] = set()
    in_boilerplate_section = False

    for raw_line in lines:
        line = _URL_RE.sub("", raw_line)
        line = _MULTI_SPACE_RE.sub(" ", line).strip()
        if not line:
            continue

        if _RELEVANT_HEADING_RE.match(line):
            in_boilerplate_section = False
        elif _BOILERPLATE_HEADING_RE.match(line):
            in_boilerplate_section = True
            continue

        if in_boilerplate_section:
            continue

        if _BOILERPLATE_LINE_RE.search(line):
            continue

        # Normalize bullet prefix cleanly to save tokens
        clean_line = _BULLET_PREFIX_RE.sub("- ", line) if raw_line.lstrip().startswith(("-", "*", "•", "●", "▪", "+")) else line
        dedup_key = re.sub(r"[^a-z0-9]+", " ", clean_line.lower()).strip()
        if not dedup_key or dedup_key in seen_lines:
            continue

        seen_lines.add(dedup_key)
        kept_lines.append(clean_line)

    compacted = "\n".join(kept_lines).strip()

    # Fallback if aggressive section filtering stripped everything on an unstructured JD
    if not compacted and normalized.strip():
        fallback_lines = [
            _MULTI_SPACE_RE.sub(" ", _URL_RE.sub("", ln)).strip()
            for ln in lines
            if ln.strip() and not _BOILERPLATE_LINE_RE.search(ln)
        ]
        compacted = "\n".join(fallback_lines).strip()

    if len(compacted) > max_chars:
        truncated = compacted[:max_chars]
        last_nl = truncated.rfind("\n")
        if last_nl > max_chars // 2:
            truncated = truncated[:last_nl]
        compacted = truncated.strip()

    compacted_chars = len(compacted)
    if original_chars > 0:
        reduction_pct = round(
            max(0.0, (original_chars - compacted_chars) / original_chars * 100.0), 1
        )
    else:
        reduction_pct = 0.0

    return compacted, original_chars, compacted_chars, reduction_pct


def _extract_cached_media_jd(
    *,
    file_bytes: bytes,
    content_type: str,
    mime_type: str,
    max_chars: int,
    storage: Optional[Storage],
    api_key: str,
    model_id: str,
    client_factory: Optional[Callable[[str], genai.Client]],
) -> tuple[str, bool]:
    """Check SHA-256 cache before invoking Gemini multimodal extraction on image/PDF."""
    media_sha = hashlib.sha256(file_bytes).hexdigest()
    cached = storage.get_cached_image_jd(media_sha) if storage is not None else None
    if cached is not None:
        return cached, True

    extracted = _extract_jd_via_gemini_media(
        raw_bytes=file_bytes,
        content_type=content_type,
        mime_type=mime_type,
        api_key=api_key,
        model_id=model_id,
        client_factory=client_factory,
    )
    compacted_media, *_ = compact_jd_text(extracted, max_chars=max_chars)
    final_text = compacted_media or extracted
    if storage is not None and compacted_media:
        storage.save_cached_image_jd(media_sha, compacted_media)
    return final_text, False


def parse_and_compact_jd(
    *,
    jd_text: Optional[str] = None,
    file_bytes: Optional[bytes] = None,
    filename: Optional[str] = None,
    max_chars: int = 6000,
    storage: Optional[Storage] = None,
    api_key: str = "",
    image_model_id: str = "gemini-3.5-flash-lite",
    client_factory: Optional[Callable[[str], genai.Client]] = None,
) -> CompactedJD:
    """Ingest raw text or uploaded JD file and return a token-compacted representation."""
    raw_sections: list[str] = []
    source_type = "text"
    image_cache_hit = False

    if file_bytes is not None and len(file_bytes) > 0:
        ext = Path(filename or "").suffix.lower()
        if ext not in SUPPORTED_EXTENSIONS:
            allowed = ", ".join(sorted(SUPPORTED_EXTENSIONS))
            raise JDParseError(
                f"Unsupported JD file type '{ext or 'unknown'}'. Supported formats: {allowed}."
            )

        if ext in TEXT_EXTENSIONS:
            source_type = ext.lstrip(".")
            raw_sections.append(extract_text_from_txt(file_bytes))
        elif ext in PDF_EXTENSIONS:
            source_type = "pdf"
            pdf_text = extract_text_from_pdf(file_bytes)
            if pdf_text:
                raw_sections.append(pdf_text)
            else:
                extracted, image_cache_hit = _extract_cached_media_jd(
                    file_bytes=file_bytes,
                    content_type="document",
                    mime_type="application/pdf",
                    max_chars=max_chars,
                    storage=storage,
                    api_key=api_key,
                    model_id=image_model_id,
                    client_factory=client_factory,
                )
                raw_sections.append(extracted)
        elif ext in DOCX_EXTENSIONS:
            source_type = "docx"
            raw_sections.append(extract_text_from_docx(file_bytes))
        elif ext in IMAGE_EXTENSIONS:
            source_type = "image"
            extracted, image_cache_hit = _extract_cached_media_jd(
                file_bytes=file_bytes,
                content_type="image",
                mime_type=IMAGE_MIME_TYPES[ext],
                max_chars=max_chars,
                storage=storage,
                api_key=api_key,
                model_id=image_model_id,
                client_factory=client_factory,
            )
            raw_sections.append(extracted)

    if jd_text and jd_text.strip():
        raw_sections.append(jd_text.strip())
        if source_type != "text":
            source_type = f"{source_type}+text"

    combined_raw = "\n".join(raw_sections).strip()
    if not combined_raw:
        raise JDParseError("Please provide job description text or upload a JD file.")

    compacted, orig_len, comp_len, reduction_pct = compact_jd_text(
        combined_raw, max_chars=max_chars
    )
    if not compacted:
        raise JDParseError(
            "No actionable requirements remained after stripping boilerplate from the JD."
        )

    return CompactedJD(
        text=compacted,
        original_chars=orig_len,
        compacted_chars=comp_len,
        reduction_pct=reduction_pct,
        source_type=source_type,
        image_cache_hit=image_cache_hit,
    )
