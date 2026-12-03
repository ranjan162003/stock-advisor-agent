import { AlertTriangle, CheckCircle2 } from "lucide-react";

import type { PortfolioAllocation, TradePlanSummary } from "../../types/recommendation.types";
import { formatInr, formatInrPrecise, holdingLabel } from "../../utils/displayFormatters";
import { horizonLabel } from "../investment-form/TradePlanFields";

interface TradePlanCardProps {
  summary: TradePlanSummary;
  allocations: PortfolioAllocation[];
}

/** The plan as a whole (best case, worst case, cash kept back, goal verdict) and each stock's levels. */
export function TradePlanCard({ summary, allocations }: TradePlanCardProps) {
  const reviewBy = new Date(`${summary.review_by}T00:00:00`).toLocaleDateString("en-IN", {
    day: "numeric",
    month: "short",
    year: "numeric",
  });

  return (
    <section className="card trade-plan" aria-labelledby="trade-plan-title">
      <div className="card__title-row">
        <h2 id="trade-plan-title" className="card__title">
          Trade plan · {horizonLabel(summary.horizon_months)}
        </h2>
        <span className={`trade-plan__verdict trade-plan__verdict--${summary.meets_target ? "good" : "warning"}`}>
          {summary.meets_target ? <CheckCircle2 size={15} aria-hidden="true" /> : <AlertTriangle size={15} aria-hidden="true" />}
          {summary.meets_target ? "Can reach" : "Falls short of"} your {summary.target_return_percent}% goal
        </span>
      </div>

      <dl className="trade-plan__stats">
        <div>
          <dt>If every target is hit</dt>
          <dd className="trade-plan__gain">
            +{formatInr(summary.gain_if_all_targets)} <span>({summary.planned_return_percent.toFixed(1)}%)</span>
          </dd>
        </div>
        <div>
          <dt>If every stop-loss is hit</dt>
          <dd className="trade-plan__loss">
            −{formatInr(summary.loss_if_all_stops)} <span>({summary.loss_if_all_stops_percent.toFixed(1)}%)</span>
          </dd>
          <p className="trade-plan__fine">Your limit: {summary.max_loss_percent}%</p>
        </div>
        <div>
          <dt>Invested now</dt>
          <dd>{formatInr(summary.invested)}</dd>
          {summary.cash_held_back > 0 && (
            <p className="trade-plan__fine">{formatInr(summary.cash_held_back)} stays in cash</p>
          )}
        </div>
        <div>
          <dt>Review by</dt>
          <dd>{reviewBy}</dd>
          <p className="trade-plan__fine">Exit or re-check anything still open</p>
        </div>
      </dl>

      <p className="trade-plan__note">{summary.note}</p>

      <div className="table-scroll">
        <table className="data-table data-table--compact">
          <thead>
            <tr>
              <th scope="col">Stock</th>
              <th scope="col" className="num" title="Buy at or below this price">
                Entry
              </th>
              <th scope="col" className="num" title="Sell if the price falls to this level">
                Stop-loss
              </th>
              <th scope="col" className="num" title="Sell (or review) when the price reaches this level">
                Target
              </th>
              <th scope="col" className="num" title="Potential gain to the target ÷ potential loss to the stop">
                Reward : risk
              </th>
            </tr>
          </thead>
          <tbody>
            {allocations.map((allocation) => {
              const plan = allocation.trade_plan;
              if (!plan) return null;
              return (
                <tr key={allocation.ticker}>
                  <td>
                    <strong>{holdingLabel(allocation)}</strong>
                    <span className="plan-sub muted">
                      {plan.shares} shares · now {formatInrPrecise(allocation.last_price)}
                    </span>
                  </td>
                  <td className="num">
                    {formatInrPrecise(plan.entry_price)}
                    {plan.action === "wait_for_pullback" ? (
                      <span
                        className="plan-tag"
                        title={`Looks stretched right now: wait for a dip into ${formatInrPrecise(plan.entry_zone_low)}–${formatInrPrecise(plan.entry_zone_high)}`}
                      >
                        wait for a dip
                      </span>
                    ) : (
                      <span className="plan-sub muted">buy now</span>
                    )}
                  </td>
                  <td className="num">
                    {formatInrPrecise(plan.stop_loss)}
                    <span className="plan-sub plan-sub--loss">−{plan.potential_loss_percent.toFixed(1)}%</span>
                  </td>
                  <td className="num">
                    {formatInrPrecise(plan.target_price)}
                    <span className="plan-sub plan-sub--gain">+{plan.potential_gain_percent.toFixed(1)}%</span>
                  </td>
                  <td className="num">{plan.reward_to_risk.toFixed(1)} : 1</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      <p className="field__hint">
        Levels come from rules, not the AI. <strong>Entry</strong> is today's price, or nearby support when the stock
        looks stretched. <strong>Stop-loss</strong> is a few typical daily moves below the entry. <strong>Target</strong>{" "}
        is at least twice the risk, capped near the 52-week high. Place stop-loss orders with your broker; prices can gap
        past them.
      </p>
    </section>
  );
}
