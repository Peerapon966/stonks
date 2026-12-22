from typing import Any, Dict, List, Set, Tuple

from app.services.market_data import POPULAR_US_TICKERS

# ---------------------------------------------------------------------------
# Curated Plain-English ETF, Sector & Multi-Sector Equity Catalogs
# ---------------------------------------------------------------------------

SECTOR_BENCHMARK_ETFS: Dict[str, Dict[str, str]] = {
    "XLK": {"name": "Technology Select Sector SPDR", "pillar": "Technology & Semiconductors"},
    "XLV": {"name": "Health Care Select Sector SPDR", "pillar": "Healthcare & MedTech"},
    "XLF": {"name": "Financial Select Sector SPDR", "pillar": "Financials & Market Infrastructure"},
    "XLI": {"name": "Industrial Select Sector SPDR", "pillar": "Industrials, Waste & Infrastructure"},
    "XLP": {"name": "Consumer Staples Select Sector SPDR", "pillar": "Consumer Staples & Everyday Retail"},
    "XLE": {"name": "Energy Select Sector SPDR", "pillar": "Energy, Power & Utilities"},
    "XLY": {"name": "Consumer Discretionary Select Sector SPDR", "pillar": "Consumer Cyclical & E-Commerce"},
    "XLU": {"name": "Utilities Select Sector SPDR", "pillar": "Energy, Power & Utilities"},
    "XLC": {"name": "Communication Services Select Sector SPDR", "pillar": "Technology & Semiconductors"},
}

# (name, role, pillar, overlaps_mega_tech, blurb)
_RAW_CORE_ETFS: Dict[str, Tuple[str, str, str, bool, str]] = {
    "VOO": ("Vanguard S&P 500 ETF", "Cap-Weighted S&P 500 Core", "Broad US Index (Cap-Weighted)", True, "Tracks the 500 largest US companies weighted by size (~32% sits in Top-7 Mega-Cap Tech giants)."),
    "VTI": ("Vanguard Total Stock Market ETF", "Total US Market VOO Alternative", "Broad US Index (Total Market)", True, "Owns ~3,600 US large, mid, and small-cap stocks — broader than VOO's 500 companies at the same ultra-low 0.03% fee."),
    "RSP": ("Invesco S&P 500 Equal Weight ETF", "Equal-Weight VOO Complement / Anti-Concentration", "Equal-Weight / Value / Dividend US ETFs", False, "Owns the exact same 500 S&P companies as VOO at 0.2% each — cuts Mega-Cap Tech dominance from ~32% down to ~13%."),
    "SCHD": ("Schwab US Dividend Equity ETF", "Quality Dividend & Value VOO Complement", "Equal-Weight / Value / Dividend US ETFs", False, "100 cash-rich, profitable US dividend payers across Financials, Healthcare, Staples & Energy (~3.4% yield, minimal Tech overlap)."),
    "VIG": ("Vanguard Dividend Appreciation ETF", "Dividend-Growth Blue-Chip Core", "Equal-Weight / Value / Dividend US ETFs", False, "US blue-chip compounders that have raised dividends for 10+ consecutive years — smoother drawdowns than pure growth."),
    "AVUV": ("Avantis US Small Cap Value ETF", "Small-Cap Value Factor Diversifier", "Equal-Weight / Value / Dividend US ETFs", False, "Screens for profitable, cheaply valued smaller US companies — classic diversifier with near-zero overlap with VOO or Mega-Cap Tech."),
    "VXUS": ("Vanguard Total International Stock ETF", "All-World Outside US Diversifier", "International Ex-US Broad Exposure", False, "8,000+ stocks outside the US across Europe, Japan, Canada & Emerging Markets — 0% overlap with VOO or US stocks."),
    "VEA": ("Vanguard FTSE Developed Markets ETF", "Developed International Ex-US Core", "International Ex-US Broad Exposure", False, "Developed economies outside the US (Japan, UK, Europe, Canada, Australia) trading at lower valuations than US indices."),
    "QQQM": ("Invesco NASDAQ 100 ETF", "Low-Fee Nasdaq-100 Growth ETF", "Technology & Semiconductors", True, "Lower-fee buy-and-hold version of QQQ tracking top 100 non-financial Nasdaq companies (heavy Mega-Cap Tech concentration)."),
    "SCHG": ("Schwab US Large-Cap Growth ETF", "Low-Fee US Large-Cap Growth ETF", "Technology & Semiconductors", True, "Ultra-low-cost US large-cap growth basket (overlaps heavily with VOO's top tech names; best only if underweight growth)."),
    "SGOV": ("iShares 0-3 Month Treasury Bond ETF", "Risk-Free US Treasury Cash Yield", "Defensive Cash Yield & Gold", False, "Holds ultra-safe 0–3 month US Treasury bills — parks idle dry-powder cash to earn ~4–5% annualized yield with near-zero volatility."),
    "GLD": ("SPDR Gold Shares", "Gold / Macro & Inflation Ballast", "Defensive Cash Yield & Gold", False, "Backed by physical gold bullion — historically uncorrelated ballast during stock selloffs, geopolitical shocks, and USD weakness."),
}

