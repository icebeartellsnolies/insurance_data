"""Split a document into overlapping token windows, keeping page and section."""
import re
from bisect import bisect_right
from collections.abc import Callable
from dataclasses import dataclass

from services.ingestion.parsing import Page

# A function that returns the (start, end) character position of every token.
Tokenize = Callable[[str], list[tuple[int, int]]]

SECTION_PATTERN = re.compile(r"^SECTION\s+[IVXl0-9]+\b", re.IGNORECASE)  # OCR: II -> Il
NUMBERED_PATTERN = re.compile(r"^\d{1,2}\)\s*[A-Z][^.;,]{3,60}$")  # 21) Emergency ...


@dataclass
class Marker:
    start: int  # character position where a line begins
    page: int
    section: str


@dataclass
class Chunk:
    index: int
    text: str
    page: int
    page_end: int
    section: str


def is_heading(line: str) -> bool:
    """A cheap guess; good enough to label chunks."""
    if len(line) > 80:
        return False
    letters = [char for char in line if char.isalpha()]
    all_caps = (all(char.isupper() for char in letters)
                and bool(re.search(r"[A-Z]{5}", line)))  # skips codes like IAP-PC-S01
    short_label = (line.endswith(":") and line[:1].isupper()
                   and len(line.split()) <= 6)  # "Accidental Death:"
    return bool(all_caps or short_label
                or SECTION_PATTERN.match(line) or NUMBERED_PATTERN.match(line))


def build_document(pages: list[Page]) -> tuple[str, list[Marker]]:
    """Join all pages into one string and remember where each line came from."""
    lines, markers = [], []
    offset, section = 0, "General"
    for page in pages:
        for line in page.text.splitlines():
            if is_heading(line):
                section = line.rstrip(":")
            markers.append(Marker(offset, page.number, section))
            lines.append(line)
            offset += len(line) + 1  # +1 for the newline
    return "\n".join(lines), markers


def window_spans(total: int, size: int, overlap: int) -> list[tuple[int, int]]:
    """Token index ranges: each window starts `size - overlap` after the last."""
    if size <= 0 or not 0 <= overlap < size:
        raise ValueError("need size > 0 and 0 <= overlap < size")
    spans, start = [], 0
    while start < total:
        end = min(start + size, total)
        spans.append((start, end))
        if end == total:
            break
        start += size - overlap
    return spans


def marker_at(markers: list[Marker], position: int) -> Marker:
    """The line marker that covers a character position."""
    index = bisect_right(markers, position, key=lambda marker: marker.start) - 1
    return markers[max(index, 0)]


def chunk_document(pages: list[Page], tokenize: Tokenize,
                   size: int, overlap_percent: int) -> list[Chunk]:
    text, markers = build_document(pages)
    offsets = tokenize(text)
    overlap = size * overlap_percent // 100
    chunks = []
    for index, (first, last) in enumerate(window_spans(len(offsets), size, overlap)):
        start, end = offsets[first][0], offsets[last - 1][1]
        begin = marker_at(markers, start)
        chunks.append(Chunk(
            index=index,
            text=text[start:end],  # slice the original, so case is preserved
            page=begin.page,
            page_end=marker_at(markers, end - 1).page,
            section=begin.section,
        ))
    return chunks
