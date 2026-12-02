"""表格组件。"""

from __future__ import annotations

import streamlit as st


def display_dataframe(df, title: str = "") -> None:
    """展示 DataFrame（支持 Polars 和 Pandas）。"""
    if title:
        st.subheader(title)

    # Polars -> Pandas for streamlit
    if hasattr(df, "to_pandas"):
        df = df.to_pandas()

    st.dataframe(df, use_container_width=True)


def display_metrics(metrics: dict[str, float], columns: int = 4) -> None:
    """展示指标卡片。"""
    cols = st.columns(columns)
    for i, (key, value) in enumerate(metrics.items()):
        with cols[i % columns]:
            if isinstance(value, float):
                st.metric(key, f"{value:.4f}")
            else:
                st.metric(key, str(value))