CORE_ETF_CATALOG: Dict[str, Dict[str, Any]] = {
    sym: {"name": r[0], "role": r[1], "pillar": r[2], "overlaps_mega_tech": r[3], "blurb": r[4]}
    for sym, r in _RAW_CORE_ETFS.items()
}

# (pillar, bucket_fit, blurb)
_RAW_BROAD_EQUITIES: Dict[str, Tuple[str, str, str]] = {
    # Healthcare & MedTech
    "LLY": ("Healthcare & MedTech", "core", "Eli Lilly — global pharma leader in GLP-1 metabolic/obesity medicines, diabetes & oncology."),
    "UNH": ("Healthcare & MedTech", "core", "UnitedHealth Group — largest US health insurer & Optum healthcare data/care delivery network."),
    "ISRG": ("Healthcare & MedTech", "core", "Intuitive Surgical — dominant da Vinci robotic surgery systems earning recurring revenue on every procedure."),
    "ABBV": ("Healthcare & MedTech", "core", "AbbVie — cash-gushing immunology (Skyrizi/Rinvoq) & aesthetics pharma dividend compounder."),
    "TMO": ("Healthcare & MedTech", "core", "Thermo Fisher Scientific — essential lab instruments, reagents & biotech research tools ('picks & shovels' of medicine)."),
    "SYK": ("Healthcare & MedTech", "core", "Stryker — leading orthopedic implants, neurotechnology & hospital surgical equipment compounder."),
    "VRTX": ("Healthcare & MedTech", "satellite", "Vertex Pharmaceuticals — profitable biotech with cystic fibrosis monopoly expanding into pain & kidney therapies."),
    "JNJ": ("Healthcare & MedTech", "core", "Johnson & Johnson — AAA-rated pharmaceutical & MedTech stalwart with 60+ straight years of dividend raises."),
    "NVO": ("Healthcare & MedTech", "core", "Novo Nordisk — Danish global healthcare leader in diabetes and GLP-1 weight-loss treatments."),
    # Financials & Market Infrastructure
    "BRK-B": ("Financials & Market Infrastructure", "core", "Berkshire Hathaway — conglomerate owning GEICO insurance, BNSF railroad, utilities & $300B+ cash fortress."),
    "JPM": ("Financials & Market Infrastructure", "core", "JPMorgan Chase — #1 US commercial, consumer & investment bank with a fortress balance sheet."),
    "V": ("Financials & Market Infrastructure", "core", "Visa — global card payment tollbooth network processing trillions with 65%+ operating margins."),
    "MA": ("Financials & Market Infrastructure", "core", "Mastercard — global digital payment rail compounding cross-border travel and consumer spending."),
    "SPGI": ("Financials & Market Infrastructure", "core", "S&P Global — near-duopoly in corporate bond credit ratings, S&P stock indices & financial market data."),
    "BLK": ("Financials & Market Infrastructure", "core", "BlackRock — world's largest asset manager ($11T+ AUM) and owner of the iShares ETF platform."),
    "CB": ("Financials & Market Infrastructure", "core", "Chubb — premier global commercial & personal property-casualty insurer with disciplined underwriting."),
    "PGR": ("Financials & Market Infrastructure", "core", "Progressive — fast-compounding US auto & property insurer benefiting from pricing power and high interest income."),
    "GS": ("Financials & Market Infrastructure", "satellite", "Goldman Sachs — premier global M&A advisory, institutional trading & wealth management franchise."),
    # Industrials, Waste & Infrastructure
    "WM": ("Industrials, Waste & Infrastructure", "core", "Waste Management — North America's largest trash collection & landfill operator with recession-proof pricing power."),
    "RSG": ("Industrials, Waste & Infrastructure", "core", "Republic Services — #2 US essential waste & environmental services compounder with steady free cash flow."),
    "CAT": ("Industrials, Waste & Infrastructure", "core", "Caterpillar — global leader in construction, mining & backup data-center power generation machinery."),
    "ETN": ("Industrials, Waste & Infrastructure", "core", "Eaton — electrical grid modernization, data-center power hardware & aerospace systems compounder."),
    "GE": ("Industrials, Waste & Infrastructure", "core", "GE Aerospace — world's largest commercial & defense jet engine maker earning decades of maintenance revenue."),
    "LIN": ("Industrials, Waste & Infrastructure", "core", "Linde — world's largest industrial gas supplier locked into 15-year take-or-pay customer contracts."),
    "UNP": ("Industrials, Waste & Infrastructure", "core", "Union Pacific — irreplicable freight railroad network spanning 23 western US states."),
    "PWR": ("Industrials, Waste & Infrastructure", "satellite", "Quanta Services — #1 North American utility grid, transmission line & power infrastructure builder."),
    "LMT": ("Industrials, Waste & Infrastructure", "core", "Lockheed Martin — flagship aerospace & defense contractor (F-35, missile defense) with steady dividend yield."),
    "RTX": ("Industrials, Waste & Infrastructure", "core", "RTX Corp — commercial aircraft engines (Pratt & Whitney), Collins avionics & Raytheon defense systems."),
    # Consumer Staples & Everyday Retail
    "COST": ("Consumer Staples & Everyday Retail", "core", "Costco Wholesale — membership warehouse giant with 90%+ membership renewal rates and fierce customer loyalty."),
    "WMT": ("Consumer Staples & Everyday Retail", "core", "Walmart — #1 US grocery & everyday value retailer with surging e-commerce and high-margin ad revenue."),
    "TJX": ("Consumer Staples & Everyday Retail", "core", "TJX Companies — parent of TJ Maxx, Marshalls & HomeGoods off-price retail that thrives in any economy."),
    "PG": ("Consumer Staples & Everyday Retail", "core", "Procter & Gamble — everyday household staples (Tide, Pampers, Gillette) with 68+ years of dividend hikes."),
    "KO": ("Consumer Staples & Everyday Retail", "core", "Coca-Cola — asset-light global beverage powerhouse with high margins and a reliable ~3% dividend."),
    "MCD": ("Consumer Staples & Everyday Retail", "core", "McDonald's — global quick-service restaurant & franchise real-estate royalty compounder."),
    "HD": ("Consumer Cyclical & E-Commerce", "core", "Home Depot — #1 North American home improvement & professional contractor supply retailer."),
    "ORLY": ("Consumer Staples & Everyday Retail", "core", "O'Reilly Automotive — counter-cyclical auto replacement parts retailer famous for multi-decade share buybacks."),
    # Energy, Power & Utilities
    "XOM": ("Energy, Power & Utilities", "core", "Exxon Mobil — integrated oil, gas & LNG giant with ultra-low-cost Guyana & Permian assets (~3.3% dividend)."),
    "CVX": ("Energy, Power & Utilities", "core", "Chevron — global energy major returning billions via dividends (~4% yield) and buybacks."),
    "NEE": ("Energy, Power & Utilities", "core", "NextEra Energy — America's largest regulated electric utility (Florida Power & Light) + #1 renewables developer."),
    "CEG": ("Energy, Power & Utilities", "satellite", "Constellation Energy — largest US nuclear power fleet supplying 24/7 carbon-free baseload electricity."),
    "GEV": ("Energy, Power & Utilities", "satellite", "GE Vernova — gas power turbines, grid transformers & electrification equipment spin-off."),
    "VST": ("Energy, Power & Utilities", "satellite", "Vistra Corp — major competitive US natural gas & nuclear power generator riding surging electricity demand."),
    # International Leaders (Ex-US)
    "TSM": ("Technology & Semiconductors", "core", "Taiwan Semiconductor (TSMC) — essential foundry manufacturing virtually all advanced AI & smartphone chips."),
    "SAP": ("International Ex-US Broad Exposure", "core", "SAP SE — European enterprise software giant running mission-critical ERP systems for global corporations."),
    "TM": ("International Ex-US Broad Exposure", "core", "Toyota Motor — world's largest automaker and dominant leader in reliable hybrid vehicles."),
    "SONY": ("International Ex-US Broad Exposure", "core", "Sony Group — Japanese gaming (PlayStation), global music publishing, anime & smartphone camera sensor leader."),
    "NU": ("International Ex-US Broad Exposure", "satellite", "Nu Holdings (Nubank) — rapidly profitable digital banking platform serving 100M+ customers across Latin America."),
    "SE": ("International Ex-US Broad Exposure", "satellite", "Sea Limited — Southeast Asia's dominant Shopee e-commerce, SeaMoney digital finance & Garena gaming platform."),
    # Technology, Cloud & Consumer Platforms
    "AAPL": ("Technology & Semiconductors", "core", "Apple — iPhone hardware ecosystem + high-margin App Store/Services cash machine."),
    "MSFT": ("Technology & Semiconductors", "core", "Microsoft — Azure cloud, Office 365 enterprise software & AI platform titan."),
    "NVDA": ("Technology & Semiconductors", "core", "NVIDIA — dominant GPU hardware & CUDA software platform powering global AI data centers."),
    "GOOGL": ("Technology & Semiconductors", "core", "Alphabet — Google Search, YouTube, Google Cloud & Waymo autonomous driving parent."),
    "AMZN": ("Consumer Cyclical & E-Commerce", "core", "Amazon — dominant US e-commerce logistics network, AWS cloud leader & high-margin retail advertising."),
    "META": ("Technology & Semiconductors", "core", "Meta Platforms — Instagram, WhatsApp & Facebook digital advertising powerhouse."),
    "AVGO": ("Technology & Semiconductors", "core", "Broadcom — custom AI networking chips (ASICs) + mission-critical VMware enterprise infrastructure software."),
    "NFLX": ("Consumer Cyclical & E-Commerce", "core", "Netflix — global paid streaming leader compounding free cash flow via ad-tier growth and live events."),
    "CRWD": ("Technology & Semiconductors", "satellite", "CrowdStrike — cloud-native endpoint & identity cybersecurity platform for enterprises."),
    "PANW": ("Technology & Semiconductors", "core", "Palo Alto Networks — largest pure-play enterprise network & cloud cybersecurity platform."),
    "NOW": ("Technology & Semiconductors", "core", "ServiceNow — enterprise IT & workflow automation SaaS compounder with 98%+ renewal rates."),
    "ANET": ("Technology & Semiconductors", "satellite", "Arista Networks — high-speed Ethernet switching hardware connecting hyperscale AI cloud data centers."),
    "INTU": ("Technology & Semiconductors", "core", "Intuit — TurboTax, QuickBooks & Credit Karma small-business and tax software ecosystem."),
    "ADBE": ("Technology & Semiconductors", "core", "Adobe — Creative Cloud (Photoshop/Premiere) & Acrobat digital document software standard."),
    "UBER": ("Consumer Cyclical & E-Commerce", "satellite", "Uber Technologies — global ride-hailing, delivery & freight marketplace generating strong free cash flow."),
    "BKNG": ("Consumer Cyclical & E-Commerce", "core", "Booking Holdings — global online travel agency leader (Booking.com, Priceline, Agoda) with asset-light FCF."),
    "SHOP": ("Technology & Semiconductors", "satellite", "Shopify — operating system powering independent e-commerce merchants & checkout payments worldwide."),
    "SPOT": ("Consumer Cyclical & E-Commerce", "satellite", "Spotify — global audio, podcast & music streaming platform with expanding subscription margins."),
    "PLTR": ("Technology & Semiconductors", "satellite", "Palantir Technologies — AI & operational data analytics software for defense and commercial enterprises."),
    "MU": ("Technology & Semiconductors", "satellite", "Micron Technology — cyclical high-bandwidth memory (HBM) & DRAM chipmaker for AI servers."),
    "AMD": ("Technology & Semiconductors", "satellite", "Advanced Micro Devices — data-center EPYC CPUs and Instinct AI accelerator GPUs."),
    "ARM": ("Technology & Semiconductors", "satellite", "Arm Holdings — licenses energy-efficient CPU chip architecture used in 99% of smartphones & growing cloud servers."),
    "APP": ("Technology & Semiconductors", "satellite", "AppLovin — AI-driven mobile advertising & monetization engine."),
    "RDDT": ("Technology & Semiconductors", "satellite", "Reddit — human community forum monetizing high-intent search advertising and AI data licensing."),
    "TSLA": ("Consumer Cyclical & E-Commerce", "satellite", "Tesla — electric vehicles, Megapack grid battery storage, autonomous driving & robotics."),
}

