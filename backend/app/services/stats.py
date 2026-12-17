# backend/app/services/stats.py
from dataclasses import dataclass
import math


@dataclass(frozen=True)
class ExperimentResult:
    control_cvr: float
    treatment_cvr: float
    relative_lift_pct: float
    z_score: float
    p_value: float
    srm_chi_square: float
    srm_detected: bool
    is_significant: bool


def normal_cdf(x: float) -> float:
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def evaluate_ab_test(
    ctrl_impr: int,
    ctrl_conv: int,
    treat_impr: int,
    treat_conv: int,
    expected_ratio: float = 0.5,
    alpha: float = 0.05,
) -> ExperimentResult:
    if ctrl_impr <= 0 or treat_impr <= 0:
        raise ValueError("Control and treatment impressions must be strictly positive.")
    if not (0.0 < expected_ratio < 1.0):
        raise ValueError("expected_ratio must be strictly between 0 and 1.")

    total_impr = ctrl_impr + treat_impr

    # 1. Sample Ratio Mismatch (1 df Chi-Square, strict p < 0.001 gate = 10.828)
    exp_ctrl = total_impr * expected_ratio
    exp_treat = total_impr * (1.0 - expected_ratio)
    chi_sq = ((ctrl_impr - exp_ctrl) ** 2) / exp_ctrl + ((treat_impr - exp_treat) ** 2) / exp_treat
    srm_detected = chi_sq > 10.828

    # 2. Two-Proportion Z-Test
    p_c = ctrl_conv / ctrl_impr
    p_t = treat_conv / treat_impr
    p_pool = (ctrl_conv + treat_conv) / total_impr
    se = math.sqrt(p_pool * (1.0 - p_pool) * (1.0 / ctrl_impr + 1.0 / treat_impr))

    if se == 0.0:
        z_score, p_value = 0.0, 1.0
    else:
        z_score = (p_t - p_c) / se
        p_value = 2.0 * (1.0 - normal_cdf(abs(z_score)))

    lift_pct = ((p_t - p_c) / p_c * 100.0) if p_c > 0 else 0.0

    return ExperimentResult(
        control_cvr=round(p_c * 100, 4),
        treatment_cvr=round(p_t * 100, 4),
        relative_lift_pct=round(lift_pct, 2),
        z_score=round(z_score, 4),
        p_value=round(p_value, 6),
        srm_chi_square=round(chi_sq, 4),
        srm_detected=srm_detected,
        is_significant=(p_value < alpha) and not srm_detected,
    )
