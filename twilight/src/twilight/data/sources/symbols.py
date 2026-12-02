"""证券代码归一。

每个源的写法都不同（baostock `sh.600000`、Qlib `SH600000`、tushare `600000.SH`、
东财六位纯数字），多源数据要合到一张表必须先落到同一个规范形式。
规范形式：交易所前缀大写 + 6 位数字，如 `SH600000` / `SZ000001`。
"""

from __future__ import annotations

import re

_CANONICAL = re.compile(r"^(SH|SZ|BJ)\d{6}$")
_EXCHANGES = ("SH", "SZ", "BJ")
_PREFIX_BY_EXCHANGE = {"SH": "sh", "SZ": "sz", "BJ": "bj"}


def normalize(raw: str) -> str:
    """把任意常见写法转成规范代码；无法识别时抛 ValueError。"""
    text = raw.strip().upper()
    if _CANONICAL.match(text):
        return text
    if "." in text:
        left, _, right = text.partition(".")
        if left in _EXCHANGES and right.isdigit() and len(right) == 6:
            return f"{left}{right}"
        if right in _EXCHANGES and left.isdigit() and len(left) == 6:
            return f"{right}{left}"
    if text.isdigit() and len(text) == 6:
        return f"{_exchange_for_digit_code(text)}{text}"
    raise ValueError(f"无法识别的证券代码: {raw!r}")


def _exchange_for_digit_code(code: str) -> str:
    """纯 6 位代码按号段判交易所（北交所 4/8 开头，沪市 6/9/5 开头，其余深市）。"""
    if code[0] in {"4", "8"}:
        return "BJ"
    if code[0] in {"6", "9", "5"}:
        return "SH"
    return "SZ"


def to_baostock(symbol: str) -> str:
    canonical = normalize(symbol)
    return f"{_PREFIX_BY_EXCHANGE[canonical[:2]]}.{canonical[2:]}"


def to_qlib(symbol: str) -> str:
    return normalize(symbol)


def to_ifind(symbol: str) -> str:
    """同花顺写法：6 位数字 + 交易所后缀，如 `600519.SH` / `920799.BJ`。

    实测 iFinD 会把已切换的北交所旧代码返回成新代码（请求 830799.BJ 得到 920799.BJ），
    所以这一层的输入输出不能当成同一主键，跨源并表要靠代码映射表，见 data/canonical.py。
    """
    canonical = normalize(symbol)
    return f"{canonical[2:]}.{canonical[:2]}"


def exchange(symbol: str) -> str:
    return normalize(symbol)[:2]