BROAD_EQUITY_CATALOG: Dict[str, Dict[str, str]] = {
    sym: {"pillar": r[0], "bucket_fit": r[1], "blurb": r[2]}
    for sym, r in _RAW_BROAD_EQUITIES.items()
}

SCOUT_SCAN_UNIVERSE: List[str] = sorted(BROAD_EQUITY_CATALOG.keys())

ALL_DISCOVERY_PILLARS: List[str] = [
    "Healthcare & MedTech",
    "Financials & Market Infrastructure",
    "Industrials, Waste & Infrastructure",
    "Consumer Staples & Everyday Retail",
    "Energy, Power & Utilities",
    "Equal-Weight / Value / Dividend US ETFs",
    "International Ex-US Broad Exposure",
    "Defensive Cash Yield & Gold",
]

SP500_TOP_OVERLAP_GIANTS: Set[str] = {
    "AAPL", "MSFT", "NVDA", "AMZN", "GOOGL", "GOOG", "META", "AVGO", "TSLA", "BRK-B", "LLY", "JPM",
}
MEGA_TECH_GROWTH_TICKERS: Set[str] = {
    "AAPL", "MSFT", "NVDA", "AMZN", "GOOGL", "GOOG", "META", "AVGO", "ASML", "TSM",
    "AMD", "MU", "ARM", "ORCL", "CRM", "ADBE", "NOW", "CRWD", "PANW", "ANET", "PLTR",
    "SHOP", "NFLX", "TSLA", "APP", "RDDT", "INTU", "SNOW", "NET", "QQQ", "QQQM", "XLK", "SCHG", "VGT",
}
CAP_WEIGHTED_SP500_ETFS: Set[str] = {"VOO", "SPY", "IVV", "SPLG", "VTI", "ITOT", "SCHB"}

