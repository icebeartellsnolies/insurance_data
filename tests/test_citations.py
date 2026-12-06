from services.generation.citations import clean_citations

HOME = "Home Insurance Policy"
INTL = "International Travel Insurance Policy"


def chunk(title, page, page_end=None):
    return {"title": title, "page": page, "page_end": page_end or page,
            "section": "Any", "score": 0.7, "text": "..."}


CHUNKS = [chunk(HOME, 12), chunk(HOME, 4, 5), chunk(INTL, 6), chunk(INTL, 5, 6),
          chunk(INTL, 2, 3), chunk(INTL, 22, 23)]


def clean(answer, chunks=CHUNKS):
    return clean_citations(answer, chunks)


def test_full_width_brackets_become_square():
    result = clean("Covered 【Home Insurance Policy, page 12】.")
    assert result.answer == "Covered [Home Insurance Policy, page 12]."


def test_non_breaking_hyphen_in_pages_and_text_becomes_plain():
    result = clean("A pre‑existing limit [International Travel Insurance Policy, pages 22‑23].")
    assert result.answer == ("A pre-existing limit "
                             "[International Travel Insurance Policy, pages 22-23].")


def test_section_name_is_removed_from_the_citation():
    result = clean("Theft needs forced entry [Home Insurance Policy, page 12, "
                   "BURGLARY AND HOUSE BREAKING ENDORSEMENT].")
    assert result.answer == "Theft needs forced entry [Home Insurance Policy, page 12]."


def test_combined_citation_is_split():
    result = clean("Cover [International Travel Insurance Policy, pages 5-6; pages 2-3].")
    assert result.answer == ("Cover [International Travel Insurance Policy, pages 5-6] "
                             "[International Travel Insurance Policy, pages 2-3].")


def test_space_is_added_before_the_bracket():
    result = clean("Yes[Home Insurance Policy, page 12]. Also\n[Home Insurance Policy, page 12]")
    assert result.answer == ("Yes [Home Insurance Policy, page 12]. Also\n"
                             "[Home Insurance Policy, page 12]")


def test_shortened_title_is_expanded():
    result = clean("Yes [International Travel Insurance, page 6].")
    assert result.answer == "Yes [International Travel Insurance Policy, page 6]."


def test_page_that_was_not_retrieved_is_dropped_and_reported():
    result = clean("Excluded [International Travel Insurance Policy, pages 5-6; page 8].")
    assert result.answer == "Excluded [International Travel Insurance Policy, pages 5-6]."
    assert result.dropped == [f"{INTL}, page 8"]


def test_unknown_document_is_dropped():
    result = clean("Yes [Boat Policy, page 1] and [Home Insurance Policy, page 12].")
    assert result.answer == "Yes and [Home Insurance Policy, page 12]."
    assert result.dropped == ["Boat Policy, page 1"]


def test_brackets_that_are_not_citations_are_left_alone():
    result = clean("Note [sic] and [Home Insurance Policy, page 12].")
    assert result.answer.startswith("Note [sic] and ")


def test_sources_keep_only_cited_chunks_in_retrieved_order():
    result = clean("A [International Travel Insurance Policy, pages 22-23]. "
                   "B [Home Insurance Policy, page 12].")
    assert [(c["title"], c["page"]) for c in result.sources] == [(HOME, 12), (INTL, 22)]
    assert result.cited


def test_page_range_that_only_overlaps_still_counts_as_cited():
    result = clean("A [Home Insurance Policy, pages 12-13].")
    assert [(c["page"]) for c in result.sources] == [12]


def test_answer_without_valid_citations_keeps_all_sources():
    result = clean("Yes, it is covered.")
    assert result.sources == CHUNKS
    assert not result.cited
