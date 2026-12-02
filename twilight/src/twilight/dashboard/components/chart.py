"""通用图表封装（Plotly）。"""

from __future__ import annotations

import plotly.graph_objects as go


def nav_chart(dates: list, nav_values: list, title: str = "净值曲线") -> go.Figure:
    """净值曲线图。"""
    fig = go.Figure()
    fig.add_trace(go.Scatter(x=dates, y=nav_values, mode="lines", name="净值"))
    fig.update_layout(title=title, xaxis_title="日期", yaxis_title="净值", template="plotly_white")
    return fig


def drawdown_chart(dates: list, drawdown_values: list, title: str = "回撤") -> go.Figure:
    """回撤图。"""
    fig = go.Figure()
    fig.add_trace(go.Scatter(x=dates, y=drawdown_values, fill="tozeroy", name="回撤"))
    fig.update_layout(title=title, xaxis_title="日期", yaxis_title="回撤", template="plotly_white")
    return fig


def ic_bar_chart(factor_names: list, ic_values: list, title: str = "因子 IC") -> go.Figure:
    """因子 IC 柱状图。"""
    fig = go.Figure()
    fig.add_trace(go.Bar(x=factor_names, y=ic_values, name="IC均值"))
    fig.update_layout(title=title, xaxis_title="因子", yaxis_title="IC", template="plotly_white")
    return fig


def scatter_chart(
    x: list, y: list, title: str = "", x_label: str = "", y_label: str = ""
) -> go.Figure:
    """散点图。"""
    fig = go.Figure()
    fig.add_trace(go.Scatter(x=x, y=y, mode="markers"))
    fig.update_layout(
        title=title, xaxis_title=x_label, yaxis_title=y_label, template="plotly_white"
    )
    return fig
