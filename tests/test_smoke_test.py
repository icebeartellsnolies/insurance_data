import json

import httpx

from scripts import smoke_test


def stack(answerable_sources: list, off_topic_abstains: bool) -> httpx.Client:
    """A gateway that answers the two smoke questions as told."""
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/health":
            return httpx.Response(200, json={"status": "ok"})
        question = json.loads(request.content)["question"]
        if question == smoke_test.OFF_TOPIC:
            return httpx.Response(200, json={"abstained": off_topic_abstains, "sources": []})
        return httpx.Response(200, json={"abstained": not answerable_sources,
                                         "sources": answerable_sources})
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_a_healthy_stack_passes(capsys):
    assert smoke_test.run(stack([{"title": "Home"}], True), "http://gateway")
    assert capsys.readouterr().out.count("PASS") == 3


def test_an_answer_without_sources_fails(capsys):
    assert not smoke_test.run(stack([], True), "http://gateway")
    assert "FAIL  answerable question" in capsys.readouterr().out


def test_answering_an_off_topic_question_fails(capsys):
    assert not smoke_test.run(stack([{"title": "Home"}], False), "http://gateway")
    assert "FAIL  off-topic" in capsys.readouterr().out
