import asyncio
import os
import sys
from pathlib import Path
from unittest.mock import AsyncMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.services.ai_prompts import (
    CORE_BRIEFING_SYSTEM_PROMPT,
    WIDE_LENS_DISCOVERY_RULES,
    build_chat_runtime_directive,
    build_financial_context_prompt,
    build_scout_directive,
)
from app.services.market_catalog import (
    BROAD_EQUITY_CATALOG,
    CORE_ETF_CATALOG,
    SCOUT_SCAN_UNIVERSE,
    analyze_portfolio_diversification,
    format_diversification_diagnosis_markdown,
)
from app.services.market_discovery import (
    build_chat_market_enrichment,
    build_full_scout_dossier,
    extract_outside_tickers_from_message,
    has_discovery_intent,
    scan_long_term_core_candidates,
    select_core_etf_diversifiers,
)


def test_diversification_diagnosis_detects_voo_tech_overlap_and_missing_pillars():
    holdings = [
        {"ticker": "MELI", "weight_pct": 42.5, "market_value_usd": 4250.0, "strategy_tag": "satellite", "quant": {}},
        {"ticker": "GOOGL", "weight_pct": 18.0, "market_value_usd": 1800.0, "strategy_tag": "core", "quant": {}},
        {"ticker": "VOO", "weight_pct": 16.0, "market_value_usd": 1600.0, "strategy_tag": "core", "quant": {}},
        {"ticker": "MSFT", "weight_pct": 11.0, "market_value_usd": 1100.0, "strategy_tag": "core", "quant": {}},
        {"ticker": "ASML", "weight_pct": 7.5, "market_value_usd": 750.0, "strategy_tag": "trade", "quant": {}},
        {"ticker": "AMZN", "weight_pct": 5.0, "market_value_usd": 500.0, "strategy_tag": "core", "quant": {}},
    ]
    diag = analyze_portfolio_diversification(holdings, available_cash_usd=1000.0)

    assert diag["cap_weighted_index_syms"] == ["VOO"]
    assert set(diag["sp500_overlap_giants_held"]) == {"GOOGL", "MSFT", "AMZN"}
    assert diag["lookthrough_tech_growth_pct"] > 40.0
    assert ("MELI", 42.5, "SATELLITE") in diag["oversized_positions"]
    assert "Healthcare & MedTech" in diag["missing_pillars"]
    assert "Industrials, Waste & Infrastructure" in diag["missing_pillars"]
    assert "Consumer Staples & Everyday Retail" in diag["missing_pillars"]
    assert "Equal-Weight / Value / Dividend US ETFs" in diag["missing_pillars"]
    assert "International Ex-US Broad Exposure" in diag["missing_pillars"]

    md = format_diversification_diagnosis_markdown(diag)
    assert "Hidden `VOO` Overlap Alert" in md
    assert "RSP" in md and "SCHD" in md and "VXUS" in md
    assert "`MELI` (42.5%, SATELLITE)" in md


def test_outside_ticker_extraction_avoids_english_false_positives():
    held = {"VOO", "MSFT", "GOOGL"}

    # Lowercase common words ("now", "cost", "app") and abbreviations ("PC") must NOT false-trigger
    assert extract_outside_tickers_from_message("PC question right now about avg cost in our app", held) == []

    # Lowercase unambiguous tickers ("schd", "vxus", "rsp", "brk-b") DO match while excluding held "voo"
    extracted = extract_outside_tickers_from_message(
        "can you compare voo with schd, rsp, vxus, and brk.b?", held
    )
    assert extracted == ["SCHD", "RSP", "VXUS", "BRK-B"]

    # Explicit uppercase or $ticker for case-sensitive tickers ("COST", "$now", "WM") DO match
    extracted_cs = extract_outside_tickers_from_message("What about COST, WM, or $now for long hold?", held)
    assert "COST" in extracted_cs
    assert "WM" in extracted_cs
    assert "NOW" in extracted_cs

    assert has_discovery_intent("introduce me a new long hold or voo alternative") is True
    assert has_discovery_intent("how should i diversify my port") is True
    assert has_discovery_intent("Msg A") is False


