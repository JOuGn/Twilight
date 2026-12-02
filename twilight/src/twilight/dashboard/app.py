"""Twilight cloud quant dashboard backed by PostgreSQL."""

from __future__ import annotations

import pandas as pd
import streamlit as st

from twilight.dashboard.repository import DashboardRepository
from twilight.data.pg.repository import ConfigurationError

st.set_page_config(
    page_title="Twilight 量化看板",
    layout="wide",
)


@st.cache_resource
def get_repository() -> DashboardRepository:
    return DashboardRepository()


st.title("Twilight 量化看板")
st.caption("数据源：云端 PostgreSQL · 看板为只读视图")

page = st.sidebar.radio(
    "功能",
    ["数据状态", "行情与因子", "股票池"],
)

try:
    repository = get_repository()
except ConfigurationError as exc:
    st.error(str(exc))
    st.stop()

if page == "数据状态":
    st.subheader("各市场最近采集状态")
    status_rows = repository.market_status()
    if status_rows:
        st.dataframe(pd.DataFrame(status_rows), use_container_width=True, hide_index=True)
    else:
        st.info("PostgreSQL 尚无采集汇总记录。")

    st.subheader("A 股日线覆盖")
    coverage_rows = repository.equity_coverage()
    if coverage_rows:
        coverage = pd.DataFrame(coverage_rows)
        st.dataframe(coverage, use_container_width=True, hide_index=True)
        st.bar_chart(coverage.set_index("trade_date")["symbols"])
    else:
        st.info("PostgreSQL 尚无 A 股日线。")

elif page == "行情与因子":
    st.subheader("个股行情")
    symbol = st.text_input("证券代码", value="300964.SZ").strip().upper()
    if symbol:
        bars = repository.security_bars(symbol)
        if bars:
            frame = pd.DataFrame(bars).sort_values("trade_date")
            st.dataframe(frame, use_container_width=True, hide_index=True)
            st.line_chart(frame.set_index("trade_date")["close"])
        else:
            st.info(f"未找到 {symbol} 的日线。")

    st.subheader("最新因子值")
    factor_name = st.text_input("因子名称", value="VOL_YZ_20").strip()
    if factor_name:
        factors = repository.latest_factors(factor_name)
        if factors:
            st.dataframe(pd.DataFrame(factors), use_container_width=True, hide_index=True)
        else:
            st.info(f"未找到因子 {factor_name}。")

else:
    st.subheader("当前股票池")
    pool_rows = repository.pool_counts()
    if pool_rows:
        st.dataframe(pd.DataFrame(pool_rows), use_container_width=True, hide_index=True)
    else:
        st.info("尚未建立股票池成员记录。")
