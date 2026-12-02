"""DataProvider 的返回契约测试：用假 D.features，不依赖 qlib 数据包。"""

from __future__ import annotations

from datetime import date

import pandas as pd
import polars as pl
import pytest

from twilight.core.types import Frequency
from twilight.data.provider import DataProvider


@pytest.fixture
def fake_features(monkeypatch: pytest.MonkeyPatch) -> None:
    """替掉 qlib.data.D：provider 是函数内 import，换模块属性即可，不需要 qlib.init。"""
    index = pd.MultiIndex.from_arrays(
        [
            ["SH600000", "SH600000"],
            pd.to_datetime(["2024-01-02 00:00:00", "2024-01-03 00:00:00"]),
        ],
        names=["instrument", "datetime"],
    )
    frame = pd.DataFrame({"$close": [10.0, 10.5], "$factor": [1.0, 1.0]}, index=index)

    class FakeD:
        def features(self, **kwargs: object) -> pd.DataFrame:
            assert kwargs["freq"] == "day"
            return frame

    monkeypatch.setattr("qlib.data.D", FakeD())


def test_get_price_strips_dollar_and_normalizes_names(fake_features: None) -> None:
    df = DataProvider(Frequency.DAILY).get_price(
        ["SH600000"], date(2024, 1, 2), date(2024, 1, 3), fields=["$close", "$factor"]
    )
    assert df.columns == ["symbol", "date", "close", "factor"]
    assert df["symbol"].to_list() == ["SH600000", "SH600000"]
    assert df["close"].to_list() == [10.0, 10.5]


def test_get_price_date_column_matches_partition_store_dtype(fake_features: None) -> None:
    """Qlib 的 datetime[μs] 必须收成 pl.Date，否则和 raw 分区 join 会报 SchemaError。"""
    df = DataProvider().get_price(
        ["SH600000"], date(2024, 1, 2), date(2024, 1, 3), fields=["$close"]
    )
    assert df.schema["date"] == pl.Date
    assert df["date"].to_list() == [date(2024, 1, 2), date(2024, 1, 3)]
