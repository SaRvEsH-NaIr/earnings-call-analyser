"""Transcript PDF extraction, cleaning, and speaker-turn chunking."""

from __future__ import annotations

import argparse
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

import pymupdf
from pydantic import BaseModel, Field

SectionType = Literal["remarks", "qna"]
SpeakerRole = Literal["management", "analyst"]

_INFOSYS_HEADER_RE = re.compile(
    r"^\s*External Document\s*©\s*\d{4}\s*Infosys Limited\s*\d+\s*$",
    re.IGNORECASE | re.MULTILINE,
)
_ASIAN_PAINTS_PAGE_RE = re.compile(
    r"^\s*\d+\s*\|\s*P\s*a\s*g\s*e\s*$",
    re.IGNORECASE | re.MULTILINE,
)

_COLON_SPEAKER_RE = re.compile(
    r"^(?P<speaker>[A-Z][A-Za-z.\s'&()-]{1,65}?):{1,2}\s*(?P<rest>.*)$"
)
_NON_SPEAKER_LABELS = {
    "disclaimer",
    "date",
    "management",
    "note",
    "http",
    "https",
    "corporate participants",
    "analysts",
}

_FALLBACK_SPEAKER_RE = re.compile(
    r"^(?:Moderator|Operator|[A-Z][a-z]+(?:\s+(?:[A-Z]\.|[A-Z][a-z]+)){1,3})$"
)

_QNA_START_RE = re.compile(
    r"(?:begin\s+(?:with\s+)?the\s+question[- ]and[- ]answer\s+session|"
    r"open\s+the\s+call\s+for\s+(?:the\s+)?(?:q&a|question[- ]and[- ]answer)\s+session|"
    r"open\s+the\s+floor\s+for\s+questions|open\s+the\s+call\s+for\s+questions)",
    re.IGNORECASE,
)
_QNA_END_RE = re.compile(
    r"(?:come to an end with the q&a session|hand the conference over to the management "
    r"for closing comments|closing comments|closing remarks|concludes this conference|"
    r"concludes today'?s conference)",
    re.IGNORECASE,
)

_PLEASANTRY_FILLERS = {
    "thank",
    "thanks",
    "you",
    "so",
    "much",
    "very",
    "sir",
    "maam",
    "madam",
    "great",
    "okay",
    "ok",
    "all",
    "right",
    "alright",
    "understood",
    "got",
    "it",
    "appreciate",
    "best",
    "of",
    "luck",
    "sure",
    "many",
    "fine",
    "perfect",
    "good",
    "lot",
    "a",
    "yes",
    "yeah",
    "please",
    "go",
    "ahead",
    "team",
    "everyone",
    "and",
    "the",
    "for",
    "that",
    "this",
    "with",
    "i",
    "wish",
    "next",
    "quarter",
    "answer",
    "comprehensive",
    "color",
}

_ABBREVIATIONS = (
    "Mr.",
    "Mrs.",
    "Ms.",
    "Dr.",
    "Prof.",
    "Sr.",
    "Jr.",
    "vs.",
    "etc.",
    "i.e.",
    "e.g.",
    "U.S.",
    "U.K.",
    "Rs.",
    "No.",
)


class TranscriptChunk(BaseModel):
    """Structured speaker-turn chunk from an earnings call transcript."""

    company: str
    quarter: str
    speaker: str
    speaker_role: SpeakerRole
    section: SectionType
    page_start: int = Field(ge=1)
    page_end: int = Field(ge=1)
    text: str
    analyst: str | None = None


@dataclass
class _LineRecord:
    page: int
    text: str


@dataclass
class _TurnRecord:
    speaker: str
    speaker_role: SpeakerRole
    section: SectionType
    analyst: str | None
    lines: list[_LineRecord]


@dataclass
class _SentenceSpan:
    text: str
    page_start: int
    page_end: int