# Tickers that collide with common lowercase English words require UPPERCASE or $ prefix
CASE_SENSITIVE_CATALOG_SYMS: Set[str] = {
    "NOW", "COST", "APP", "NET", "ARM", "CAT", "V", "MA", "GE", "SE",
    "HD", "PG", "KO", "NU", "TM", "CB", "GS", "LIN", "WM", "PM", "DE",
}

UPPERCASE_ENGLISH_STOPWORDS: Set[str] = set(
    """
    A I AM AN AS AT BE BY CD CI DB DO EU FX GO HE ID IF IN IP IS IT ME MY NO NY OA OF OK ON OR OS PC PR QA SO TO TV UI UK UP US UX VS WE
    ADD ALL AND ANY API ARE ASK AVG BAD BIG BOT BUY CAN CAP CEO CFO CPI DAY DCA DIP END EPS ETF FAR FED FEE FEW FIT FOR FCF GDP GET GOT GPU HAD HAS HER HIM HIS HOW IMO IPO ITS LET LOL LOW MAX MAY MID MIN MIX MSG NEW NOT OFF OLD ONE OUR OUT OWN PAY PEG PER PUT RAW RED REQ ROE RSI RUN SAW SAY SEA SEC SEE SET SHE SMA TAX TBH THE THB TOO TOP TRY TWO USA USD USE VIX WAR WAY WEB WHO WHY WIN YET YOY YOU YTD
    ALSO AUTO BACK BANK BEAR BEST BETA BOND BOTH BULL CASH CHAT CHIP CORE DATA DATE DAYS DEBT DEEP DOES DONE DOWN DROP EACH ELSE EVEN EVER EXIT FAST FEEL FIND FISH FIVE FLAT FLOW FOUR FREE FROM FULL FUND GAIN GIVE GOLD GOOD GROW HALF HAND HARD HAVE HEAD HELP HERE HIGH HOLD IDEA INTO JUST KEEP KIND KNOW LAST LATE LEFT LESS LIFE LIKE LINE LINK LIST LIVE LOCK LONG LOOK LOSS LOST LOTS MADE MAIN MAKE MANY MEAN MEGA MENU MINE MISS MODE MORE MOST MOVE MUCH MUST NAME NEAR NEED NEWS NEXT NICE NONE NOTE NYSE ONCE ONLY OPEN OVER PAIR PART PAST PICK PLAN PLAY PLUS PORT PUSH RATE READ REAL REST RICH RIDE RISK ROLE ROOM RULE SAFE SAID SAME SAVE SCAN SELL SEND SHOW SIDE SIZE SKIP SLOW SOME SOON SPOT STAY STEP STOP SUCH SURE SWAP SYNC TAKE TALK TECH TELL TERM TEST THAN THAT THEM THEN THEY THIS TIME TOLD TOOK TRIM TRUE TURN TYPE UNIT UPON USED USER VERY VIEW WAIT WANT WARN WEEK WELL WENT WERE WHAT WHEN WIDE WILL WITH WORK YEAR ZERO ZONE ETFS
    ABOUT ABOVE ADDED AFTER AGAIN ALTER AMONG ASSET AVOID BASED BELOW BROAD BUILD CARRY CAUSE CHART CHEAP CHECK CLEAN CLEAR CLOSE CLOUD COULD COUNT COVER CRASH CYCLE DAILY DOING EARLY ENTER ENTRY EQUAL EVERY EXACT EXTRA FIRST FIXED FOCUS FOUND FRESH FUNDS GIVEN GOING GREAT GREEN GROUP HEAVY HELPS IDEAS INDEX KNOWN KNOWS LARGE LATER LEARN LEAVE LEVEL LIGHT LIMIT LOCAL LOOKS LOWER MACRO MAJOR MAKES MATCH MAYBE MEANS MIGHT MONEY MONTH MOVES NEVER NOTES OTHER OUTER OWNED OWNER PAPER PARTS PEACE PICKS PLACE PLAIN PLANS PLAYS POINT POWER PRICE PRINT PRIOR PROOF PULSE QUICK QUIET QUITE RADAR RAISE RALLY RANGE RATES RATIO REACH READY REPLY RESET RIGHT RISKS RISKY ROUND RULES SADLY SALES SAVED SCALE SCOUT SETUP SHARE SHIFT SHORT SHOWN SINCE SIZED SMALL SMART SOLID SOLVE SOUND SPACE SPEND SPLIT START STATE STAYS STILL STOCK STORE STUDY STYLE SUPER SWING TABLE TAKEN TAKES TAXES TEACH TERMS THEIR THEME THERE THESE THING THINK THIRD THOSE THREE TIGHT TIMES TODAY TOKEN TOTAL TOUCH TRACK TRADE TREND TRIED TRUST TRUTH TWICE TYPES UNDER UNTIL UPPER USING USUAL VALID VALUE WATCH WATER WHERE WHICH WHILE WHITE WHOLE WIDER WORLD WORSE WORST WORTH WOULD WRITE WRONG YIELD YOUNG
    """.split()
)

