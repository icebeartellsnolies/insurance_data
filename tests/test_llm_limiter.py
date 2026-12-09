"""The generation rate limiter waits instead of sending over the per-minute budget."""
from services.generation.llm import RateLimiter


class FakeClock:
    """Time moves only when sleep() is called, so the tests run instantly."""

    def __init__(self):
        self.now = 0.0
        self.slept = []

    def clock(self):
        return self.now

    def sleep(self, seconds):
        self.slept.append(seconds)
        self.now += seconds


def make(tpm=1000, rpm=100):
    fake = FakeClock()
    return RateLimiter(tpm, rpm, clock=fake.clock, sleep=fake.sleep), fake


def test_sends_immediately_while_under_budget():
    limiter, fake = make(tpm=1000)
    _, waited = limiter.acquire(400)
    _, waited_again = limiter.acquire(400)
    assert waited == 0 and waited_again == 0
    assert fake.slept == []


def test_waits_for_the_window_when_token_budget_is_full():
    limiter, fake = make(tpm=1000)
    limiter.acquire(800)
    _, waited = limiter.acquire(400)  # 800 + 400 > 1000, so wait for the first call to expire
    assert waited == 60
    assert fake.now == 60


def test_waits_when_request_budget_is_full():
    limiter, fake = make(tpm=10_000, rpm=2)
    limiter.acquire(10)
    limiter.acquire(10)
    _, waited = limiter.acquire(10)
    assert waited == 60


def test_settle_replaces_the_estimate_with_actual_usage():
    limiter, fake = make(tpm=1000)
    entry, _ = limiter.acquire(900)  # estimate too high
    limiter.settle(entry, 100)       # Groq reported only 100
    _, waited = limiter.acquire(800)  # fits now that the estimate is corrected
    assert waited == 0


def test_request_larger_than_the_whole_budget_is_sent_alone():
    limiter, fake = make(tpm=1000)
    _, waited = limiter.acquire(5000)  # would never fit, so it is capped and sent
    assert waited == 0


def test_old_calls_leave_the_window():
    limiter, fake = make(tpm=1000)
    limiter.acquire(1000)
    fake.now = 61  # the first call is now more than a minute old
    _, waited = limiter.acquire(1000)
    assert waited == 0