def extract_pages(pdf_path: str | Path) -> list[tuple[int, str]]:
    """Extract raw text from each PDF page as (1-based page_number, text)."""
    path = Path(pdf_path)
    pages: list[tuple[int, str]] = []
    with pymupdf.open(path) as doc:
        for page_idx, page in enumerate(doc, start=1):
            pages.append((page_idx, page.get_text()))
    return pages


def clean(text: str) -> str:
    """Remove repeated transcript headers, page numbers, and excess whitespace."""
    cleaned = text.replace("\r\n", "\n").replace("\r", "\n")
    cleaned = _INFOSYS_HEADER_RE.sub("", cleaned)
    cleaned = _ASIAN_PAINTS_PAGE_RE.sub("", cleaned)
    lines = [line.rstrip() for line in cleaned.splitlines()]
    cleaned = "\n".join(lines)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
    return cleaned.strip()


def _normalize_speaker_name(raw_name: str) -> tuple[str, bool]:
    """Return (clean_speaker_name, has_parenthetical_firm)."""
    name = " ".join(raw_name.strip().split())
    paren_match = re.match(r"^(?P<name>.+?)\s*\([^)]+\)\s*$", name)
    if paren_match:
        return paren_match.group("name").strip(), True
    return name, False


def _extract_roster(pages: list[tuple[int, str]]) -> tuple[set[str], set[str], int | None]:
    """Extract management/analyst names and first spoken page from front-matter pages."""
    management: set[str] = set()
    analysts: set[str] = set()
    first_spoken_page: int | None = None

    for page_num, raw_text in pages[:4]:
        cleaned = clean(raw_text)
        lines = [line.strip() for line in cleaned.splitlines() if line.strip()]
        if not lines:
            continue

        # Detect Asian Paints front matter
        if any(line.startswith("Management:") for line in lines) and any(
            line.startswith("Disclaimer:") for line in lines
        ):
            in_mgmt = False
            for line in lines:
                if line.startswith("Management:"):
                    in_mgmt = True
                    continue
                if line.startswith("Disclaimer:"):
                    in_mgmt = False
                    continue
                if in_mgmt and ":" in line:
                    candidate = line.split(":", 1)[0].strip()
                    candidate = re.sub(r"^(?:Mr\.|Ms\.|Mrs\.|Dr\.)\s+", "", candidate)
                    if candidate:
                        management.add(" ".join(candidate.split()))
            continue

        # Detect Infosys front matter
        if "CORPORATE PARTICIPANTS:" in cleaned or "ANALYSTS" in lines:
            mode: str | None = None
            idx = 0
            while idx < len(lines):
                line = lines[idx]
                upper = line.upper()
                if "CORPORATE PARTICIPANTS" in upper:
                    mode = "mgmt"
                    idx += 1
                    continue
                if upper == "ANALYSTS" or upper == "ANALYSTS:":
                    mode = "analyst"
                    idx += 1
                    continue
                if mode in {"mgmt", "analyst"} and idx + 1 < len(lines):
                    # Roster alternates: Name line followed by Title/Firm line
                    name = " ".join(line.split())
                    if mode == "mgmt":
                        management.add(name)
                    else:
                        analysts.add(name)
                    idx += 2
                    continue
                idx += 1
            continue

        # Continuation of Infosys ANALYSTS page (e.g., Page 2)
        if analysts and first_spoken_page is None:
            is_continuation = (
                len(lines) % 2 == 0
                and len(lines) <= 20
                and not any(line.endswith((".", "?", "!")) for line in lines)
                and "Moderator" not in lines
            )
            if is_continuation:
                for idx in range(0, len(lines), 2):
                    analysts.add(" ".join(lines[idx].split()))
                continue

        if first_spoken_page is None:
            first_spoken_page = page_num
            break

    return management, analysts, first_spoken_page


