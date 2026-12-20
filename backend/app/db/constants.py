import copy
from typing import Any, Dict, Optional

VALID_STRATEGY_TAGS = ("core", "satellite", "trade")
STRATEGY_TAG_LABELS: Dict[str, str] = {
    "core": "CORE (Long-Term)",
    "satellite": "SATELLITE (Medium-Term)",
    "trade": "TRADE (Short-Term)",
}

VALID_WEALTH_BUCKETS = (
    "us_portfolio",
    "cash_emergency",
    "thai_retirement",
    "gold_crypto",
)
MANUAL_WEALTH_BUCKETS = (
    "cash_emergency",
    "thai_retirement",
    "gold_crypto",
)
VALID_ACCOUNT_CURRENCIES = ("THB", "USD")

MODEL_BASELINE_RETURN_PCT: Dict[str, float] = {
    "us_portfolio": 10.0,
    "cash_emergency": 2.0,
    "thai_retirement": 6.0,
    "gold_crypto": 8.0,
}
MODEL_BASELINE_INCOME_GROWTH_PCT = 5.0
MODEL_BASELINE_INFLATION_PCT = 2.5

VALID_WEALTH_ASSET_TYPES = (
    "CASH",
    "PVD",
    "RMF",
    "THAI_ESG",
    "SSF",
    "GOLD",
    "CRYPTO",
    "OTHER",
)
DEFAULT_BUCKET_ASSET_TYPE: Dict[str, str] = {
    "cash_emergency": "CASH",
    "thai_retirement": "PVD",
    "gold_crypto": "GOLD",
}
BUCKET_ALLOWED_ASSET_TYPES: Dict[str, tuple] = {
    "cash_emergency": ("CASH",),
    "thai_retirement": ("PVD", "RMF", "THAI_ESG", "SSF"),
    "gold_crypto": ("GOLD", "CRYPTO", "OTHER"),
}
VALID_WEALTH_TX_EVENTS = ("INIT", "BUY", "SELL", "YIELD", "VALUATION")

DEFAULT_MONEY_PLAN_BUCKET_CONFIG: Dict[str, Dict[str, Any]] = {
    "us_portfolio": {
        "label": "US Portfolio",
        "expected_return_pct": 10.0,
        "monthly_dca_thb": 15000.0,
        "target_allocation_pct": None,
        "is_liquid": True,
    },
    "cash_emergency": {
        "label": "Cash & Emergency Fund",
        "expected_return_pct": 2.0,
        "monthly_dca_thb": 3000.0,
        "target_allocation_pct": None,
        "is_liquid": True,
    },
    "thai_retirement": {
        "label": "Thai Tax-Advantaged & Retirement",
        "expected_return_pct": 6.0,
        "monthly_dca_thb": 0.0,
        "target_allocation_pct": None,
        "is_liquid": False,
    },
    "gold_crypto": {
        "label": "Gold & Crypto / Alternatives",
        "expected_return_pct": 8.0,
        "monthly_dca_thb": 2000.0,
        "target_allocation_pct": None,
        "is_liquid": True,
    },
}

DEFAULT_MONEY_PLAN_PROFILE: Dict[str, Any] = {
    "current_age": 28,
    "target_age": 40,
    "target_net_worth_thb": 40_000_000.0,
    "emergency_target_months": 6.0,
    "monthly_gross_salary_thb": 57_000.0,
    "annual_bonus_thb": 0.0,
    "monthly_living_burn_thb": 25_000.0,
    "pvd_employee_pct": 15.0,
    "pvd_employer_pct": 7.0,
    "annual_rmf_thb": 0.0,
    "annual_thai_esg_thb": 0.0,
    "other_tax_deductions_thb": 0.0,
    "sso_annual_thb": 9_000.0,
    "annual_income_growth_pct": 5.0,
    "inflation_rate_pct": 2.5,
    "trading_sleeve_pct": 25.0,
    "max_single_swing_pct": 10.0,
    "swing_horizon": "1-4w",
    "target_dry_powder_pct": 10.0,
    "life_phases": [],
    "bucket_config": copy.deepcopy(DEFAULT_MONEY_PLAN_BUCKET_CONFIG),
    "setup_completed": False,
}