DISCOVERY_INTENT_KEYWORDS: Tuple[str, ...] = (
    "diversif", "alternative", "voo", "etf", "new stock", "new hold", "long hold",
    "long-term", "long term", "core stock", "fish", "outside", "other stock",
    "what else", "what to buy", "where to put", "deploy cash", "rotate", "rotation",
    "recommend", "suggest", "introduce", "scout", "idea", "opportunity", "sector",
    "defensive", "dividend", "international", "overlap", "concentrat", "compounder",
    "explore", "broader", "wider", "uncorrelated", "hedge", "rebalance",
)


def get_ticker_blurb(symbol: str) -> str:
    sym = (symbol or "").strip().upper()
    if sym in CORE_ETF_CATALOG:
        return f"{CORE_ETF_CATALOG[sym]['name']} ({CORE_ETF_CATALOG[sym]['role']}) — {CORE_ETF_CATALOG[sym]['blurb']}"
    if sym in BROAD_EQUITY_CATALOG:
        return BROAD_EQUITY_CATALOG[sym]["blurb"]
    if sym in SECTOR_BENCHMARK_ETFS:
        return f"{SECTOR_BENCHMARK_ETFS[sym]['name']} ({SECTOR_BENCHMARK_ETFS[sym]['pillar']})"
    for item in POPULAR_US_TICKERS:
        if item["symbol"] == sym:
            return f"{item['name']} ({item['type']})"
    return ""