def _match_speaker_line(
    line: str,
    prev_line: str,
    known_speakers: set[str],
    has_front_matter: bool,
) -> tuple[str, str, bool] | None:
    """Detect whether a line starts a new speaker turn.

    Returns (speaker_name, initial_body_text, has_firm_tag) or None.
    """
    stripped = line.strip()
    if not stripped:
        return None

    colon_match = _COLON_SPEAKER_RE.match(stripped)
    if colon_match:
        raw_speaker = colon_match.group("speaker").strip()
        rest = colon_match.group("rest").strip()
        clean_name, has_firm = _normalize_speaker_name(raw_speaker)
        if clean_name.lower() in _NON_SPEAKER_LABELS:
            return None
        # Avoid false positives on ordinary prose containing a colon
        word_count = len(clean_name.split())
        if word_count <= 5 and not any(ch in clean_name for ch in ",;?!"):
            if clean_name in {"Moderator", "Operator"} or clean_name in known_speakers or has_firm:
                return clean_name, rest, has_firm
            # Accept inline "First Last: ..." if each word looks like a name/initial
            if all(re.match(r"^[A-Z][A-Za-z.']*$", tok) for tok in clean_name.split()):
                return clean_name, rest, has_firm

    # Standalone line format (e.g. Infosys)
    if ":" not in stripped:
        normalized = " ".join(stripped.split())
        if normalized in {"Moderator", "Operator"} or normalized in known_speakers:
            return normalized, "", False
        if (
            not has_front_matter
            and _FALLBACK_SPEAKER_RE.match(normalized)
            and (not prev_line or prev_line.rstrip().endswith((".", "?", "!")))
        ):
            return normalized, "", False

    return None


def _is_trivial_pleasantry(text: str) -> bool:
    """Return True if a short turn is purely a closing pleasantry or filler."""
    words = re.findall(r"[A-Za-z0-9']+", text.lower())
    if not words:
        return True
    if "?" in text or len(words) > 20:
        return False
    if any(any(ch.isdigit() for ch in w) for w in words):
        return False
    non_fillers = [w for w in words if w not in _PLEASANTRY_FILLERS]
    return len(non_fillers) <= 1


def _assemble_text_with_pages(lines: list[_LineRecord]) -> tuple[str, list[int]]:
    """Join line records into clean prose and map each character index to its page."""
    chars: list[str] = []
    char_pages: list[int] = []

    for rec in lines:
        segment = " ".join(rec.text.split())
        if not segment:
            continue
        if not chars:
            chars.extend(segment)
            char_pages.extend([rec.page] * len(segment))
        elif chars[-1] == "-":
            # Rejoin words split across PDF line wraps (e.g., "trade-\noffs")
            chars.extend(segment)
            char_pages.extend([rec.page] * len(segment))
        else:
            chars.append(" ")
            char_pages.append(rec.page)
            chars.extend(segment)
            char_pages.extend([rec.page] * len(segment))

    return "".join(chars), char_pages


