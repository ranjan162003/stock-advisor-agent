import { TRADE_PLAN_HORIZON_MONTHS } from "../../types/recommendation.types";
import { formatInr } from "../../utils/displayFormatters";

interface TradePlanFieldsProps {
  amount: number;
  horizonMonths: number;
  targetReturnText: string;
  maxLossPercent: number;
  onHorizonChange: (months: number) => void;
  onTargetReturnTextChange: (text: string) => void;
  onMaxLossChange: (percent: number) => void;
}

/** Horizon, return goal and loss limit for a one-time stock plan (entry / stop-loss / target per stock). */
export function TradePlanFields({
  amount,
  horizonMonths,
  targetReturnText,
  maxLossPercent,
  onHorizonChange,
  onTargetReturnTextChange,
  onMaxLossChange,
}: TradePlanFieldsProps) {
  const target = Number(targetReturnText);
  const yearlyPace = target > 0 ? (Math.pow(1 + target / 100, 12 / horizonMonths) - 1) * 100 : 0;

  return (
    <div className="trade-plan-fields">
      <p className="field__hint">
        Each stock gets an entry price, a stop-loss and a target. Positions are sized so that even if every stop-loss is
        hit, you lose no more than your limit.
      </p>

      <fieldset className="field">
        <legend className="field__label">How long to hold</legend>
        <div className="chip-list" role="radiogroup" aria-label="Horizon in months">
          {TRADE_PLAN_HORIZON_MONTHS.map((months) => (
            <button
              key={months}
              type="button"
              role="radio"
              aria-checked={horizonMonths === months}
              className={`chip chip--toggle${horizonMonths === months ? " chip--on" : ""}`}
              onClick={() => onHorizonChange(months)}
            >
              {horizonLabel(months)}
            </button>
          ))}
        </div>
      </fieldset>

      <div className="field-row">
        <div className="field field--grow">
          <label className="field__label" htmlFor="target-return">
            Return you're aiming for (%)
          </label>
          <input
            id="target-return"
            className="input"
            type="number"
            inputMode="decimal"
            min={1}
            max={200}
            step="any"
            value={targetReturnText}
            onChange={(event) => onTargetReturnTextChange(event.target.value)}
          />
          {target > 0 && (
            <p className={`field__hint${yearlyPace > 60 ? " field__hint--warning" : ""}`}>
              {amount > 0 && `${formatInr((amount * target) / 100)} over ${horizonLabel(horizonMonths)}`}
              {yearlyPace > 60 && ` — that's a ${Math.round(yearlyPace)}% yearly pace, which few stocks sustain.`}
            </p>
          )}
        </div>

        <div className="field field--grow">
          <label className="field__label" htmlFor="max-loss">
            Most you can afford to lose: <strong>{maxLossPercent}%</strong>
          </label>
          <input
            id="max-loss"
            className="risk-slider"
            type="range"
            min={1}
            max={30}
            step={1}
            value={maxLossPercent}
            onChange={(event) => onMaxLossChange(Number(event.target.value))}
            aria-valuetext={`${maxLossPercent}% of the capital`}
          />
          {amount > 0 && (
            <p className="field__hint">Up to {formatInr((amount * maxLossPercent) / 100)} if every stop-loss is hit.</p>
          )}
        </div>
      </div>
    </div>
  );
}

export function horizonLabel(months: number): string {
  if (months % 12 === 0) return `${months / 12} year${months === 12 ? "" : "s"}`;
  return `${months} month${months === 1 ? "" : "s"}`;
}
