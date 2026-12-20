import { Currency, FxInfo } from './types';

export type WealthBucketId =
  | 'us_portfolio'
  | 'cash_emergency'
  | 'thai_retirement'
  | 'gold_crypto';

export type ManualWealthBucketId = Exclude<WealthBucketId, 'us_portfolio'>;

export type WealthAssetType =
  | 'CASH'
  | 'PVD'
  | 'RMF'
  | 'THAI_ESG'
  | 'SSF'
  | 'GOLD'
  | 'CRYPTO'
  | 'OTHER';

export type WealthTxEventType = 'INIT' | 'BUY' | 'SELL' | 'YIELD' | 'VALUATION';

export interface WealthTransaction {
  id: number;
  account_id: number;
  bucket: ManualWealthBucketId;
  asset_type: WealthAssetType;
  account_name: string;
  currency: Currency;
  event_type: WealthTxEventType;
  amount: number;
  amount_thb?: number;
  resulting_balance: number;
  resulting_cost_basis: number;
  realized_pnl: number;
  realized_pnl_thb?: number;
  valuation_delta: number;
  valuation_delta_thb?: number;
  tx_date: string;
  notes: string;
  created_at: string;
}

export interface BucketPerformanceItem {
  bucket: WealthBucketId;
  value_thb: number;
  principal_invested_thb: number;
  unrealized_pnl_thb: number;
  realized_pnl_thb: number;
  yield_thb: number;
  total_pnl_thb: number;
  actual_return_pct: number;
  model_annual_return_pct: number;
  expected_return_sofar_pct: number;
  alpha_vs_expected_pct: number;
  days_tracked: number;
  status: 'outperforming' | 'on_pace' | 'underperforming' | 'safety_net' | 'empty' | string;
}

export interface PositionPerfHighlight {
  bucket: WealthBucketId;
  name: string;
  asset_type: string;
  pnl_thb: number;
  return_pct: number;
}

export interface MoneyPlanPerformance {
  model_baselines: {
    bucket_returns_pct: Record<WealthBucketId, number>;
    annual_income_growth_pct: number;
    inflation_rate_pct: number;
  };
  total_principal_invested_thb: number;
  total_investment_pnl_thb: number;
  total_actual_return_pct: number;
  closed_win_count: number;
  closed_loss_count: number;
  closed_win_rate_pct: number | null;
  buckets: Record<WealthBucketId, BucketPerformanceItem>;
  top_winners: PositionPerfHighlight[];
  top_laggards: PositionPerfHighlight[];
  recent_wealth_transactions: WealthTransaction[];
  can_undo_wealth_transaction: boolean;
}

export interface BucketConfigEntry {
  label?: string;
  expected_return_pct: number;
  monthly_dca_thb: number;
  target_allocation_pct: number | null;
  is_liquid?: boolean;
}

export type SwingHorizon = '1-4w' | '1-3m';

export interface LifePhase {
  id: string;
  label: string;
  start_age: number;
  end_age: number;
  monthly_dca_thb: number;
  annual_bonus_thb: number;
  notes: string;
}

export interface MilestoneStep {
  amount_thb: number;
  label: string;
  achieved: boolean;
  is_next: boolean;
  progress_pct: number;
  projected_age: number | null;
  projected_year: number | null;
}

export interface TradingProfileSummary {
  trading_sleeve_pct: number;
  max_single_swing_pct: number;
  swing_horizon: SwingHorizon;
  swing_horizon_label: string;
  target_dry_powder_pct: number;
  actual_trading_sleeve_usd: number;
  actual_trading_sleeve_pct: number;
  target_trading_sleeve_usd: number;
  remaining_trading_sleeve_usd: number;
  max_single_swing_usd: number;
  max_single_swing_thb: number;
  actual_dry_powder_usd: number;
  actual_dry_powder_pct: number;
  target_dry_powder_usd: number;
  dry_powder_gap_usd: number;
  dry_powder_status: 'ready' | 'build_cash' | 'excess' | string;
}

export interface CfoChatMessage {
  id: number;
  role: 'user' | 'assistant';
  channel: 'web' | 'line';
  content: string;
  images?: string[];
  created_at: string;
}