def _split_sentences_with_pages(text: str, char_pages: list[int]) -> list[_SentenceSpan]:
    """Split text at sentence boundaries while preserving exact page spans."""
    if not text.strip():
        return []

    protected = text
    placeholders: list[tuple[str, str]] = []
    for idx, abbr in enumerate(_ABBREVIATIONS):
        token = f"__ABBR_{idx}__"
        if abbr in protected:
            protected = protected.replace(abbr, token)
            placeholders.append((token, abbr))

    # Protect decimal numbers like 3.8 or 20.8% and list item prefixes like "12. "
    protected = re.sub(r"(?<=\d)\.(?=\d)", "__DOT__", protected)
    protected = re.sub(r"(?:(?<=^)|(?<=\s))(\d{1,2})\.(?=\s)", r"\1__DOT__", protected)

    spans: list[_SentenceSpan] = []
    start = 0
    for match in re.finditer(r"[.!?]+(?=\s+|$)", protected):
        end = match.end()
        raw_slice = protected[start:end].strip()
        if raw_slice:
            # Map back to original offsets using stripped bounds
            orig_start = start + (len(protected[start:end]) - len(protected[start:end].lstrip()))
            orig_end = end - (len(protected[start:end]) - len(protected[start:end].rstrip()))
            restored = raw_slice.replace("__DOT__", ".")
            for token, abbr in placeholders:
                restored = restored.replace(token, abbr)
            p_start = char_pages[min(orig_start, len(char_pages) - 1)]
            p_end = char_pages[max(0, min(orig_end - 1, len(char_pages) - 1))]
            spans.append(_SentenceSpan(text=restored, page_start=p_start, page_end=p_end))
        start = end

    if start < len(protected):
        tail = protected[start:].strip()
        if tail:
            orig_start = start + (len(protected[start:]) - len(protected[start:].lstrip()))
            orig_end = len(protected) - (len(protected[start:]) - len(protected[start:].rstrip()))
            restored = tail.replace("__DOT__", ".")
            for token, abbr in placeholders:
                restored = restored.replace(token, abbr)
            p_start = char_pages[min(orig_start, len(char_pages) - 1)]
            p_end = char_pages[max(0, min(orig_end - 1, len(char_pages) - 1))]
            spans.append(_SentenceSpan(text=restored, page_start=p_start, page_end=p_end))

    return spans


def _chunk_long_turn(
    turn: _TurnRecord,
    company: str,
    quarter: str,
    max_words: int,
    overlap_sentences: int,
) -> list[TranscriptChunk]:
    """Split a turn into one or more TranscriptChunks respecting word limit and overlap."""
    full_text, char_pages = _assemble_text_with_pages(turn.lines)
    if not full_text or _is_trivial_pleasantry(full_text):
        return []

    total_words = len(full_text.split())
    if total_words <= max_words:
        return [
            TranscriptChunk(
                company=company,
                quarter=quarter,
                speaker=turn.speaker,
                speaker_role=turn.speaker_role,
                section=turn.section,
                page_start=char_pages[0],
                page_end=char_pages[-1],
                text=full_text,
                analyst=turn.analyst,
            )
        ]

    sentences = _split_sentences_with_pages(full_text, char_pages)
    if not sentences:
        return []

    chunks: list[TranscriptChunk] = []
    idx = 0
    while idx < len(sentences):
        window: list[_SentenceSpan] = []
        word_count = 0
        cursor = idx
        while cursor < len(sentences):
            sent = sentences[cursor]
            sent_words = len(sent.text.split())
            if window and word_count + sent_words > max_words:
                break
            window.append(sent)
            word_count += sent_words
            cursor += 1

        chunk_text = " ".join(s.text for s in window)
        chunks.append(
            TranscriptChunk(
                company=company,
                quarter=quarter,
                speaker=turn.speaker,
                speaker_role=turn.speaker_role,
                section=turn.section,
                page_start=min(s.page_start for s in window),
                page_end=max(s.page_end for s in window),
                text=chunk_text,
                analyst=turn.analyst,
            )
        )

        if cursor >= len(sentences):
            break
        step_back = min(overlap_sentences, max(0, len(window) - 1))
        idx = cursor - step_back

    return chunks


def _update_section_from_moderator(
    turn: _TurnRecord, current_section: SectionType
) -> SectionType:
    """Update call section if a Moderator/Operator turn marks Q&A start or end."""
    if turn.speaker not in {"Moderator", "Operator"}:
        return current_section
    mod_text = " ".join(r.text for r in turn.lines)
    if _QNA_START_RE.search(mod_text):
        return "qna"
    if _QNA_END_RE.search(mod_text):
        return "remarks"
    return current_section


