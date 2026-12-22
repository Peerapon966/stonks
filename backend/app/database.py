"""Public database facade re-exporting domain repositories from `app.db.*`."""

from app.db.auth_repo import (  # noqa: F401
    consume_line_magic_ticket, create_auth_session, create_line_magic_ticket, generate_line_link_code,
    list_auth_sessions, purge_expired_tokens, revoke_all_auth_sessions, revoke_auth_session_by_id,
    revoke_auth_token, verify_auth_token,
)
from app.db.connection import (  # noqa: F401
    BASE_DIR, DB_PATH, ROOT_DIR, get_current_admin_password, get_db, get_env_var,
    init_db, is_auth_enabled, load_env_file, now_iso, sync_admin_password_from_env,
)
from app.db.constants import (  # noqa: F401
    DEFAULT_MONEY_PLAN_PROFILE, STRATEGY_TAG_LABELS, clamp_offset_minutes, normalize_market_schedules,
)
from app.db.ledger_repo import (  # noqa: F401
    apply_transaction, delete_holding, delete_watchlist_item, get_ledger_performance_stats,
    list_equity_snapshots, list_holdings, list_transactions, list_watchlist, override_holding,
    preview_transaction, record_equity_snapshot, undo_last_transaction, upsert_watchlist_item,
)
from app.db.money_plan_repo import (  # noqa: F401
    add_cfo_chat_turn, clear_cfo_chat_messages, create_wealth_account, delete_wealth_account,
    get_money_plan_profile, list_cfo_chat_messages, list_money_plan_digests, list_net_worth_snapshots,
    list_wealth_accounts, normalize_bucket_config, record_net_worth_snapshot, save_money_plan_digest,
    update_wealth_account, upsert_money_plan_profile,
)
from app.db.news_repo import get_news_snapshots, save_news_snapshots  # noqa: F401
from app.db.sessions_repo import (  # noqa: F401
    add_chat_message, add_chat_turn_atomic, create_daily_session, deduplicate_daily_sessions,
    delete_chat_turn, get_latest_session, get_previous_briefing_session, get_session_by_id,
    get_session_id_by_trading_date, get_session_messages, is_session_chat_ready, list_recent_sessions,
    purge_old_sessions, search_sessions_and_chats,
)
from app.db.settings_repo import get_public_settings, get_settings, update_settings  # noqa: F401
from app.db.wealth_ledger_repo import (  # noqa: F401
    apply_wealth_transaction, can_undo_last_wealth_transaction, get_wealth_ledger_aggregates,
    get_ytd_tax_deductible_totals, list_wealth_transactions, record_checkin_valuations,
    undo_last_wealth_transaction,
)
