"""Tidy the citations in a model answer and work out which retrieved chunks it cites.

Pure functions, no network code. A citation is a bracket holding a document title and
page references, such as [Home Insurance Policy, pages 4-5].
"""
import re
from dataclasses import dataclass, field

BRACKET = re.compile(r"([ \t]*)\[([^\[\]]*)\]")
PAGE_REF = re.compile(r"\bpages?\s*(\d+)(?:\s*[-–—]\s*(\d+))?", re.IGNORECASE)

# Characters the model sometimes uses instead of plain ones.
CHARACTERS = {
    ord("【"): "[", ord("】"): "]",
    0x2010: "-", 0x2011: "-",  # hyphen, non-breaking hyphen
    0x00A0: " ", 0x2009: " ", 0x202F: " ",  # no-break and thin spaces
}


@dataclass
class Cleaned:
    answer: str
    sources: list[dict]
    dropped: list[str] = field(default_factory=list)  # citations that match no retrieved chunk
    cited: bool = False  # at least one valid citation was found


def normalise(text: str) -> str:
    return " ".join(text.casefold().split())


def find_title(name: str, titles: dict[str, str]) -> str | None:
    """Match a cited name to a retrieved title, allowing a shortened or extended name."""
    key = normalise(name)
    if not key:
        return None
    if key in titles:
        return titles[key]
    close = [title for known, title in titles.items()
             if known.startswith(key) or key.startswith(known)]
    return close[0] if len(close) == 1 else None


def parse_citation(inner: str, titles: dict[str, str]):
    """Return (title or None, page ranges), or None when the brackets are not a citation."""
    refs = PAGE_REF.findall(inner)
    if not refs:
        return None
    ranges = []
    for first, last in refs:
        pair = (int(first), int(last or first))
        if pair not in ranges:
            ranges.append(pair)
    name = inner[:PAGE_REF.search(inner).start()].strip(" ,;:")
    return find_title(name, titles), ranges


def page_label(first: int, last: int) -> str:
    return f"page {first}" if first == last else f"pages {first}-{last}"


def matching_chunks(chunks: list[dict], title: str, first: int, last: int) -> list[int]:
    """Indexes of the chunks a citation points at: same pages if possible, else overlapping."""
    same = [i for i, c in enumerate(chunks) if c["title"] == title]
    exact = [i for i in same
             if (chunks[i]["page"], chunks[i].get("page_end", chunks[i]["page"])) == (first, last)]
    overlapping = [i for i in same
                   if chunks[i]["page"] <= last and first <= chunks[i].get("page_end", chunks[i]["page"])]
    return exact or overlapping


def clean_citations(answer: str, chunks: list[dict]) -> Cleaned:
    """Fix bracket style, hyphens and spacing; split combined citations; drop section names.

    Citations that point at a title or page that was not retrieved are removed, and
    `sources` keeps only the chunks the answer cites (all chunks if it cites none).
    """
    text = answer.translate(CHARACTERS)
    titles = {normalise(c["title"]): c["title"] for c in chunks}
    cited_indexes: set[int] = set()
    dropped: list[str] = []

    def rewrite(match: re.Match) -> str:
        space, inner = match.groups()
        parsed = parse_citation(inner, titles)
        if parsed is None:
            return match.group(0)  # not a citation, leave it alone
        title, ranges = parsed
        valid = []
        for first, last in ranges:
            hits = matching_chunks(chunks, title, first, last) if title else []
            if hits:
                valid.append((first, last))
                cited_indexes.update(hits)
            else:
                dropped.append(f"{title or inner.split(',')[0].strip()}, {page_label(first, last)}")
        if not valid:
            return ""
        if not space and match.start() > 0 and match.string[match.start() - 1] not in "(\n":
            space = " "
        return space + " ".join(f"[{title}, {page_label(*pair)}]" for pair in valid)

    cleaned = BRACKET.sub(rewrite, text)
    if cited_indexes:
        sources = [chunks[i] for i in sorted(cited_indexes)]
    else:
        sources = list(chunks)
    return Cleaned(cleaned, sources, dropped, bool(cited_indexes))