def test_sector_diverse_core_and_etf_selection_plus_prompts():
    assert len(SCOUT_SCAN_UNIVERSE) >= 60
    assert {"RSP", "SCHD", "VXUS", "VTI", "AVUV", "SGOV", "GLD"}.issubset(CORE_ETF_CATALOG.keys())

    # Build synthetic batch metrics across all ETFs and broad equities
    fake_batch = {}
    for sym in list(CORE_ETF_CATALOG.keys()) + list(BROAD_EQUITY_CATALOG.keys()):
        fake_batch[sym] = {
            "ticker": sym,
            "price": 120.0,
            "change_1d_pct": 0.4,
            "change_5d_pct": 1.1,
            "change_1m_pct": 3.5,
            "change_3m_pct": 8.0,
            "sma_50": 118.5,
            "dist_sma50_pct": 1.2,
            "rsi_14": 44.0,
            "rel_volume": 1.1,
        }

    diag = analyze_portfolio_diversification(
        [
            {"ticker": "VOO", "weight_pct": 30.0, "market_value_usd": 3000.0, "strategy_tag": "core", "quant": {}},
            {"ticker": "MSFT", "weight_pct": 40.0, "market_value_usd": 4000.0, "strategy_tag": "core", "quant": {}},
            {"ticker": "NVDA", "weight_pct": 30.0, "market_value_usd": 3000.0, "strategy_tag": "core", "quant": {}},
        ]
    )
    etfs = select_core_etf_diversifiers(fake_batch, held_set={"VOO", "MSFT", "NVDA"}, diag=diag, max_etfs=5)
    etf_syms = [e["ticker"] for e in etfs]
    assert "VOO" not in etf_syms
    assert etf_syms[:3] == ["RSP", "SCHD", "VXUS"]

    async def _run_async_checks():
        with (
            patch("app.services.market_discovery.get_cached_discovery_metrics", AsyncMock(return_value=fake_batch)),
            patch("app.services.market_discovery.get_quotes_for_tickers", AsyncMock(return_value={s: fake_batch[s] for s in fake_batch})),
            patch("app.services.market_discovery.get_deep_catalysts_for_tickers", AsyncMock(return_value={})),
            patch("app.services.market_discovery.fetch_news_for_ticker", AsyncMock(return_value=[])),
            patch("app.services.market_discovery.list_watchlist", return_value=[{"ticker": "META", "notes": ""}]),
            patch("app.services.market_discovery.list_holdings", return_value=[{"ticker": "VOO", "shares": 3, "avg_cost_usd": 600.0, "strategy_tag": "core", "notes": ""}]),
            patch("app.services.market_discovery.get_ledger_performance_stats", return_value={"available_cash_usd": 1500.0}),
        ):
            core_picks = await scan_long_term_core_candidates(
                exclude_tickers=["VOO", "MSFT", "NVDA"], diag=diag, max_candidates=5
            )
            assert len(core_picks) == 5
            pillars = [c["pillar"] for c in core_picks]
            # Every single pick should come from a distinct non-tech pillar!
            assert len(set(pillars)) == 5
            assert "Technology & Semiconductors" not in pillars

            for focus in ("all", "core", "etf", "trades"):
                parts, disp, _, scan_cnt, meta = await build_full_scout_dossier(
                    focus=focus,
                    port_data={
                        "holdings": [
                            {
                                "ticker": "VOO",
                                "shares": 3,
                                "avg_cost_usd": 600.0,
                                "weight_pct": 100.0,
                                "unrealized_pnl_pct": 5.0,
                                "market_value_usd": 1890.0,
                                "strategy_tag": "core",
                                "quant": {},
                            }
                        ],
                        "summary": {
                            "available_cash_usd": 1500.0,
                            "cash_pct_of_capital": 44.2,
                            "total_market_value_usd": 1890.0,
                        },
                    },
                )
                assert meta["focus"] == focus
                assert scan_cnt > 0
                assert disp
                assert "PORTFOLIO CONCENTRATION" in "\n".join(parts)
                directive = build_scout_directive(focus)
                assert "Chart" in directive

            enrich_md = await build_chat_market_enrichment(
                user_message="Give me a voo alternative like schd and new long hold ideas",
                session_system_prompt="Legacy prompt",
            )
            assert "LIVE MARKET LOOKUP FOR MENTIONED OUTSIDE TICKERS" in enrich_md
            assert "SCHD" in enrich_md
            assert "WIDER MARKET DISCOVERY RADAR" in enrich_md

    asyncio.run(_run_async_checks())

    chat_dir = build_chat_runtime_directive(investor_level="beginner", channel="web")
    assert "PLENTY OF FISH IN THE SEA" in chat_dir
    assert "Core & Diversification Move" in CORE_BRIEFING_SYSTEM_PROMPT
    assert "Run'n Gun Swing Watchlist" in CORE_BRIEFING_SYSTEM_PROMPT
    assert WIDE_LENS_DISCOVERY_RULES in CORE_BRIEFING_SYSTEM_PROMPT

    ctx = build_financial_context_prompt(
        trading_date="2026-12-11",
        usd_thb_rate=34.0,
        macro_pulse={},
        enriched_holdings=[
            {
                "ticker": "VOO",
                "shares": 3,
                "avg_cost_usd": 600.0,
                "current_price_usd": 630.0,
                "market_value_usd": 1890.0,
                "day_change_pct": 0.3,
                "unrealized_pnl_usd": 90.0,
                "unrealized_pnl_pct": 5.0,
                "weight_pct": 60.0,
                "strategy_tag": "core",
                "notes": "",
                "quant": {},
            },
            {
                "ticker": "MSFT",
                "shares": 3,
                "avg_cost_usd": 420.0,
                "current_price_usd": 420.0,
                "market_value_usd": 1260.0,
                "day_change_pct": 0.1,
                "unrealized_pnl_usd": 0.0,
                "unrealized_pnl_pct": 0.0,
                "weight_pct": 40.0,
                "strategy_tag": "core",
                "notes": "",
                "quant": {},
            },
        ],
        raw_news_by_ticker={},
        available_cash_usd=500.0,
    )
    assert "PORTFOLIO CONCENTRATION & DIVERSIFICATION DIAGNOSIS" in ctx
    assert "Hidden `VOO` Overlap Alert" in ctx