VALID_SWING_HORIZONS = ("1-4w", "1-3m")


def normalize_strategy_tag(raw: Optional[str], required: bool = False) -> str:
    """Validate and normalize a holding strategy tag ('core' | 'satellite' | 'trade')."""
    val = (raw or "").strip().lower()
    if not val:
        if required:
            raise ValueError(
                "Strategy tag is required before investing (choose 'core', 'satellite', or 'trade')."
            )
        return ""
    if val not in VALID_STRATEGY_TAGS:
        raise ValueError(
            f"Invalid strategy tag '{val}'. Must be one of: core, satellite, trade."
        )
    return val


VALID_AI_PROVIDERS = ("openrouter", "opencode", "custom")
AI_PROVIDER_BASE_URLS: Dict[str, str] = {
    "openrouter": "https://openrouter.ai/api/v1",
    "opencode": "https://opencode.ai/zen/v1",
}

# Strictly USER CONFIG stored in SQLite (no system API keys or infrastructure secrets)
DEFAULT_SETTINGS: Dict[str, Any] = {
    "ai_provider": "openrouter",  # "openrouter" | "opencode" | "custom"
    "ai_custom_base_url": "",
    "ai_custom_api_key": "",
    "ai_provider_keys": {
        "openrouter": "",
        "opencode": "",
        "custom": "",
    },
    "ai_provider_models": {
        "openrouter": {"flagship": "", "news": ""},
        "opencode": {"flagship": "", "news": ""},
        "custom": {"flagship": "", "news": ""},
    },
    "ai_flagship_model": "anthropic/claude-opus-4.6",
    "ai_news_model": "",
    "enable_reasoning": True,
    "investor_level": "beginner",  # "beginner" | "intermediate" | "pro"
    "custom_advisor_prompt": "",
    "line_user_id": "",
    "line_enabled": False,
    "available_cash_usd": 0.0,
    "display_currency": "USD",
    "user_timezone": "UTC",
    "market_schedules": {
        "US": {
            "enabled": True,
            "offset_minutes": 30,
        }
    },
    "event_notifications_enabled": True,
    "event_channels": ["line"],
    "subscribed_events": [
        "login_success",
        "login_failed",
        "session_revoked",
        "portfolio_updated",
        "settings_updated",
    ],
    "line_link_code": "",
    "line_link_code_expires_at": "",
    "money_plan_weekly_digest_enabled": True,
    "money_plan_weekly_day": "sun",
    "money_plan_weekly_hour": 19,
    "money_plan_weekly_minute": 0,
    "money_plan_timezone": "Asia/Bangkok",
}


def clamp_offset_minutes(raw_minutes: Any, default: int = 30) -> int:
    """Clamp pre-market offset to [0, 1435] (0m to 23h 55m) snapped to 5-minute granularity."""
    try:
        val = int(round(float(raw_minutes)))
    except Exception:
        val = default
    val = max(0, min(1435, val))
    snapped = int(round(val / 5.0)) * 5
    return min(1435, max(0, snapped))


def normalize_market_schedules(raw: Any) -> Dict[str, Dict[str, Any]]:
    """Ensure every supported market has a normalized {enabled, offset_minutes} entry."""
    defaults = copy.deepcopy(DEFAULT_SETTINGS["market_schedules"])
    if not isinstance(raw, dict):
        return defaults
    normalized: Dict[str, Dict[str, Any]] = {}
    for market_id, def_cfg in defaults.items():
        incoming = raw.get(market_id)
        if isinstance(incoming, dict):
            normalized[market_id] = {
                "enabled": bool(incoming.get("enabled", def_cfg["enabled"])),
                "offset_minutes": clamp_offset_minutes(
                    incoming.get("offset_minutes", def_cfg["offset_minutes"]),
                    default=def_cfg["offset_minutes"],
                ),
            }
        else:
            normalized[market_id] = dict(def_cfg)
    for market_id, incoming in raw.items():
        if market_id not in normalized and isinstance(incoming, dict):
            normalized[market_id] = {
                "enabled": bool(incoming.get("enabled", True)),
                "offset_minutes": clamp_offset_minutes(
                    incoming.get("offset_minutes", 30), default=30
                ),
            }
    return normalized
