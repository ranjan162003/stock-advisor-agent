import { useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";

import { stockUniverseApi, type StockIndexInfo } from "../../api/stockUniverseApi";
import type { AssetMix, StockUniverseSource } from "../../types/recommendation.types";

export interface WatchlistCounts {
  stocks: number;
  funds: number;
}

interface StockUniversePickerProps {
  assetMix: AssetMix;
  source: StockUniverseSource;
  indexIds: string[];
  customTickersText: string;
  watchlistCounts: WatchlistCounts;
  onSourceChange: (source: StockUniverseSource) => void;
  onIndexIdsChange: (indexIds: string[]) => void;
  onCustomTickersTextChange: (text: string) => void;
}

// Above this many stocks, the backend screens on prices first (see stock_prescreen_limit).
const PRESCREEN_ABOVE = 60;

/** Which candidates the agent may pick from: NSE indices, the watchlist, or custom stock tickers. */
export function StockUniversePicker({
  assetMix,
  source,
  indexIds,
  customTickersText,
  watchlistCounts,
  onSourceChange,
  onIndexIdsChange,
  onCustomTickersTextChange,
}: StockUniversePickerProps) {
  const includesStocks = assetMix !== "mutual_funds";
  const includesFunds = assetMix !== "stocks";

  const builtInLabel = [includesStocks && "NSE indices", includesFunds && "18 popular funds"]
    .filter(Boolean)
    .join(" + ");
  const watchlistCount = [includesStocks && `${watchlistCounts.stocks} stocks`, includesFunds && `${watchlistCounts.funds} funds`]
    .filter(Boolean)
    .join(", ");
  const watchlistTooSmall =
    (assetMix === "stocks" && watchlistCounts.stocks < 2) ||
    (assetMix === "mutual_funds" && watchlistCounts.funds < 2) ||
    (assetMix === "mixed" && (watchlistCounts.stocks < 1 || watchlistCounts.funds < 1));

  const options: { value: StockUniverseSource; label: string; extra?: string; disabled?: boolean }[] = [
    { value: "index", label: builtInLabel },
    { value: "watchlist", label: "My watchlist", extra: `(${watchlistCount})` },
    { value: "custom", label: "Custom stock list", disabled: !includesStocks },
  ];

  return (
    <fieldset className="field">
      <legend className="field__label">What the agent can choose from</legend>
      <div className="radio-row">
        {options.map((option) => (
          <label
            key={option.value}
            className={`radio-row__option${option.disabled ? " radio-row__option--disabled" : ""}`}
            title={option.disabled ? "Custom lists are for stock tickers" : undefined}
          >
            <input
              type="radio"
              name="universe-source"
              value={option.value}
              checked={source === option.value}
              disabled={option.disabled}
              onChange={() => onSourceChange(option.value)}
            />
            {option.label}
            {option.extra && <span className="muted"> {option.extra}</span>}
          </label>
        ))}
      </div>

      {(source === "index" || source === "default") && includesStocks && (
        <IndexPicker selected={source === "index" ? indexIds : ["NIFTY_100"]} onChange={onIndexIdsChange} />
      )}

      {source === "watchlist" && watchlistTooSmall && (
        <p className="field__hint field__hint--warning">
          Add {assetMix === "mixed" ? "at least 1 stock and 1 fund" : assetMix === "mutual_funds" ? "at least 2 funds" : "at least 2 stocks"} on
          the <Link to="/watchlist">Watchlist</Link> page first.
        </p>
      )}

      {source === "custom" && includesStocks && (
        <>
          <textarea
            className="input input--textarea"
            rows={2}
            placeholder="e.g. INFY, TCS, HDFCBANK, ITC, SUNPHARMA"
            value={customTickersText}
            onChange={(event) => onCustomTickersTextChange(event.target.value)}
            aria-label="Custom tickers, comma separated"
          />
          <p className="field__hint">
            Comma-separated. Plain symbols default to NSE (<code>.NS</code>); add <code>.BO</code> for BSE.
            {includesFunds && " Funds come from the built-in list."}
          </p>
        </>
      )}
    </fieldset>
  );
}

/** Toggle chips for NSE indices, with how many unique stocks the selection adds up to. */
function IndexPicker({ selected, onChange }: { selected: string[]; onChange: (indexIds: string[]) => void }) {
  const [indices, setIndices] = useState<StockIndexInfo[] | null>(null);
  const [uniqueCount, setUniqueCount] = useState<number | null>(null);
  const membersById = useRef(new Map<string, string[]>());

  useEffect(() => {
    stockUniverseApi.listIndices().then(setIndices).catch(() => setIndices([]));
  }, []);

  // Indices overlap (NIFTY 50 sits inside NIFTY 100), so count the distinct stocks.
  const selectedKey = selected.join(",");
  useEffect(() => {
    let cancelled = false;
    const ids = selectedKey ? selectedKey.split(",") : [];
    Promise.all(
      ids.map(async (id) => {
        const cached = membersById.current.get(id);
        if (cached) return cached;
        const tickers = (await stockUniverseApi.getIndexConstituents(id)).map((s) => s.ticker);
        membersById.current.set(id, tickers);
        return tickers;
      }),
    )
      .then((lists) => {
        if (!cancelled) setUniqueCount(new Set(lists.flat()).size);
      })
      .catch(() => {
        if (!cancelled) setUniqueCount(null);
      });
    return () => {
      cancelled = true;
    };
  }, [selectedKey]);

  if (indices === null) return <p className="field__hint">Loading NSE indices…</p>;
  if (indices.length === 0) return <p className="field__hint field__hint--warning">Couldn't load the index list.</p>;

  const toggle = (id: string) =>
    onChange(selected.includes(id) ? selected.filter((s) => s !== id) : [...selected, id]);

  return (
    <div className="index-picker">
      {(["broad", "sector"] as const).map((category) => (
        <div key={category} className="index-picker__group">
          <span className="index-picker__heading">{category === "broad" ? "Market-cap indices" : "Sector indices"}</span>
          <div className="chip-list" role="group" aria-label={category === "broad" ? "Market-cap indices" : "Sector indices"}>
            {indices
              .filter((index) => index.category === category)
              .map((index) => {
                const isOn = selected.includes(index.id);
                return (
                  <button
                    key={index.id}
                    type="button"
                    className={`chip chip--toggle${isOn ? " chip--on" : ""}`}
                    aria-pressed={isOn}
                    aria-label={`${index.name}, ${index.size} stocks`}
                    title={`${index.name} · ${index.size} stocks`}
                    onClick={() => toggle(index.id)}
                  >
                    {chipLabel(index.name)}
                    <span className="chip__count" aria-hidden="true">
                      {index.size}
                    </span>
                  </button>
                );
              })}
          </div>
        </div>
      ))}
      <p className="field__hint">
        {selected.length === 0
          ? "Pick at least one index."
          : uniqueCount === null
            ? `${selected.length} ${selected.length === 1 ? "index" : "indices"} selected.`
            : `${uniqueCount} unique stocks.`}
        {uniqueCount !== null && uniqueCount > PRESCREEN_ABOVE &&
          ` All are screened on prices; the best ${PRESCREEN_ABOVE} get a full check and the top 15 go to the AI. A first run on a big list can take ~30–60 s.`}
      </p>
    </div>
  );
}

/** "NIFTY Bank" -> "Bank", but "NIFTY 50" stays as is (a bare "50" reads like a count). */
function chipLabel(name: string): string {
  const short = name.replace(/^NIFTY /, "");
  return /^\d/.test(short) ? name : short;
}
