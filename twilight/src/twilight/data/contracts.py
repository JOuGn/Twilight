"""统一数据契约。"""

from __future__ import annotations

from datetime import date, datetime
from enum import StrEnum
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class Market(StrEnum):
    CN = "cn"
    HK = "hk"
    US = "us"
    GLOBAL = "global"


class Exchange(StrEnum):
    SSE = "SSE"
    SZSE = "SZSE"
    BSE = "BSE"
    HKEX = "HKEX"
    NYSE = "NYSE"
    NASDAQ = "NASDAQ"
    CME = "CME"
    NYMEX = "NYMEX"
    COMEX = "COMEX"
    SGX = "SGX"
    OTHER = "OTHER"


class AssetType(StrEnum):
    EQUITY = "equity"
    INDEX = "index"
    BOND = "bond"
    FUND = "fund"
    FX = "fx"
    COMMODITY = "commodity"


class PriceType(StrEnum):
    RAW = "raw"
    FORWARD_ADJUSTED = "forward_adjusted"
    BACKWARD_ADJUSTED = "backward_adjusted"
    YIELD = "yield"
    SPOT = "spot"


class RunStatus(StrEnum):
    NORMAL = "normal"
    PARTIAL = "partial"
    FAILED = "failed"


class NotificationChannel(StrEnum):
    SERVERCHAN = "serverchan"


class ContractModel(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class SecurityContract(ContractModel):
    market: Market
    exchange: Exchange
    symbol: str = Field(min_length=1, max_length=64)
    asset_type: AssetType
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    timezone: str = Field(min_length=1, max_length=64)
    trade_date: date
    price_type: PriceType
    unit: str = Field(min_length=1, max_length=32)
    source: str = Field(min_length=1, max_length=64)
    source_time: datetime
    available_at: datetime
    schema_version: int = Field(default=1, ge=1)

    @field_validator("symbol")
    @classmethod
    def validate_symbol(cls, value: str) -> str:
        import re

        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:/-]*", value):
            raise ValueError("symbol 含非法字符")
        return value

    @field_validator("currency")
    @classmethod
    def normalize_currency(cls, value: str) -> str:
        return value.upper()

    @field_validator("timezone")
    @classmethod
    def validate_timezone(cls, value: str) -> str:
        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError) as exc:
            raise ValueError("timezone 必须是有效 IANA 时区") from exc
        return value

    @field_validator("source_time", "available_at")
    @classmethod
    def validate_aware_datetime(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("时间必须带时区")
        return value

    @model_validator(mode="after")
    def validate_availability(self) -> SecurityContract:
        if self.available_at < self.source_time:
            raise ValueError("available_at 不能早于 source_time")
        return self


class DailyBarContract(SecurityContract):
    open: float = Field(gt=0, allow_inf_nan=False)
    high: float = Field(gt=0, allow_inf_nan=False)
    low: float = Field(gt=0, allow_inf_nan=False)
    close: float = Field(gt=0, allow_inf_nan=False)
    volume: float = Field(ge=0, allow_inf_nan=False)
    amount: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    preclose: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    turn: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    tradestatus: int | None = Field(default=None)
    is_st: int | None = Field(default=None)
    pct_chg: float | None = Field(default=None, allow_inf_nan=False)

    @model_validator(mode="after")
    def validate_ohlc(self) -> DailyBarContract:
        if not self.low <= min(self.open, self.close) <= max(self.open, self.close) <= self.high:
            raise ValueError("OHLC 必须满足 low <= open/close <= high")
        return self


class MarketIssue(ContractModel):
    reason: str = Field(min_length=1, max_length=64)
    count: int = Field(ge=0)
    detail: str = Field(default="", max_length=500)


class MarketRunSummary(ContractModel):
    market: Market
    trade_date: date
    run_id: str = Field(min_length=1, max_length=64)
    expected_count: int = Field(ge=0)
    succeeded_count: int = Field(ge=0)
    missing_count: int = Field(ge=0)
    failed_count: int = Field(ge=0)
    status: RunStatus
    source: str = Field(min_length=1, max_length=64)
    source_time: datetime
    available_at: datetime
    schema_version: int = Field(default=1, ge=1)
    issues: list[MarketIssue] = Field(default_factory=list)

    @field_validator("source_time", "available_at")
    @classmethod
    def validate_aware_datetime(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("时间必须带时区")
        return value

    @model_validator(mode="after")
    def validate_counts(self) -> MarketRunSummary:
        if self.available_at < self.source_time:
            raise ValueError("available_at 不能早于 source_time")
        if self.succeeded_count + self.missing_count + self.failed_count != self.expected_count:
            raise ValueError("成功、缺失和失败数量之和必须等于预期数量")
        if self.status is RunStatus.NORMAL and (self.missing_count or self.failed_count):
            raise ValueError("正常状态不能有缺失或失败")
        if self.status is RunStatus.FAILED and not self.failed_count:
            raise ValueError("失败状态必须有失败数量")
        if self.status is RunStatus.PARTIAL and not (self.missing_count or self.failed_count):
            raise ValueError("部分完成状态必须有缺失或失败")
        return self


class NotificationMessage(ContractModel):
    channel: NotificationChannel = NotificationChannel.SERVERCHAN
    title: str = Field(min_length=1, max_length=200)
    desp: str = Field(min_length=1)
    short: str = Field(min_length=1, max_length=200)
    tags: list[str] = Field(default_factory=list, max_length=10)

    @field_validator("tags")
    @classmethod
    def validate_tags(cls, value: list[str]) -> list[str]:
        if any(not tag for tag in value):
            raise ValueError("tags 不能包含空字符串")
        return value
