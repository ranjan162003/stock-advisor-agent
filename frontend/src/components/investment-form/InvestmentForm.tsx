import type {
  AssetMix,
  InvestmentMode,
  RecurringFrequency,
  StockUniverseSource,
} from "../../types/recommendation.types";
import { formatInr } from "../../utils/displayFormatters";
import { RISK_LEVEL_LABELS } from "../../utils/investmentLabels";
import { AssetMixToggle } from "./AssetMixToggle";
import { FormStep } from "./FormStep";
import { InvestmentModeToggle } from "./InvestmentModeToggle";
import { RiskLevelSlider } from "./RiskLevelSlider";
import { StockUniversePicker, type WatchlistCounts } from "./StockUniversePicker";
import { TradePlanFields } from "./TradePlanFields";

export interface InvestmentFormValues {
  assetMix: AssetMix;
  investmentMode: InvestmentMode;
  amountText: string;
  recurringFrequency: RecurringFrequency;
  riskLevel: number;
  universeSource: StockUniverseSource;
  indexIds: string[];
  customTickersText: string;
  horizonMonths: number;
  targetReturnText: string;
  maxLossPercent: number;
}

export const INITIAL_INVESTMENT_FORM_VALUES: InvestmentFormValues = {
  assetMix: "stocks",
  investmentMode: "one_time",
  amountText: "50000",
  recurringFrequency: "monthly",
  riskLevel: 3,
  universeSource: "index",
  indexIds: ["NIFTY_100"],
  customTickersText: "",
  horizonMonths: 12,
  targetReturnText: "15",
  maxLossPercent: 10,
};

interface InvestmentFormProps {
  values: InvestmentFormValues;
  watchlistCounts: WatchlistCounts;
  onChange: (values: InvestmentFormValues) => void;
  /** Why the "choose from" list can't be used yet (e.g. watchlist too short), if anything. */
  universeIssue: string | null;
}

/** Steps 1–3 of the Advisor: what to invest in, how much, and how much risk. */
export function InvestmentForm({ values, watchlistCounts, onChange, universeIssue }: InvestmentFormProps) {
  const update = <K extends keyof InvestmentFormValues>(key: K, value: InvestmentFormValues[K]) =>
    onChange({ ...values, [key]: value });

  const amount = Number(values.amountText);
  const isRecurring = values.investmentMode === "recurring";
  const hasTradePlan = values.investmentMode === "one_time" && values.assetMix === "stocks";

  return (
    <>
      <FormStep
        number={1}
        title="What to invest in"
        description="Stocks, mutual funds or a mix — and which list the agent picks from."
        complete={!universeIssue}
        hasIssue={Boolean(universeIssue)}
      >
        <AssetMixToggle
          value={values.assetMix}
          onChange={(assetMix) =>
            onChange({
              ...values,
              assetMix,
              // Custom lists hold stock tickers, so they don't apply to a funds-only request.
              universeSource:
                assetMix === "mutual_funds" && values.universeSource === "custom" ? "index" : values.universeSource,
            })
          }
        />

        <StockUniversePicker
          assetMix={values.assetMix}
          source={values.universeSource}
          indexIds={values.indexIds}
          customTickersText={values.customTickersText}
          watchlistCounts={watchlistCounts}
          onSourceChange={(source) => update("universeSource", source)}
          onIndexIdsChange={(ids) => update("indexIds", ids)}
          onCustomTickersTextChange={(text) => update("customTickersText", text)}
        />
      </FormStep>

      <FormStep
        number={2}
        title={hasTradePlan ? "How much, how long and how much risk to lose" : "How much"}
        description={
          hasTradePlan
            ? "A lump sum with a horizon, a return goal and a loss limit — each stock gets entry, stop-loss and target prices."
            : "A one-time lump sum, or a regular amount you keep adding."
        }
        complete={amount > 0 && (!hasTradePlan || Number(values.targetReturnText) > 0)}
        hasIssue={
          (values.amountText !== "" && !(amount > 0)) ||
          (hasTradePlan && values.targetReturnText !== "" && !(Number(values.targetReturnText) > 0))
        }
      >
        <InvestmentModeToggle value={values.investmentMode} onChange={(mode) => update("investmentMode", mode)} />

        <div className="field-row">
          <div className="field field--grow">
            <label className="field__label" htmlFor="amount">
              {isRecurring
                ? values.assetMix === "stocks"
                  ? "Amount per period (₹)"
                  : "SIP amount per period (₹)"
                : "Lump sum (₹)"}
            </label>
            <input
              id="amount"
              className="input"
              type="number"
              inputMode="numeric"
              min={1}
              step="any"
              value={values.amountText}
              onChange={(event) => update("amountText", event.target.value)}
            />
            {amount > 0 && <p className="field__hint">{formatInr(amount)}</p>}
          </div>

          {isRecurring && (
            <div className="field">
              <label className="field__label" htmlFor="frequency">
                Every
              </label>
              <select
                id="frequency"
                className="input"
                value={values.recurringFrequency}
                onChange={(event) => update("recurringFrequency", event.target.value as RecurringFrequency)}
              >
                <option value="monthly">Month</option>
                <option value="yearly">Year</option>
              </select>
            </div>
          )}
        </div>

        {hasTradePlan && (
          <TradePlanFields
            amount={amount}
            horizonMonths={values.horizonMonths}
            targetReturnText={values.targetReturnText}
            maxLossPercent={values.maxLossPercent}
            onHorizonChange={(months) => update("horizonMonths", months)}
            onTargetReturnTextChange={(text) => update("targetReturnText", text)}
            onMaxLossChange={(percent) => update("maxLossPercent", percent)}
          />
        )}
      </FormStep>

      <FormStep
        number={3}
        title="Your risk"
        description={`${RISK_LEVEL_LABELS[values.riskLevel]} — how big a temporary fall you can sit through.`}
        complete
      >
        <RiskLevelSlider value={values.riskLevel} onChange={(level) => update("riskLevel", level)} />
      </FormStep>
    </>
  );
}
