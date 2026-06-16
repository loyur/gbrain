from skills.SupremeFormless.scoring.data_health import check_key_index_health


class FakeCursor:
    def __init__(self, present_codes):
        self.present_codes = present_codes
        self.query = ""

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def execute(self, query, _params=None):
        self.query = query

    def fetchone(self):
        if "to_regclass" in self.query:
            return ("stock_index_daily",)
        return ("20260508",)

    def fetchall(self):
        return [(code,) for code in self.present_codes]


class FakeConnection:
    def __init__(self, present_codes):
        self.present_codes = present_codes

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def cursor(self):
        return FakeCursor(self.present_codes)


def test_key_index_health_marks_missing_index(monkeypatch):
    monkeypatch.setattr(
        "skills.SupremeFormless.scoring.data_health.psycopg.connect",
        lambda *_args, **_kwargs: FakeConnection(["000001.SH", "399001.SZ"]),
    )

    health = check_key_index_health("postgresql://test", trade_date="20260508")

    assert health["data_health_risk"] is True
    assert health["reason"] == "missing_key_indices"
    assert health["missing_indices"] == [
        {"ts_code": "399006.SZ", "name": "创业板指"},
        {"ts_code": "000688.SH", "name": "科创50"},
        {"ts_code": "000300.SH", "name": "沪深300"},
    ]


def test_key_index_health_has_no_risk_when_complete(monkeypatch):
    monkeypatch.setattr(
        "skills.SupremeFormless.scoring.data_health.psycopg.connect",
        lambda *_args, **_kwargs: FakeConnection([
            "000001.SH",
            "399001.SZ",
            "399006.SZ",
            "000688.SH",
            "000300.SH",
        ]),
    )

    health = check_key_index_health("postgresql://test", trade_date="20260508")

    assert health["data_health_risk"] is False
    assert health["missing_indices"] == []
