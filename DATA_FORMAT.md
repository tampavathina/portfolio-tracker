# Data format

`build.py` reads the private export and settings, `journal.yaml` and daily prices, and writes `site/data.json`. The site reads only `data.json`.

## Rules
- Percentages are numbers in percent (`12.5` means 12.5%), rounded to 2 decimals. Dates are `YYYY-MM-DD`.
- `data.json` never holds a share count, cash amount, deposit figure or portfolio value. Per-share market prices are fine.
- **Position:** first buy to zero shares. A later buy starts a new one: `IBIT-1`, `IBIT-2`. A rebuy worth under 1% of the portfolio that closes within 5 days of the last exit is merged into the earlier position.
- **Option contract:** its own position, listed under its underlying stock. An expiry closes it at zero.
- **Currency:** convert every row to CAD at that day's USD/CAD close.
- **Position return:** (sale proceeds + dividends - withholding tax + current value - cost) / cost.
- **Portfolio headline return:** profit / starting deposit. **Chart:** time-weighted daily, cash included.
- **Deposits:** only those named in the private settings. Subscription deposits and their fees are excluded from deposits, cash and returns.
- **Benchmark:** ZSP total return. For a position, over the same dates.
- **Hidden tickers** (`hidden_tickers` in the journal): counted in portfolio totals, not listed anywhere else.
- CDRs (NVDA, LLY) use the CDR's own price, not the US stock's.
- No price history for a ticker: `price_source` is `"trades"` and the chart uses the trade prices only.

## `site/data.json`
```
{
  "as_of": date,
  "portfolio": {
    "return_pct", "benchmark_return_pct",
    "series": [{"date", "portfolio_pct", "benchmark_pct"}],
    "cash_weight_pct", "commentary": text|null, "missing_rationale_count", "hidden_trade_count"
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
                "portfolio_weight_pct", "decision_id": id|null}],
    "evaluation": {"result", "decision", "exit_condition_triggered", "text"}|null
  }],
  "theses": {ticker: [{"date", "text", "catalysts": text|null, "exit_conditions": [text], "entry_conditions": [text]}]},
  "decisions": [{"id", "date", "tickers": [], "type": "buy"|"sell"|"mixed", "reason", "recorded": "at_the_time"|"looking_back", "recorded_on"}]
}
```

## `journal.yaml`
- `theses.<ticker>[]`: `date`, `text`, `catalysts`, `exit_conditions`, `entry_conditions` (optional), `needs_review`. Anything with `needs_review: true` must not be published. The build leaves it out and lists it in the console.
- `decisions[]`: `id`, `date`, `trades`, `reason`, `recorded`, `recorded_on`. One decision can cover many trades.
- **Trade key:** `"<date> <BUY|SELL> <ticker>"`, matching every fill of that ticker on that side that day. Options use the position id in place of the ticker. A key that matches nothing, or a trade claimed by two decisions, stops the build.
- `evaluations.<position id>`: `result` and `decision` are each `good`, `mixed` or `bad`, plus `exit_condition_triggered` and `text`.
- `commentary`: the portfolio as a whole.
- `hidden_tickers`, `show_options`.