_EXTRA_SYMBOL_PILLARS: Dict[str, str] = {
    sym: pillar
    for pillar, syms in (
        ("Technology & Semiconductors", ("ASML", "ORCL", "CRM", "INTC", "QCOM", "TXN", "AMAT", "LRCX", "KLAC")),
        ("Consumer Cyclical & E-Commerce", ("MELI", "ABNB", "BABA")),
        ("Financials & Market Infrastructure", ("AXP", "BAC", "WFC", "C", "MS", "SCHW", "COF")),
    )
    for sym in syms
}
_SECTOR_KEYWORD_PILLARS: Tuple[Tuple[Tuple[str, ...], str], ...] = (
    (("health",), "Healthcare & MedTech"),
    (("financ",), "Financials & Market Infrastructure"),
    (("industr", "basic material"), "Industrials, Waste & Infrastructure"),
    (("defensive", "staple"), "Consumer Staples & Everyday Retail"),
    (("energy", "utilit"), "Energy, Power & Utilities"),
    (("tech", "communicat"), "Technology & Semiconductors"),
    (("cyclical", "discretion"), "Consumer Cyclical & E-Commerce"),
)


def infer_holding_pillar(symbol: str, raw_sector: Any = None) -> str:
    sym = (symbol or "").strip().upper()
    if sym in CORE_ETF_CATALOG:
        return CORE_ETF_CATALOG[sym]["pillar"]
    if sym in SECTOR_BENCHMARK_ETFS:
        return SECTOR_BENCHMARK_ETFS[sym]["pillar"]
    if sym in CAP_WEIGHTED_SP500_ETFS:
        return "Broad US Index (Cap-Weighted)"
    if sym in BROAD_EQUITY_CATALOG:
        return BROAD_EQUITY_CATALOG[sym]["pillar"]
    if sym in _EXTRA_SYMBOL_PILLARS:
        return _EXTRA_SYMBOL_PILLARS[sym]

    sec = str(raw_sector or "").strip().lower()
    for keywords, pillar in _SECTOR_KEYWORD_PILLARS:
        if any(kw in sec for kw in keywords):
            return pillar
    return str(raw_sector).strip() if raw_sector and str(raw_sector).strip() else "Other / Unclassified"


