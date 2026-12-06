import pytest

from services.generation import prompt
from services.retrieval import routing


@pytest.mark.parametrize("question, expected", [
    ("What risks are covered under the motor insurance policy?", [routing.MOTOR]),
    ("Does home insurance cover theft?", [routing.HOME]),
    ("Does international travel insurance cover medical emergencies?",
     [routing.INTERNATIONAL]),
    ("Does travel insurance cover damage to a spacecraft?",
     [routing.DOMESTIC, routing.INTERNATIONAL]),
    ("Under what circumstances can an insurance claim be rejected?", []),
])
def test_titles_for(question, expected):
    assert routing.titles_for(question) == expected


def test_difference_between_domestic_and_international_searches_both():
    titles = routing.titles_for("What is the difference between domestic and "
                                "international travel insurance coverage?")
    assert set(titles) == {routing.DOMESTIC, routing.INTERNATIONAL}


def test_abstention_is_recognised_despite_quotes_and_markdown():
    assert prompt.is_abstention("I don't have enough information")
    assert prompt.is_abstention("**I don’t have enough information.**")
    assert not prompt.is_abstention("Yes, theft is covered [Home, page 3].")


def test_evidence_gate_uses_the_best_score():
    assert prompt.has_enough_evidence([{"score": 0.2}, {"score": 0.6}], 0.55)
    assert not prompt.has_enough_evidence([{"score": 0.2}], 0.55)
    assert not prompt.has_enough_evidence([], 0.55)
