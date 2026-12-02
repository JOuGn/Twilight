"""risk 模块公共接口（Barra CNE5）。"""

from twilight.risk.covariance import (
    compute_factor_covariance,
    compute_specific_risk,
    structured_covariance,
)
from twilight.risk.descriptors import compute_all_descriptors
from twilight.risk.regression import RegressionResult, cross_sectional_wls, run_panel_regression
from twilight.risk.standardize import preprocess_factors, standardize_zscore, winsorize_mad

__all__ = [
    "RegressionResult",
    "compute_all_descriptors",
    "compute_factor_covariance",
    "compute_specific_risk",
    "cross_sectional_wls",
    "preprocess_factors",
    "run_panel_regression",
    "standardize_zscore",
    "structured_covariance",
    "winsorize_mad",
]