def analyze_portfolio_diversification(
    enriched_holdings: List[Dict[str, Any]],
    available_cash_usd: float = 0.0,
) -> Dict[str, Any]:
    """Compute look-through concentration, VOO/mega-cap overlap, and missing diversification pillars."""
    pillar_weights: Dict[str, float] = {}
    held_syms: List[str] = []
    oversized_positions: List[Tuple[str, float, str]] = []
    cap_weighted_index_syms: List[str] = []
    cap_weighted_index_weight = 0.0
    sp500_overlap_giants_held: List[str] = []
    direct_tech_growth_weight = 0.0

    for h in enriched_holdings:
        sym = str(h.get("ticker") or "").strip().upper()
        if not sym:
            continue
        held_syms.append(sym)
        w = float(h.get("weight_pct") or 0.0)
        q = h.get("quant") or {}
        pillar = infer_holding_pillar(sym, q.get("sector"))
        pillar_weights[pillar] = round(pillar_weights.get(pillar, 0.0) + w, 1)

        if w >= 20.0:
            oversized_positions.append((sym, round(w, 1), (h.get("strategy_tag") or "core").upper()))
        if sym in CAP_WEIGHTED_SP500_ETFS:
            cap_weighted_index_syms.append(sym)
            cap_weighted_index_weight += w
        elif sym in SP500_TOP_OVERLAP_GIANTS:
            sp500_overlap_giants_held.append(sym)

        if sym in MEGA_TECH_GROWTH_TICKERS:
            direct_tech_growth_weight += w

    lookthrough_tech_growth_pct = round(
        direct_tech_growth_weight + (cap_weighted_index_weight * 0.32), 1
    )

    missing_pillars: List[str] = []
    underweight_pillars: List[str] = []
    for p in ALL_DISCOVERY_PILLARS:
        pw = pillar_weights.get(p, 0.0)
        if pw < 0.5:
            missing_pillars.append(p)
        elif pw < 6.0:
            underweight_pillars.append(f"{p} ({pw:.1f}%)")

    total_eq = sum(float(h.get("market_value_usd") or 0.0) for h in enriched_holdings)
    total_cap = total_eq + max(float(available_cash_usd or 0.0), 0.0)
    cash_pct = round((float(available_cash_usd) / total_cap * 100.0), 1) if total_cap > 0 else 0.0

    return {
        "held_tickers": held_syms,
        "pillar_weights": dict(sorted(pillar_weights.items(), key=lambda kv: -kv[1])),
        "oversized_positions": sorted(oversized_positions, key=lambda x: -x[1]),
        "cap_weighted_index_syms": cap_weighted_index_syms,
        "cap_weighted_index_weight_pct": round(cap_weighted_index_weight, 1),
        "sp500_overlap_giants_held": sp500_overlap_giants_held,
        "direct_tech_growth_weight_pct": round(direct_tech_growth_weight, 1),
        "lookthrough_tech_growth_pct": lookthrough_tech_growth_pct,
        "missing_pillars": missing_pillars,
        "underweight_pillars": underweight_pillars,
        "cash_pct_of_capital": cash_pct,
    }