def split_into_turns(
    pages: list[tuple[int, str]],
    company: str = "",
    quarter: str = "",
    max_words: int = 450,
    overlap_sentences: int = 2,
) -> list[TranscriptChunk]:
    """Clean pages, split into speaker turns, handle edge cases, and return chunks."""
    management, analysts, first_spoken_page = _extract_roster(pages)
    known_speakers = management | analysts
    has_front_matter = bool(known_speakers)

    turns: list[_TurnRecord] = []
    current_turn: _TurnRecord | None = None
    section: SectionType = "remarks"
    current_analyst: str | None = None

    for page_num, raw_text in pages:
        if first_spoken_page is not None and page_num < first_spoken_page:
            continue

        cleaned = clean(raw_text)
        prev_line = ""
        for raw_line in cleaned.splitlines():
            stripped = raw_line.strip()
            if not stripped:
                continue

            matched = _match_speaker_line(
                stripped,
                prev_line=prev_line,
                known_speakers=known_speakers,
                has_front_matter=has_front_matter,
            )
            if matched is not None:
                speaker, rest, has_firm = matched
                known_speakers.add(speaker)
                if has_firm:
                    analysts.add(speaker)

                if current_turn is not None:
                    turns.append(current_turn)
                    new_section = _update_section_from_moderator(current_turn, section)
                    if new_section != section:
                        section = new_section
                        current_analyst = None

                if speaker in {"Moderator", "Operator"}:
                    turn_analyst = None
                    speaker_role: SpeakerRole = "management"
                else:
                    if speaker not in management and speaker not in analysts:
                        if section == "remarks":
                            management.add(speaker)
                        else:
                            analysts.add(speaker)

                    if section == "qna":
                        if speaker in analysts or speaker not in management:
                            current_analyst = speaker
                            speaker_role = "analyst"
                        else:
                            speaker_role = "management"
                        turn_analyst = current_analyst
                    else:
                        speaker_role = "management"
                        turn_analyst = None

                current_turn = _TurnRecord(
                    speaker=speaker,
                    speaker_role=speaker_role,
                    section=section,
                    analyst=turn_analyst,
                    lines=[_LineRecord(page=page_num, text=rest)] if rest else [],
                )
            elif current_turn is not None:
                current_turn.lines.append(_LineRecord(page=page_num, text=stripped))

            prev_line = stripped

    if current_turn is not None:
        turns.append(current_turn)

    final_chunks: list[TranscriptChunk] = []
    for turn in turns:
        if turn.speaker in {"Moderator", "Operator"}:
            continue
        final_chunks.extend(
            _chunk_long_turn(
                turn,
                company=company,
                quarter=quarter,
                max_words=max_words,
                overlap_sentences=overlap_sentences,
            )
        )

    return final_chunks


def process_transcript(
    pdf_path: str | Path,
    company: str,
    quarter: str,
    output_path: str | Path,
) -> list[TranscriptChunk]:
    """Extract, clean, chunk a transcript PDF and write chunks to JSONL."""
    pages = extract_pages(pdf_path)
    chunks = split_into_turns(pages, company=company, quarter=quarter)

    out_file = Path(output_path)
    out_file.parent.mkdir(parents=True, exist_ok=True)
    with out_file.open("w", encoding="utf-8") as fh:
        for chunk in chunks:
            fh.write(json.dumps(chunk.model_dump(), ensure_ascii=False) + "\n")
    return chunks


def main() -> None:
    parser = argparse.ArgumentParser(description="Chunk earnings call transcript PDFs to JSONL.")
    parser.add_argument("pdf_path", type=Path, help="Path to transcript PDF.")
    parser.add_argument("--company", required=True, help="Company identifier (e.g., infosys).")
    parser.add_argument("--quarter", required=True, help="Quarter identifier (e.g., FY26_Q1).")
    parser.add_argument("--output", type=Path, required=True, help="Output JSONL path.")
    args = parser.parse_args()

    chunks = process_transcript(args.pdf_path, args.company, args.quarter, args.output)
    print(f"Wrote {len(chunks)} chunks to {args.output}")


if __name__ == "__main__":
    main()
