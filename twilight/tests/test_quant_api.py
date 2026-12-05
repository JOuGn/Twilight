"""quant_api 契约：代码归一、数组等长/null 不补 0、ETag 稳定性。"""

from __future__ import annotations

from datetime import date

from scripts.quant_api import build_series, etag_of, normalize_code


def test_normalize_code_variants() -> None:
    assert normalize_code("SH600066") == "SH600066"
    assert normalize_code("600066.SH") == "SH600066"
    assert normalize_code("600066.sh") == "SH600066"
    assert normalize_code("bad") is None


def test_build_series_alignment_and_nulls() -> None:
    bars = [(date(2026, 1, 5), 10.0), (date(2026, 1, 6), 11.0), (date(2026, 1, 7), 9.9)]
    factors = [
        ("VOL_YZ_20", date(2026, 1, 5), 0.2),
        ("VOL_YZ_20", date(2026, 1, 7), 0.25),
        ("VOL_YZ_60", date(2026, 1, 6), None),
    ]
    pack = build_series("SH600066", bars, factors)
    assert pack["dates"] == ["2026-01-05", "2026-01-06", "2026-01-07"]
    assert pack["nav"] == [1.0, 1.1, 0.99]
    assert pack["ret"][0] == 0.0 and pack["ret"][1] == 0.1
    assert pack["factors"]["VOL_YZ_20"] == [0.2, None, 0.25]
    assert pack["factors"]["VOL_YZ_60"] == [None, None, None]
    assert len(pack["factors"]["VOL_YZ_20"]) == len(pack["dates"])


def test_etag_is_stable_and_payload_bound() -> None:
    a = {"code": "SH600066", "dates": ["2026-01-05"], "nav": [1.0]}
    b = {"nav": [1.0], "dates": ["2026-01-05"], "code": "SH600066"}
    c = {"code": "SH600066", "dates": ["2026-01-05"], "nav": [1.01]}
    assert etag_of(a) == etag_of(b)
    assert etag_of(a) != etag_of(c)
