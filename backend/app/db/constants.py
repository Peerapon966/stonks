import copy
from typing import Any, Dict, Optional

VALID_STRATEGY_TAGS = ("core", "satellite", "trade")
STRATEGY_TAG_LABELS: Dict[str, str] = {"core": "CORE (Long-Term)", "satellite": "SATELLITE (Medium-Term)", "trade": "TRADE (Short-Term)"}
VALID_WEALTH_BUCKETS = ("us_portfolio", "cash_emergency", "thai_retirement", "gold_crypto")
MANUAL_WEALTH_BUCKETS = ("cash_emergency", "thai_retirement", "gold_crypto")
VALID_ACCOUNT_CURRENCIES = ("THB", "USD")
VALID_SWING_HORIZONS = ("1-4w", "1-3m")
VALID_WEALTH_TX_EVENTS = ("INIT", "BUY", "SELL", "YIELD", "VALUATION")
VALID_AI_PROVIDERS = ("openrouter", "opencode", "custom")
AI_PROVIDER_BASE_URLS: Dict[str, str] = {"openrouter": "https://openrouter.ai/api/v1", "opencode": "https://opencode.ai/zen/v1"}

MODEL_BASELINE_RETURN_PCT: Dict[str, float] = {"us_portfolio": 10.0, "cash_emergency": 2.0, "thai_retirement": 6.0, "gold_crypto": 8.0}
MODEL_BASELINE_INCOME_GROWTH_PCT, MODEL_BASELINE_INFLATION_PCT = 5.0, 2.5
DEFAULT_BUCKET_ASSET_TYPE: Dict[str, str] = {"cash_emergency": "CASH", "thai_retirement": "PVD", "gold_crypto": "GOLD"}
BUCKET_ALLOWED_ASSET_TYPES: Dict[str, tuple] = {"cash_emergency": ("CASH",), "thai_retirement": ("PVD", "RMF", "THAI_ESG", "SSF"), "gold_crypto": ("GOLD", "CRYPTO", "OTHER")}

DEFAULT_MONEY_PLAN_BUCKET_CONFIG: Dict[str, Dict[str, Any]] = {
    bid: {"label": lbl, "expected_return_pct": MODEL_BASELINE_RETURN_PCT[bid], "monthly_dca_thb": dca, "target_allocation_pct": None, "is_liquid": liq}
    for bid, lbl, dca, liq in (
        ("us_portfolio", "US Portfolio", 15000.0, True),
        ("cash_emergency", "Cash & Emergency Fund", 3000.0, True),
        ("thai_retirement", "Thai Tax-Advantaged & Retirement", 0.0, False),
        ("gold_crypto", "Gold & Crypto / Alternatives", 2000.0, True),
    )
}

DEFAULT_MONEY_PLAN_PROFILE: Dict[str, Any] = {
    "current_age": 28, "target_age": 40, "target_net_worth_thb": 40_000_000.0, "emergency_target_months": 6.0,
    "monthly_gross_salary_thb": 57_000.0, "annual_bonus_thb": 0.0, "monthly_living_burn_thb": 25_000.0,
    "pvd_employee_pct": 15.0, "pvd_employer_pct": 7.0, "annual_rmf_thb": 0.0, "annual_thai_esg_thb": 0.0,
    "other_tax_deductions_thb": 0.0, "sso_annual_thb": 9_000.0, "annual_income_growth_pct": 5.0, "inflation_rate_pct": 2.5,
    "trading_sleeve_pct": 25.0, "max_single_swing_pct": 10.0, "swing_horizon": "1-4w", "target_dry_powder_pct": 10.0,
    "life_phases": [], "bucket_config": copy.deepcopy(DEFAULT_MONEY_PLAN_BUCKET_CONFIG), "setup_completed": False,
}

DEFAULT_SETTINGS: Dict[str, Any] = {
    "ai_provider": "openrouter", "ai_custom_base_url": "", "ai_custom_api_key": "",
    "ai_provider_keys": {"openrouter": "", "opencode": "", "custom": ""},
    "ai_provider_models": {"openrouter": {"flagship": "", "news": ""}, "opencode": {"flagship": "", "news": ""}, "custom": {"flagship": "", "news": ""}},
    "ai_flagship_model": "anthropic/claude-opus-4.6", "ai_news_model": "", "enable_reasoning": True,
    "investor_level": "beginner", "custom_advisor_prompt": "", "line_user_id": "", "line_enabled": False,
    "available_cash_usd": 0.0, "display_currency": "USD", "user_timezone": "UTC",
    "market_schedules": {"US": {"enabled": True, "offset_minutes": 30}},
    "event_notifications_enabled": True, "event_channels": ["line"],
    "subscribed_events": ["login_success", "login_failed", "session_revoked", "portfolio_updated", "settings_updated"],
    "line_link_code": "", "line_link_code_expires_at": "",
    "money_plan_weekly_digest_enabled": True, "money_plan_weekly_day": "sun",
    "money_plan_weekly_hour": 19, "money_plan_weekly_minute": 0, "money_plan_timezone": "Asia/Bangkok",
}


def normalize_strategy_tag(raw: Optional[str], required: bool = False) -> str:
    val = (raw or "").strip().lower()
    if not val:
        if required:
            raise ValueError("Strategy tag is required before investing (choose 'core', 'satellite', or 'trade').")
        return ""
    if val not in VALID_STRATEGY_TAGS:
        raise ValueError(f"Invalid strategy tag '{val}'. Must be one of: core, satellite, trade.")
    return val


def clamp_offset_minutes(raw_minutes: Any, default: int = 30) -> int:
    try: val = int(round(float(raw_minutes)))
    except Exception: val = default
    return min(1435, max(0, int(round(max(0, min(1435, val)) / 5.0)) * 5))


def normalize_market_schedules(raw: Any) -> Dict[str, Dict[str, Any]]:
    defaults = copy.deepcopy(DEFAULT_SETTINGS["market_schedules"])
    if not isinstance(raw, dict): return defaults
    out: Dict[str, Dict[str, Any]] = {}
    for mid, dcfg in defaults.items():
        inc = raw.get(mid)
        out[mid] = {
            "enabled": bool(inc.get("enabled", dcfg["enabled"])),
            "offset_minutes": clamp_offset_minutes(inc.get("offset_minutes", dcfg["offset_minutes"]), default=dcfg["offset_minutes"]),
        } if isinstance(inc, dict) else dict(dcfg)
    for mid, inc in raw.items():
        if mid not in out and isinstance(inc, dict):
            out[mid] = {"enabled": bool(inc.get("enabled", True)), "offset_minutes": clamp_offset_minutes(inc.get("offset_minutes", 30), default=30)}
    return out


def normalize_base_url(raw: Any) -> str:
    val = str(raw or "").strip().rstrip("/")
    return val[:-len("/chat/completions")].rstrip("/") if val.endswith("/chat/completions") else val
