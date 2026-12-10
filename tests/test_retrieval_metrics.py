import pytest

from eval.experiments import retrieval_metrics as metrics
from scripts.run_eval import ABSTENTION_CATEGORIES, load_questions
from services.retrieval import routing


def chunk(title, page, page_end=None):
    return {"title": title, "page": page, "page_end": page_end or page, "text": "x" * 40}


@pytest.mark.parametrize("source, expected", [
    ("DAT p.8; CS p.4 (exclusion 3)", [(routing.DOMESTIC, {8}), (routing.INTERNATIONAL, {4})]),
    ("CS p.4 to p.5 (benefit 6)", [(routing.INTERNATIONAL, {4, 5})]),
    ("CS p.4 and p.5", [(routing.INTERNATIONAL, {4, 5})]),
    ("Motor p.1, Section 1 cl.3", [(routing.MOTOR, {1})]),
    ("PA p.2, Condition 3", [(routing.ACCIDENT, {2})]),
    ("Home p.12, Burglary endorsement", [(routing.HOME, {12})]),
    ("none", []),
])
def test_parse_source(source, expected):
    assert metrics.parse_source(source) == expected


def test_every_answerable_question_has_a_source_page():
    for q in load_questions():
        if q["category"] not in ABSTENTION_CATEGORIES:
            assert metrics.parse_source(q["source"]), q["id"]


def test_a_chunk_spanning_pages_counts_for_any_of_them():
    assert metrics.covers(chunk(routing.HOME, 4, 5), (routing.HOME, {5}))
    assert not metrics.covers(chunk(routing.HOME, 4, 5), (routing.HOME, {6}))
    assert not metrics.covers(chunk(routing.MOTOR, 5), (routing.HOME, {5}))


def test_scores_for_a_hit_at_rank_two():
    chunks = [chunk(routing.HOME, 1), chunk(routing.HOME, 5), chunk(routing.HOME, 9), chunk(routing.HOME, 2)]
    score = metrics.score_question(chunks, [(routing.HOME, {5})])
    assert score == {"recall": 1.0, "precision": 0.25, "mrr": 0.5}


def test_two_sources_need_both_to_reach_full_recall():
    chunks = [chunk(routing.DOMESTIC, 8), chunk(routing.DOMESTIC, 9)]
    targets = [(routing.DOMESTIC, {8}), (routing.INTERNATIONAL, {4})]
    assert metrics.score_question(chunks, targets)["recall"] == 0.5


def test_no_chunks_scores_zero():
    assert metrics.score_question([], [(routing.HOME, {1})]) == {"recall": 0.0, "precision": 0.0, "mrr": 0.0}
