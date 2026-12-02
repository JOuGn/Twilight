"""证券代码归一的验收测试。"""

from __future__ import annotations

import pytest

from twilight.data.sources.symbols import exchange, normalize, to_baostock, to_qlib


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("sh.600000", "SH600000"),
        ("SH.600000", "SH600000"),
        ("600000.SH", "SH600000"),
        ("SH600000", "SH600000"),
        ("  sz.000001  ", "SZ000001"),
        ("000001.SZ", "SZ000001"),
        ("bj.830799", "BJ830799"),
        ("510300", "SH510300"),
        ("159915", "SZ159915"),
        ("430047", "BJ430047"),
    ],
)
def test_normalize_accepts_every_source_style(raw: str, expected: str) -> None:
    assert normalize(raw) == expected


@pytest.mark.parametrize("raw", ["sh.60000", "6000000", "abc", "SH6000000", "", "sz.abc"])
def test_normalize_rejects_ambiguous_codes(raw: str) -> None:
    with pytest.raises(ValueError):
        normalize(raw)


def test_normalize_is_idempotent() -> None:
    once = normalize("sh.600000")
    assert normalize(once) == once
    assert to_qlib("600000.SH") == once


@pytest.mark.parametrize(
    ("raw", "code", "market"),
    [
        ("600000.SH", "sh.600000", "SH"),
        ("sz000001", "sz.000001", "SZ"),
        ("830799", "bj.830799", "BJ"),
    ],
)
def test_exchange_views(raw: str, code: str, market: str) -> None:
    assert to_baostock(raw) == code
    assert exchange(raw) == market
