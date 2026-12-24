# Data format

`build.py` reads the private export, settings and `journal.yaml` (all in `../portfolio-tracker-private`) and daily prices, and writes `site/data.json`. The site reads only `data.json`.

## Rules
- Percentages are numbers in percent (`12.5` means 12.5%), rounded to 2 decimals. The daily series is in whole percents. Dates are `YYYY-MM-DD`.
- `data.json` never holds a share count, cash amount, deposit figure or portfolio value. Per-share market prices are fine.
- **Weights** are shown for every holding and every trade, because sizing is part of the reasoning. The site shows uninvested money as 100 minus the open weights.
- **Position:** first buy to zero shares. A later buy starts a new one: `IBIT-1`, `IBIT-2`. A rebuy worth under 1% of the portfolio that closes within 10 days of the last exit is merged into the earlier position.
- **Option contract:** its own position, listed under its underlying stock. An expiry closes it at zero.
- **Option id:** `<ticker>-<expiry>-<C|P>-<strike>`, e.g. `ABC-2026-01-16-C-15.5`. Trailing zeros are dropped from the strike (`C-16`). Buying the same contract again after closing it adds `-2`.
- **Option price:** the premium per share as quoted (the export's unit price / 100). An open contract is valued at its last trade price.
- **Currency:** convert every row to CAD at that day's USD/CAD close.
- **Position currency:** the currency of the listing whose prices are charted. A trade settled in the other currency has its `price` converted at that day's close, so markers sit on the chart.
- **Dividends** count on the payment date and belong to the latest position in that ticker. Withholding tax rows name no ticker: they belong to the dividend with the same date and currency.
- **Position return:** (sale proceeds + dividends - withholding tax + current value - cost) / cost.
- **Portfolio headline return:** profit / starting deposit. **Chart:** time-weighted daily, cash included. A deposit or withdrawal counts at the start of its day. The two can differ slightly, so the site labels each.
- **Dates:** a row dated on a day with no market close (weekend, holiday) is valued at the last close before it. `as_of` is the latest day, no later than the export date, on which every open holding and the benchmark have a close.
- **Deposits:** only those named in the private settings. Subscription deposits and their fees are excluded from deposits, cash and returns.
- **Benchmark:** ZSP total return (dividends reinvested), from the close on the first day to the close on the last. For a position, over the same dates.
- **Hidden tickers** (`hidden_tickers` in the journal): counted in portfolio totals, not listed anywhere else. `hidden_trade_count` is the number of hidden positions.
- **Missing rationale:** counted per trade key, not per fill. An expiry is not a decision and never counts.
- CDRs (NVDA, LLY) use the CDR's own price, not the US stock's.
- No price history for a ticker: `price_source` is `"trades"` and the chart uses the trade prices only. If prices exist but don't match the trades (a stock split, for example), the build stops, unless the ticker is listed under `use_trade_prices` in the private settings.

## `site/data.json`
```
{
  "as_of": date,
  "portfolio": {
    "return_pct", "benchmark_return_pct",
    "series": [{"date", "portfolio_pct", "benchmark_pct"}],
    "commentary": text|null, "missing_rationale_count", "hidden_trade_count"
  },
  "positions": [{
    "id", "ticker", "name", "kind": "stock"|"etf"|"option",
    "underlying": ticker|null, "option": {"type": "call"|"put", "strike", "expiry"}|null,
    "status": "open"|"closed", "opened", "closed": date|null, "days_held",
    "weight_pct": number|null, "return_pct", "benchmark_return_pct",
    "price_source": "market"|"trades"|"last_trade",
    "currency": "CAD"|"USD",
    "prices": [{"date", "close"}],
    "trades": [{"key", "date", "side": "BUY"|"SELL"|"EXPIRED", "price",
                "portfolio_weight_pct": number|null, "decision_id": id|null}],
    "evaluation": {"result", "decision", "exit_condition_triggered", "text"}|null,
    "thesis_checks": [{"date", "status": "intact"|"weakened"|"broken", "text"}]
  }],
  "theses": {ticker: [{"date", "text", "catalysts": text|null, "exit_conditions": [text], "entry_conditions": [text]}]},
  "decisions": [{"id", "date", "tickers": [], "type": "buy"|"sell"|"mixed", "reason", "recorded": "at_the_time"|"looking_back", "recorded_on"}]
}
```

`portfolio_weight_pct` is the trade's value as a share of the whole portfolio at that day's close (null for an expiry). `positions` is sorted by `opened`, `trades` and `decisions` by date. `decisions[].tickers` holds stock tickers (an option gives its underlying). A decision's trades are the ones carrying its `decision_id`.

## `journal.yaml`
Lives in the private folder, never in this repo.

- `theses.<ticker>[]`: `date`, `text`, `catalysts`, `exit_conditions`, `entry_conditions` (optional), `needs_review`. Anything with `needs_review: true` must not be published. The build leaves it out and lists it in the console. The same flag works on decisions and evaluations.
- `decisions[]`: `id`, `date`, `trades`, `reason`, `recorded`, `recorded_on`. One decision can cover many trades.
- **Trade key:** `"<date> <BUY|SELL> <ticker>"`, matching every fill of that ticker on that side that day. Options use the position id in place of the ticker, e.g. `"2026-01-05 BUY ABC-2026-01-16-C-15.5"`. A key that matches nothing, or a trade claimed by two decisions, stops the build.
- `evaluations.<position id>`: `result` and `decision` are each `good`, `mixed` or `bad`, plus `exit_condition_triggered` and `text`.
- `thesis_checks.<position id>[]`: `date`, `status` (`intact`, `weakened` or `broken`), `text`, `needs_review`. Is the reason for owning it still true? Every check is kept, newest first in `data.json`. An open position shows its checks where a closed one shows its evaluation.
- `commentary`: the portfolio as a whole.
- `hidden_tickers`, `show_options`.
