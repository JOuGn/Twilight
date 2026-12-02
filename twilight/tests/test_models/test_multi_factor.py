"""MultiFactorModel：train 落权重，predict 的加权 z 分和手算一致。"""

from __future__ import annotations

import statistics as st
from datetime import date

import polars as pl
import pytest

from twilight.models.train import MultiFactorModel

DAY1 = date(2024, 1, 2)
DAY2 = date(2024, 1, 3)


def _data() -> pl.DataFrame:
    rows: list[dict[str, object]] = []
    for dt in (DAY1, DAY2):
        for i in range(20):
            rows.append(
                {
                    "symbol": f"S{i:03d}",
                    "date": dt,
                    "F1": float(i),
                    "F2": float((i * 7) % 11),
                    "forward_return": 0.001 * i,
                }
            )
    return pl.DataFrame(rows)


def test_equal_weight_train_sets_half_half() -> None:
    model = MultiFactorModel()

    metrics = model.train(_data(), factor_cols=["F1", "F2"], method="equal")

    assert metrics["n_factors"] == 2
    assert model.factor_weights == {"F1": 0.5, "F2": 0.5}


def test_predict_score_matches_hand_computed_zscore_sum() -> None:
    model = MultiFactorModel()
    model.train(_data(), factor_cols=["F1", "F2"], method="equal")

    scored = model.predict(_data())

    assert scored.columns == ["symbol", "date", "score"]
    assert scored.height == 40

    day = _data().filter(pl.col("date") == DAY1)
    f1 = day["F1"].to_list()
    f2 = day["F2"].to_list()
    z1 = [(v - st.mean(f1)) / st.stdev(f1) for v in f1]
    z2 = [(v - st.mean(f2)) / st.stdev(f2) for v in f2]
    expected = [0.5 * a + 0.5 * b for a, b in zip(z1, z2)]

    got = scored.filter(pl.col("date") == DAY1).sort("symbol")["score"].to_list()
    assert got == pytest.approx(expected, abs=1e-9)


def test_ic_weighted_train_normalises_weights_and_predicts() -> None:
    """默认方法 ic_weighted 会真的调用 compute_ic，这条把训练到预测的链路走通。"""
    model = MultiFactorModel()

    metrics = model.train(_data(), factor_cols=["F1", "F2"], method="ic_weighted")

    weights = metrics["weights"]
    assert set(weights) == {"F1", "F2"}
    assert sum(weights.values()) == pytest.approx(1.0)
    # F1 与收益完全单调、F2 非单调 ⇒ F1 权重应更大
    assert weights["F1"] > weights["F2"]

    scored = model.predict(_data())
    assert scored.height == 40
    assert scored["score"].null_count() == 0


def test_train_without_any_factor_column_raises_instead_of_dividing_by_zero() -> None:
    """旧实现走 1.0 / len(factor_cols) ⇒ ZeroDivisionError。"""
    data = pl.DataFrame({"symbol": ["S000"], "date": [DAY1], "forward_return": [0.01]})

    with pytest.raises(ValueError, match="没有可用因子列"):
        MultiFactorModel().train(data, method="equal")


def test_predict_before_train_is_refused() -> None:
    with pytest.raises(RuntimeError, match="未训练"):
        MultiFactorModel().predict(_data())