export interface MoneyPlanProfile {
  current_age: number;
  target_age: number;
  target_net_worth_thb: number;
  emergency_target_months: number;
  monthly_gross_salary_thb: number;
  annual_bonus_thb: number;
  monthly_living_burn_thb: number;
  pvd_employee_pct: number;
  pvd_employer_pct: number;
  annual_rmf_thb: number;
  annual_thai_esg_thb: number;
  other_tax_deductions_thb: number;
  sso_annual_thb: number;
  annual_income_growth_pct: number;
  inflation_rate_pct: number;
  trading_sleeve_pct: number;
  max_single_swing_pct: number;
  swing_horizon: SwingHorizon;
  target_dry_powder_pct: number;
  life_phases: LifePhase[];
  bucket_config: Record<WealthBucketId, BucketConfigEntry>;
  setup_completed: boolean;
  updated_at: string | null;
}

export interface WealthAccount {
  id: number;
  bucket: ManualWealthBucketId;
  asset_type: WealthAssetType;
  name: string;
  currency: Currency;
  balance: number;
  balance_thb: number;
  balance_usd: number;
  cost_basis: number;
  cost_basis_thb?: number;
  unrealized_pnl?: number;
  unrealized_pnl_thb?: number;
  realized_pnl?: number;
  realized_pnl_thb?: number;
  yield_earned?: number;
  yield_earned_thb?: number;
  total_pnl?: number;
  total_pnl_thb?: number;
  return_pct?: number;
  is_liquid: boolean;
  notes: string;
  last_checked_at: string;
  created_at: string;
  updated_at: string;
  days_since_checkin: number | null;
  is_stale: boolean;
}

export interface WealthBucketDetail {
  id: WealthBucketId;
  label: string;
  short_label: string;
  description: string;
  is_auto: boolean;
  default_liquid: boolean;
  value_thb: number;
  value_usd: number;
  weight_pct: number;
  expected_return_pct: number;
  monthly_dca_thb: number;
  performance?: BucketPerformanceItem;
  accounts: WealthAccount[];
  account_count: number;
}

export interface MoneyPlanSummary {
  total_net_worth_thb: number;
  total_net_worth_usd: number;
  liquid_net_worth_thb: number;
  liquid_net_worth_usd: number;
  retirement_locked_thb: number;
  retirement_locked_usd: number;
  liquid_pct: number;
  us_portfolio_thb: number;
  us_portfolio_usd: number;
  target_net_worth_thb: number;
  goal_progress_pct: number;
  gap_to_goal_thb: number;
  years_to_target: number;
  on_track: boolean;
  projected_base_at_target_thb: number;
  projected_real_at_target_thb: number;
  projected_gap_at_target_thb: number;
  blended_cagr_pct: number;
  emergency_cash_thb: number;
  emergency_target_thb: number;
  emergency_gap_thb: number;
  runway_months: number;
  target_runway_months: number;
  runway_status: 'healthy' | 'building' | 'low' | 'unset' | string;
  stale_accounts_count: number;
  oldest_checkin_days: number | null;
}

export interface MoneyPlanCashflow {
  monthly_gross_salary_thb: number;
  monthly_take_home_ex_bonus_thb: number;
  monthly_living_burn_thb: number;
  monthly_investable_surplus_thb: number;
  total_discretionary_dca_thb: number;
  auto_retirement_monthly_thb: number;
  total_monthly_wealth_building_thb: number;
  monthly_unallocated_cashflow_thb: number;
  required_discretionary_dca_thb: number;
  monthly_dca_gap_thb: number;
  savings_rate_pct: number;
  annual_bonus_gross_thb: number;
  annual_bonus_net_est_thb: number;
}

export interface AllocationBucketRow {
  bucket: WealthBucketId;
  label: string;
  short_label: string;
  value_thb: number;
  current_pct: number;
  model_annual_return_pct: number;
  principal_invested_thb: number;
  total_pnl_thb: number;
  actual_return_pct: number;
  expected_return_sofar_pct: number;
  alpha_vs_expected_pct: number;
  status: 'outperforming' | 'on_pace' | 'underperforming' | 'safety_net' | 'empty' | string;
  configured_monthly_dca_thb: number;
  suggested_next_dca_thb: number;
}

export interface MoneyPlanAllocation {
  total_monthly_dca_thb: number;
  buckets: AllocationBucketRow[];
}

export interface TrajectoryPoint {
  year_offset: number;
  calendar_year: number;
  age: number;
  nominal_bear_thb: number;
  nominal_base_thb: number;
  nominal_bull_thb: number;
  real_bear_thb: number;
  real_base_thb: number;
  real_bull_thb: number;
  checkpoint_target_thb: number;
}

