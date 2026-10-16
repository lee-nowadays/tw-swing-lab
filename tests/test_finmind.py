import pytest

from twswing.data.finmind import FinMindClient, FinMindError, FinMindPermissionError


class FakeResponse:
    def __init__(self, status_code, data=None, text=""):
        self.status_code = status_code
        self._data = data
        self.text = text

    def json(self):
        return {"data": self._data or []}


class FakeSession:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = 0

    def get(self, url, params, headers, timeout):
        self.calls += 1
        return self.responses.pop(0)


class FakeClock:
    def __init__(self):
        self.now = 0.0
        self.slept = []

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.slept.append(seconds)
        self.now += seconds


def make_client(responses, max_per_hour=580):
    clock = FakeClock()
    session = FakeSession(responses)
    client = FinMindClient("tok", max_per_hour=max_per_hour, session=session, sleep=clock.sleep, clock=clock)
    return client, session, clock


def test_returns_dataframe_on_success():
    client, _, _ = make_client([FakeResponse(200, [{"date": "2024-01-02", "close": 1.0}])])
    df = client.fetch("TaiwanStockPrice", data_id="2330")
    assert df.to_dict("records") == [{"date": "2024-01-02", "close": 1.0}]


def test_retries_402_with_backoff_then_succeeds():
    client, session, clock = make_client([FakeResponse(402), FakeResponse(402), FakeResponse(200, [{"a": 1}])])
    assert len(client.fetch("TaiwanStockPrice")) == 1
    assert session.calls == 3
    assert clock.slept == [10, 30]


def test_gives_up_after_backoff_exhausted():
    client, _, _ = make_client([FakeResponse(503)] * 10)
    with pytest.raises(FinMindError):
        client.fetch("TaiwanStockPrice")


def test_paid_dataset_raises_permission_error_without_retry():
    client, session, _ = make_client([FakeResponse(400, text="Your level is register.")])
    with pytest.raises(FinMindPermissionError):
        client.fetch("TaiwanStockPriceAdj")
    assert session.calls == 1


def test_waits_when_hourly_quota_is_used_up():
    client, _, clock = make_client([FakeResponse(200)] * 3, max_per_hour=2)
    for _ in range(3):
        client.fetch("TaiwanStockPrice")
    assert len(clock.slept) == 1
    assert clock.slept[0] == pytest.approx(3601)