def format_diversification_diagnosis_markdown(diag: Dict[str, Any]) -> str:
    if not diag.get("held_tickers"):
        return "- Portfolio currently holds 0 equities — full freedom to build a balanced Core ETF + multi-sector foundation."

    lines: List[str] = []
    pw_str = ", ".join(f"**{k}**: {v:.1f}%" for k, v in diag["pillar_weights"].items())
    lines.append(f"- **Current Exposure by Pillar (% of Equities):** {pw_str}")
    lines.append(
        f"- **Look-Through US Mega-Cap Tech/Growth Exposure:** ~{diag['lookthrough_tech_growth_pct']:.1f}% "
        f"(Direct Tech/Growth stocks: {diag['direct_tech_growth_weight_pct']:.1f}% + ~32% tech slice inside S&P 500 ETFs)"
    )

    if diag["cap_weighted_index_syms"] and diag["sp500_overlap_giants_held"]:
        idx_list = "/".join(diag["cap_weighted_index_syms"])
        giant_list = ", ".join(diag["sp500_overlap_giants_held"])
        lines.append(
            f"- **Hidden `{idx_list}` Overlap Alert:** User holds `{idx_list}` ({diag['cap_weighted_index_weight_pct']:.1f}%) "
            f"PLUS individual S&P 500 heavyweights ({giant_list}) that already dominate `{idx_list}`'s top holdings. "
            "Adding more cap-weighted S&P 500 or Mega-Cap Tech increases duplicate factor risk — prefer non-overlapping complements "
            "like `RSP` (Equal-Weight S&P 500), `SCHD`/`VIG` (Dividend Quality), `VXUS` (International ex-US), or `AVUV` (Small-Cap Value)."
        )

    if diag["oversized_positions"]:
        ov_txt = ", ".join(f"`{s}` ({w:.1f}%, {b})" for s, w, b in diag["oversized_positions"])
        lines.append(
            f"- **Single-Stock Concentration (>20% equity weight):** {ov_txt} — any future trim proceeds or new cash are prime candidates to rotate into missing pillars below."
        )

    if diag["missing_pillars"]:
        lines.append(
            "- **0% Allocation Pillars (Biggest Diversification Gaps to Explore):** "
            + ", ".join(diag["missing_pillars"])
        )
    if diag["underweight_pillars"]:
        lines.append(
            "- **Lightly Weighted Pillars (<6%):** " + ", ".join(diag["underweight_pillars"])
        )
    return "\n".join(lines)