export interface MoneyPlanTrajectory {
  current_age: number;
  target_age: number;
  years: number;
  inflation_rate_pct: number;
  annual_income_growth_pct: number;
  uses_life_phases?: boolean;
  eta_age_at_current_pace?: number | null;
  required_annual_dca_ramp_pct?: number | null;
  projected_bear_at_target_thb: number;
  projected_base_at_target_thb: number;
  projected_bull_at_target_thb: number;
  projected_real_base_at_target_thb: number;
  points: TrajectoryPoint[];
}

export interface ThaiTaxBracketRow {
  min_thb: number;
  max_thb: number | null;
  rate_pct: number;
  taxable_in_band_thb: number;
  tax_in_band_thb: number;
  is_current_band: boolean;
}

export interface ThaiTaxSummary {
  annual_salary_thb: number;
  annual_bonus_thb: number;
  annual_gross_thb: number;
  deductions: {
    expense_deduction_thb: number;
    personal_allowance_thb: number;
    sso_thb: number;
    pvd_employee_thb: number;
    rmf_thb: number;
    thai_esg_thb: number;
    other_thb: number;
    total_deductions_thb: number;
  };
  pvd: {
    employee_pct: number;
    employer_pct: number;
    employee_monthly_thb: number;
    employer_monthly_thb: number;
    employee_annual_thb: number;
    employer_annual_thb: number;
    combined_annual_thb: number;
  };
  quotas: {
    retirement_used_thb: number;
    retirement_cap_thb: number;
    remaining_retirement_quota_thb: number;
    thai_esg_used_thb: number;
    thai_esg_cap_thb: number;
    remaining_thai_esg_quota_thb: number;
  };
  net_taxable_income_thb: number;
  estimated_annual_tax_thb: number;
  estimated_monthly_tax_thb: number;
  effective_tax_rate_pct: number;
  marginal_tax_bracket_pct: number;
  next_bracket_threshold_thb: number | null;
  next_bracket_rate_pct: number | null;
  headroom_to_next_bracket_thb: number | null;
  amount_in_top_band_thb: number;
  monthly_take_home_ex_bonus_thb: number;
  annual_net_cash_incl_bonus_thb: number;
  brackets: ThaiTaxBracketRow[];
  ytd_ledger?: {
    tax_year: number;
    rmf_bought_thb: number;
    thai_esg_bought_thb: number;
    rmf_tx_count: number;
    thai_esg_tx_count: number;
    annual_tax_saved_from_pvd_rmf_esg_thb: number;
  };
}

export interface TaxWhatIfResult {
  years_to_target: number;
  pvd_return_pct: number;
  redirect_return_pct: number;
  baseline: ThaiTaxSummary;
  candidate: ThaiTaxSummary;
  comparison: {
    annual_tax_delta_thb: number;
    monthly_liquid_cash_delta_thb: number;
    annual_liquid_cash_delta_thb: number;
    baseline_marginal_pct: number;
    candidate_marginal_pct: number;
    crossed_higher_bracket: boolean;
    thai_esg_to_stay_below_cliff_thb: number;
    baseline_flow_fv_at_target_thb: number;
    candidate_flow_fv_at_target_thb: number;
    net_wealth_delta_at_target_thb: number;
    breakeven_years: number | null;
    winner: 'candidate' | 'baseline' | 'tie';
  };
}

export interface NetWorthSnapshot {
  snapshot_date: string;
  usd_thb_rate: number;
  us_portfolio_thb: number;
  cash_emergency_thb: number;
  thai_retirement_thb: number;
  gold_crypto_thb: number;
  total_net_worth_thb: number;
  liquid_net_worth_thb: number;
  retirement_locked_thb: number;
  source: string;
  updated_at: string;
}

export interface MoneyPlanDigest {
  id: number;
  digest_type: string;
  created_at: string;
  total_net_worth_thb: number;
  goal_progress_pct: number;
  runway_months: number;
  markdown_content: string;
  model_used: string;
  sent_to_line: boolean;
}

export interface MoneyPlanDashboard {
  fx: FxInfo;
  profile: MoneyPlanProfile;
  summary: MoneyPlanSummary;
  cashflow: MoneyPlanCashflow;
  buckets: WealthBucketDetail[];
  accounts: WealthAccount[];
  allocation: MoneyPlanAllocation;
  trajectory: MoneyPlanTrajectory;
  milestones?: MilestoneStep[];
  trading_profile?: TradingProfileSummary;
  performance?: MoneyPlanPerformance;
  tax: ThaiTaxSummary;
  snapshots: NetWorthSnapshot[];
  digests: MoneyPlanDigest[];
}
