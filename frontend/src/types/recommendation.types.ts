// Mirrors backend/app/schemas/recommendation_schemas.py

import type { ProviderId } from "./provider.types";

export type InvestmentMode = "one_time" | "recurring";
export type RecurringFrequency = "monthly" | "yearly";
/** "default" is the built-in NIFTY 100; "index" uses `index_ids`. */
export type StockUniverseSource = "default" | "index" | "watchlist" | "custom";
export type AssetMix = "stocks" | "mutual_funds" | "mixed";
export type AssetType = "stock" | "mutual_fund";

/** Horizons a one-time stock plan can run for, in months. */
export const TRADE_PLAN_HORIZON_MONTHS = [1, 3, 6, 12, 24, 36] as const;

export type EntryAction = "buy_now" | "wait_for_pullback";
export type TradePlanStatus = "waiting_for_entry" | "open" | "target_hit" | "stop_hit" | "horizon_passed";

/** Rule-based entry / stop-loss / target for one stock, sized so the stop caps the loss. */
export interface StockTradePlan {
  action: EntryAction;
  entry_price: number;
  entry_zone_low: number;
  entry_zone_high: number;
  stop_loss: number;
  target_price: number;
  potential_gain_percent: number;
  potential_loss_percent: number;
  reward_to_risk: number;
  shares: number;
  position_cost: number;
  loss_if_stopped: number;
  gain_if_target: number;
}

export interface TradePlanSummary {
  horizon_months: number;
  /** ISO date: exit or review whatever is still open. */
  review_by: string;
  capital: number;
  target_return_percent: number;
  max_loss_percent: number;
  invested: number;
  cash_held_back: number;
  gain_if_all_targets: number;
  planned_return_percent: number;
  loss_if_all_stops: number;
  loss_if_all_stops_percent: number;
  meets_target: boolean;
  note: string;
}

export interface RecommendationRequest {
  investment_mode: InvestmentMode;
  amount: number;
  recurring_frequency: RecurringFrequency | null;
  risk_level: number;
  provider_id: ProviderId;
  model_name: string | null;
  asset_mix: AssetMix;
  universe_source: StockUniverseSource;
  index_ids: string[];
  custom_tickers: string[];
  horizon_months: number;
  target_return_percent: number;
  max_loss_percent: number;
}

/** Stock pre-score breakdown. */
export interface CandidateScore {
  momentum_score: number;
  quality_score: number;
  valuation_score: number;
  risk_fit_score: number;
  total_score: number;
}

/** Mutual fund pre-score breakdown. */
export interface FundScore {
  returns_score: number;
  risk_adjusted_score: number;
  downside_score: number;
  risk_fit_score: number;
  total_score: number;
}

export interface NewsHeadline {
  title: string;
  publisher: string | null;
  published_at: string | null;
  url: string | null;
}

export interface PortfolioAllocation {
  /** Stock ticker ("TCS.NS") or fund symbol ("MF:122639"). */
  ticker: string;
  asset_type?: AssetType;
  display_name?: string | null;
  /** Company name, or the full scheme name for a fund. */
  company_name: string;
  /** Sector for stocks, category for funds. */
  sector: string | null;
  weight_percent: number;
  amount: number;
  /** Share price, or NAV for a fund. */
  last_price: number;
  approx_whole_shares: number;
  approx_units?: number | null;
  rationale: string;
  /** One-time stock plans only. */
  trade_plan?: StockTradePlan | null;
}

export interface CandidateSummary {
  ticker: string;
  asset_type?: AssetType;
  display_name?: string | null;
  company_name: string;
  sector: string | null;
  last_price: number;
  return_1y_percent: number | null;
  cagr_3y_percent?: number | null;
  annualized_volatility_percent: number | null;
  trailing_pe: number | null;
  score: CandidateScore | FundScore;
  headlines: NewsHeadline[];
  was_picked: boolean;
}

export interface RecommendationResponse {
  id: number;
  created_at: string;
  investment_mode: InvestmentMode;
  recurring_frequency: RecurringFrequency | null;
  amount: number;
  risk_level: number;
  provider_id: ProviderId;
  model_name: string;
  asset_mix?: AssetMix;
  allocations: PortfolioAllocation[];
  summary: string;
  risk_notes: string[];
  candidates_considered: CandidateSummary[];
  skipped_tickers: Record<string, string>;
  /** Where the stocks came from, e.g. "NIFTY 100" (absent on older saved results). */
  stock_universe_label?: string | null;
  /** Stocks looked at before the shortlist. */
  stocks_screened?: number;
  /** One-time stock plans only. */
  trade_plan_summary?: TradePlanSummary | null;
  disclaimer: string;
}

export interface RecommendationHistoryItem {
  id: number;
  created_at: string;
  investment_mode: InvestmentMode;
  recurring_frequency: RecurringFrequency | null;
  amount: number;
  risk_level: number;
  provider_id: ProviderId;
  model_name: string;
  asset_mix?: AssetMix;
  picked_tickers: string[];
  picked_labels?: string[];
}

export interface HoldingPerformance {
  ticker: string;
  display_name: string;
  asset_type: AssetType;
  weight_percent: number;
  price_then: number;
  price_now: number | null;
  change_percent: number | null;
  plan_status?: TradePlanStatus | null;
}

/** GET /recommendations/{id}/performance — prices then vs now, before costs and taxes. */
export interface RecommendationPerformance {
  recommendation_id: number;
  created_at: string;
  checked_at: string;
  holdings: HoldingPerformance[];
  portfolio_change_percent: number | null;
  amount: number;
  value_now: number | null;
}
