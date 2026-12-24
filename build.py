"""Build site/data.json from the private export, the private journal and daily prices.

  python build.py                  write site/data.json and print a short summary
  python build.py --check-private  print private share counts and deposit steps, write nothing

DATA_FORMAT.md is the contract for the output. Everything written is a percentage or a
per-share market price. Error messages never contain an amount from the export.
"""
import csv
import json
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from zoneinfo import ZoneInfo

import yaml

REPO = Path(__file__).resolve().parent
PRIVATE = REPO.parent / "portfolio-tracker-private"

BENCHMARK = "ZSP"
FX_SYMBOL = "CAD=X"  # Canadian dollars per US dollar
# Yahoo symbols for tickers that trade in Canada. Any other ticker is tried as a plain US symbol,
# then on the two Canadian exchanges, until one matches the trade prices.
YAHOO_SYMBOLS = {"ZCN": "ZCN.TO", "ZSP": "ZSP.TO", "QQC": "QQC.TO",
                 "NVDA": "NVDA.TO", "LLY": "LLY.TO", "IBIT": "IBIT.NE"}
DISPLAY_NAMES = {
    "BMO SP TSX CAPPED COMP IDX ETF": "BMO S&P/TSX Capped Composite Index ETF",
    "iShares Bitcoin ETF - CAD": "iShares Bitcoin ETF (CAD)",
    "GraniteShares ETF Trust - 2X Long Nbis Daily ETF": "GraniteShares 2x Long NBIS Daily ETF",
    "Nvidia CDR (CAD Hedged)": "NVIDIA CDR (CAD Hedged)",
    "Applovin Corp (Class A)": "AppLovin Corp (Class A)",
}

NEAR_ZERO = 1e-6          # adding fractional shares as floats leaves tiny residue
CASH_TOLERANCE = 0.05     # cents lost to rounding in the export
PRICE_TOLERANCE = 0.04    # the broker's CAD price for a US stock includes about 1.5% in FX fees
MERGE_MAX_WEIGHT = 0.01   # a rebuy is merged if it is under 1% of the portfolio...
MERGE_MAX_DAYS = 10       # ...and closes within this many days of the last exit
CHART_MARGIN_DAYS = 10    # price context shown before and after a position


class BuildError(Exception):
    """Something is wrong or unclear, so the build stops instead of guessing."""


# ---------- small helpers ----------

def pct(fraction):
    return round(fraction * 100, 2) + 0.0  # + 0.0 turns -0.0 into 0.0


def whole_pct(fraction):
    """For the daily chart, which is drawn in whole percents."""
    return round(fraction * 100)


def shift(day, days):
    return str(date.fromisoformat(day) + timedelta(days=days))


def days_between(first, last):
    return (date.fromisoformat(last) - date.fromisoformat(first)).days


def last_day_with_close(closes, day):
    """The day itself, or the latest earlier day that has a close."""
    earlier = [d for d in closes if d <= day]
    if not earlier:
        raise BuildError(f"No closing price on or before {day}.")
    return max(earlier)


def close_on(closes, day):
    return closes[last_day_with_close(closes, day)]


def to_cad(amount, currency, day, fx):
    return amount * close_on(fx, day) if currency == "USD" else amount


# ---------- reading the export ----------

def parse_symbol(symbol):
    """'ABC  260116C00015500' -> ('ABC', option details). A plain ticker has no option details."""
    match = re.fullmatch(r"(\S+)\s+(\d\d)(\d\d)(\d\d)([CP])(\d{8})", symbol)
    if not match:
        return symbol, None
    ticker, yy, mm, dd, letter, strike = match.groups()
    strike = Decimal(strike) / 1000
    strike = int(strike) if strike == int(strike) else float(strike)
    return ticker, {"type": "call" if letter == "C" else "put", "strike": strike, "expiry": f"20{yy}-{mm}-{dd}"}


def option_id(ticker, option):
    return f"{ticker}-{option['expiry']}-{option['type'][0].upper()}-{option['strike']}"


def parse_number(text, day):
    try:
        return float(text or 0)
    except ValueError:
        raise BuildError(f"A row dated {day} has an unreadable number.") from None


def parse_row(raw):
    day, clock = raw["effective_date"], raw["effective_time"]
    ticker, option = parse_symbol(raw["symbol"])
    row = {
        "date": day,
        # Times look like 9:30:01, so "10:00:00" would sort before "9:30:01" as text.
        "time": tuple(int(part) for part in clock.split(":")),
        "type": raw["activity_type"], "sub_type": raw["activity_sub_type"],
        "symbol": raw["symbol"], "ticker": ticker, "option": option, "name": raw["name"],
        "currency": raw["currency"], "quantity": parse_number(raw["quantity"], day),
        "unit_price": parse_number(raw["unit_price"], day), "cash": parse_number(raw["net_cash_amount"], day),
    }
    check_row(row)
    return row


def check_row(row):
    known = {"Trade", "FxExchange", "MoneyMovement", "Dividend", "Interest", "Tax", "Fee", "OptionExpiry"}
    where = f"the export row dated {row['date']}"
    if row["type"] not in known:
        raise BuildError(f"Unknown activity type '{row['type']}' in {where}.")
    if row["type"] == "MoneyMovement" and row["sub_type"] != "EFT":
        raise BuildError(f"Unknown money movement '{row['sub_type']}' in {where}.")
    if row["type"] == "Tax" and row["sub_type"] != "NRT":
        raise BuildError(f"Unknown tax type '{row['sub_type']}' in {where}.")
    if row["type"] != "OptionExpiry" and row["currency"] not in ("CAD", "USD"):
        raise BuildError(f"Unknown currency '{row['currency']}' in {where}.")
    if row["type"] == "Trade":
        buy_ok = row["sub_type"] == "BUY" and row["quantity"] > 0 and row["cash"] <= 0
        sell_ok = row["sub_type"] == "SELL" and row["quantity"] < 0 and row["cash"] >= 0
        if not (buy_ok or sell_ok):
            raise BuildError(f"The {row['ticker']} trade in {where} is not a normal buy or sell.")
    if row["type"] == "OptionExpiry" and (row["option"] is None or row["quantity"] >= 0):
        raise BuildError(f"The option expiry in {where} does not look like an expiry.")


def sort_rows(rows):
    return sorted(rows, key=lambda row: (row["date"], row["time"]))


def read_export(path):
    with open(path, encoding="utf-8-sig", newline="") as file:
        return sort_rows(parse_row(raw) for raw in csv.DictReader(file))


def latest_export():
    """The newest export and the date in its file name."""
    found = []
    for path in PRIVATE.glob("activities-export-*.csv"):
        match = re.search(r"(\d{4}-\d\d-\d\d)\.csv$", path.name)
        if match:
            found.append((match.group(1), path))
    if not found:
        raise BuildError("No activities-export-<date>.csv in the private folder.")
    export_date, path = max(found)
    return path, export_date


# ---------- deposits, fees and withholding tax ----------

def classify_deposits(rows, settings):
    """Mark investment deposits as 'Flow', and the subscription's deposits and fees as 'Subscription'."""
    expected = [(str(eft["date"]), float(eft["amount"])) for eft in settings["investment_eft"]]
    kept = []
    for row in rows:
        if row["type"] == "Fee":
            if row["currency"] != "CAD" or row["cash"] != -float(settings["subscription_eft_amount"]):
                raise BuildError(f"The fee dated {row['date']} is not the subscription fee. Should it count as a cost?")
            row = {**row, "type": "Subscription"}
        if row["type"] == "MoneyMovement":
            key = (row["date"], row["cash"])
            if key in expected:
                expected.remove(key)
                row = {**row, "type": "Flow"}
            elif row["cash"] == float(settings["subscription_eft_amount"]):
                row = {**row, "type": "Subscription"}
            else:
                raise BuildError(f"The EFT dated {row['date']} is not in the private settings. "
                                 "Is it an investment deposit or a subscription deposit?")
        kept.append(row)
    if expected:
        raise BuildError(f"The settings list an EFT dated {expected[0][0]} that has no matching export row.")
    return kept


def assign_tax_tickers(rows):
    """Withholding tax rows name no ticker, so take it from the dividend paid that day in that currency."""
    payers = defaultdict(set)
    for row in rows:
        if row["type"] == "Dividend":
            payers[row["date"], row["currency"]].add(row["ticker"])
    result = []
    for row in rows:
        if row["type"] == "Tax":
            tickers = payers[row["date"], row["currency"]]
            if len(tickers) != 1:
                raise BuildError(f"The withholding tax dated {row['date']} matches {len(tickers)} tickers' "
                                 "dividends. It must match exactly one.")
            row = {**row, "ticker": next(iter(tickers))}
        result.append(row)
    return result


# ---------- prices ----------

def download(symbol, first_day):
    """Yahoo's daily chart for one symbol, or the last saved copy if the download fails."""
    cache = PRIVATE / "price-cache" / (symbol.replace("=", "_") + ".json")
    start = int(datetime.fromisoformat(first_day).replace(tzinfo=timezone.utc).timestamp())
    url = (f"https://query1.finance.yahoo.com/v8/finance/chart/{urllib.parse.quote(symbol)}"
           f"?period1={start}&period2={int(time.time()) + 86400}&interval=1d&events=div%2Csplits")
    not_found = False
    for attempt in range(3):
        try:
            request = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(request, timeout=20) as response:
                result = json.load(response)["chart"]["result"][0]
            if not result.get("timestamp"):
                not_found = True
                break
            result["downloaded_at"] = time.time()
            cache.parent.mkdir(exist_ok=True)
            cache.write_text(json.dumps(result), encoding="utf-8")
            return result
        except (OSError, ValueError, KeyError, TypeError, IndexError) as error:
            if isinstance(error, urllib.error.HTTPError) and error.code == 404:
                not_found = True
                break
            time.sleep(1 + attempt)
    if cache.exists():
        print(f"WARNING: could not download {symbol}, using the saved copy.")
        return json.loads(cache.read_text(encoding="utf-8"))
    if not_found:
        return None
    # An outage must not quietly switch a stock to its trade prices, so stop instead.
    raise BuildError(f"Could not download {symbol} and there is no saved copy.")


def parse_chart(result):
    """Turn Yahoo's answer into {day: price} tables."""
    meta, quote = result["meta"], result["indicators"]["quote"][0]
    adjusted = result["indicators"].get("adjclose", [{}])[0].get("adjclose") or quote["close"]
    zone = ZoneInfo(meta["exchangeTimezoneName"])
    session_end = meta["currentTradingPeriod"]["regular"]["end"]
    today = str(datetime.fromtimestamp(session_end, zone).date())
    still_open = result["downloaded_at"] < session_end
    history = {"currency": meta["currency"], "closes": {}, "adjusted": {}, "lows": {}, "highs": {}}
    for i, stamp in enumerate(result["timestamp"]):
        # The exchange's own time zone: midnight in London is still the previous day in UTC in summer.
        day = str(datetime.fromtimestamp(stamp, zone).date())
        if None in (quote["close"][i], quote["low"][i], quote["high"][i], adjusted[i]):
            continue
        if meta["symbol"] != FX_SYMBOL and day == today and still_open:
            continue  # the market is still open, so this is not a closing price
        history["closes"][day] = quote["close"][i]
        history["adjusted"][day] = adjusted[i]
        history["lows"][day] = quote["low"][i]
        history["highs"][day] = quote["high"][i]
    return history


def prices_match_trades(history, trades, fx):
    """True if every trade price sits inside the day's low-high range, give or take the tolerance."""
    for trade in trades:
        price = convert_price(trade["unit_price"], trade["currency"], history["currency"], trade["date"], fx)
        days = [trade["date"]]
        if trade["date"] not in history["closes"]:  # weekend or holiday: try the sessions on each side
            before = [d for d in history["closes"] if d < trade["date"]]
            after = [d for d in history["closes"] if d > trade["date"]]
            days = [d for d in before[-1:] + after[:1] if abs(days_between(trade["date"], d)) <= 5]
        if not any(history["lows"][d] * (1 - PRICE_TOLERANCE) <= price <= history["highs"][d] * (1 + PRICE_TOLERANCE)
                   for d in days):
            return False
    return True


def choose_history(ticker, histories, trades, fx):
    """The listing whose prices match the trades, or None if there are no prices at all."""
    matching = [history for history in histories if prices_match_trades(history, trades, fx)]
    if len(matching) > 1:
        raise BuildError(f"{ticker}: more than one listing matches the trade prices. Add the right one to YAHOO_SYMBOLS.")
    if matching:
        return matching[0]
    if histories:
        # Quietly switching to trade prices would change the portfolio's return, so ask instead.
        raise BuildError(f"{ticker}: market prices exist but don't match the trade prices. A stock split since "
                         "the trades is the likeliest cause, because Yahoo rescales its older prices. To value it at "
                         "its trade prices instead, list it under use_trade_prices in the private settings.")
    return None


def convert_price(price, from_currency, to_currency, day, fx):
    if from_currency == to_currency:
        return price
    return price * close_on(fx, day) if to_currency == "CAD" else price / close_on(fx, day)


def load_prices(rows, first_day, use_trade_prices=()):
    """Download everything. Returns market histories, USD/CAD closes, benchmark history, fallback tickers."""
    from_day = shift(first_day, -2 * CHART_MARGIN_DAYS)
    fx_chart = download(FX_SYMBOL, from_day)
    benchmark_chart = download(YAHOO_SYMBOLS[BENCHMARK], from_day)
    if fx_chart is None or benchmark_chart is None:
        raise BuildError("No prices for USD/CAD or the benchmark.")
    fx, benchmark = parse_chart(fx_chart)["closes"], parse_chart(benchmark_chart)
    market, fallbacks = {}, []
    stock_trades = [row for row in rows if row["type"] == "Trade" and not row["option"]]
    for ticker in sorted({row["ticker"] for row in stock_trades}):
        if ticker in use_trade_prices:
            fallbacks.append(ticker)
            continue
        trades = [row for row in stock_trades if row["ticker"] == ticker]
        symbols = [YAHOO_SYMBOLS[ticker]] if ticker in YAHOO_SYMBOLS else [ticker, ticker + ".TO", ticker + ".NE"]
        charts = (download(symbol, from_day) for symbol in symbols)
        histories = [parse_chart(chart) for chart in charts if chart]
        history = choose_history(ticker, histories, trades, fx)
        if history:
            market[ticker] = history
        else:
            fallbacks.append(ticker)
    return market, fx, benchmark, fallbacks


# ---------- daily portfolio value ----------

def holdings_on(rows, day):
    """Shares or contracts held per symbol at the end of a day."""
    held = defaultdict(float)
    for row in rows:
        if row["type"] in ("Trade", "OptionExpiry") and row["date"] <= day:
            held[row["symbol"]] += row["quantity"]
    return {symbol: quantity for symbol, quantity in held.items() if abs(quantity) > NEAR_ZERO}


def find_as_of(rows, market, benchmark, export_date):
    """The latest day on which the benchmark and every open holding have a close."""
    for day in sorted(benchmark["closes"], reverse=True):
        held = [symbol for symbol in holdings_on(rows, day) if symbol in market]
        if day <= export_date and all(day in market[symbol]["closes"] for symbol in held):
            return day
    raise BuildError("No day has a close for the benchmark and every open holding.")


def trading_calendar(market, benchmark, first_day, as_of):
    """Every day on which at least one of the markets we use was open."""
    days = set(benchmark["closes"]).union(*(history["closes"] for history in market.values()))
    calendar = sorted(day for day in days if first_day <= day <= as_of)
    if not calendar or calendar[0] != first_day:
        raise BuildError("The starting deposit must be dated on a trading day.")
    return calendar


def holding_value(symbol, quantity, day, market, last_trades, fx):
    """Value in CAD, from the market close or, with no price history, the latest trade price."""
    if symbol in market:
        price, currency = close_on(market[symbol]["closes"], day), market[symbol]["currency"]
    else:
        price, currency = last_trades[symbol]
    return to_cad(quantity * price, currency, day, fx)


def daily_values(rows, calendar, starting_deposit, market, fx):
    """Portfolio value in CAD at each day's close: holdings plus CAD and USD cash.

    Subscription money is left out of the value, as DATA_FORMAT.md asks. It does sit in the same
    account though, so the "cash can't go negative" check has to include it.
    """
    cash = {"CAD": starting_deposit, "USD": 0.0}
    subscription = {"CAD": 0.0, "USD": 0.0}
    shares, last_trades, values = defaultdict(float), {}, {}
    waiting = list(rows)
    for day in calendar:
        # A weekend row is dated before the next trading day, so it is picked up there.
        while waiting and waiting[0]["date"] <= day:
            row = waiting.pop(0)
            currency = row["currency"]
            if currency:  # an expiry moves no cash and has no currency
                purse = subscription if row["type"] == "Subscription" else cash
                purse[currency] += row["cash"]
                if cash[currency] + subscription[currency] < -CASH_TOLERANCE:
                    raise BuildError(f"{currency} cash goes negative on {row['date']}.")
            if row["type"] in ("Trade", "OptionExpiry"):
                shares[row["symbol"]] += row["quantity"]
                if shares[row["symbol"]] < -NEAR_ZERO:
                    raise BuildError(f"More {row['symbol']} sold than held on {row['date']}.")
            if row["type"] == "Trade":
                last_trades[row["symbol"]] = (row["unit_price"], row["currency"])
        held = sum(holding_value(symbol, quantity, day, market, last_trades, fx)
                   for symbol, quantity in shares.items() if abs(quantity) > NEAR_ZERO)
        values[day] = held + cash["CAD"] + to_cad(cash["USD"], "USD", day, fx)
    return values


def flows_by_day(rows, calendar):
    """Deposits and withdrawals, moved to the next trading day if needed."""
    flows = defaultdict(float)
    for row in rows:
        if row["type"] == "Flow":
            flows[next(day for day in calendar if day >= row["date"])] += row["cash"]
    return flows


def time_weighted(values, flows, starting_deposit):
    """Cumulative return per day. A deposit joins the starting value of its day, so it is not a gain."""
    growth, previous, result = 1.0, starting_deposit, {}
    for day, value in values.items():
        growth *= value / (previous + flows.get(day, 0))
        result[day] = growth - 1
        previous = value
    return result


def headline_return(final_value, flows, starting_deposit):
    return (final_value - starting_deposit - sum(flows.values())) / starting_deposit


# ---------- positions ----------

def split_positions(rows):
    """Group trades into positions. A buy after reaching zero shares starts a new one."""
    positions = []
    latest = {}  # symbol -> its most recent position
    for row in rows:
        if row["type"] in ("Trade", "OptionExpiry"):
            position = latest.get(row["symbol"])
            if position is None or position["closed"]:
                if row["sub_type"] != "BUY":
                    raise BuildError(f"{row['symbol']} is sold or expires on {row['date']} without being held.")
                position = {"symbol": row["symbol"], "ticker": row["ticker"], "option": row["option"],
                            "name": row["name"], "opened": row["date"], "closed": None,
                            "quantity": 0.0, "fills": [], "income": []}
                latest[row["symbol"]] = position
                positions.append(position)
            position["fills"].append(row)
            position["quantity"] += row["quantity"]
            if abs(position["quantity"]) <= NEAR_ZERO:
                position["quantity"], position["closed"] = 0.0, row["date"]
        elif row["type"] in ("Dividend", "Tax"):
            if row["ticker"] not in latest:
                raise BuildError(f"The {row['ticker']} dividend on {row['date']} has no position to belong to.")
            latest[row["ticker"]]["income"].append(row)
    return positions


def merge_dust(positions, values, fx):
    """Fold a tiny, short rebuy into the stock position before it."""
    merged, latest = [], {}
    for position in positions:
        earlier = latest.get(position["symbol"])
        if earlier and not position["option"] and is_dust(position, earlier, values, fx):
            earlier["fills"] += position["fills"]
            earlier["income"] += position["income"]
            earlier["closed"] = position["closed"]
        else:
            merged.append(position)
            latest[position["symbol"]] = position
    return merged


def is_dust(position, earlier, values, fx):
    if not position["closed"] or days_between(earlier["closed"], position["closed"]) > MERGE_MAX_DAYS:
        return False
    worth = sum(cash_in_cad(fill, fx) for fill in position["fills"] if fill["sub_type"] == "BUY")
    return worth / close_on(values, position["opened"]) < MERGE_MAX_WEIGHT


def number_positions(positions):
    """IBIT-1, IBIT-2 for stocks. An option uses its contract id, with -2 if it is bought again."""
    counts = defaultdict(int)
    for position in positions:
        counts[position["symbol"]] += 1
        count = counts[position["symbol"]]
        if position["option"]:
            position["id"] = option_id(position["ticker"], position["option"]) + (f"-{count}" if count > 1 else "")
        else:
            position["id"] = f"{position['ticker']}-{count}"


def check_every_trade_used_once(rows, positions):
    trades = [id(row) for row in rows if row["type"] in ("Trade", "OptionExpiry")]
    used = [id(fill) for position in positions for fill in position["fills"]]
    if sorted(trades) != sorted(used):
        raise BuildError("Some trade is not in exactly one position.")


def cash_in_cad(row, fx):
    """Size of a row's cash movement in CAD, always positive."""
    return abs(to_cad(row["cash"], row["currency"], row["date"], fx))


def position_return(position, current_value, fx):
    """(sales + dividends - withholding tax + current value - cost) / cost, all in CAD."""
    cost = sum(cash_in_cad(fill, fx) for fill in position["fills"] if fill["sub_type"] == "BUY")
    sales = sum(cash_in_cad(fill, fx) for fill in position["fills"] if fill["sub_type"] == "SELL")
    income = sum(to_cad(row["cash"], row["currency"], row["date"], fx) for row in position["income"])  # tax is negative
    return (sales + income + current_value - cost) / cost


def trade_key(position, fill):
    name = position["id"] if position["option"] else position["ticker"]
    side = "EXPIRED" if fill["type"] == "OptionExpiry" else fill["sub_type"]
    return f"{fill['date']} {side} {name}"


def describe_trade(position, fill, currency, values, claimed, fx):
    """One entry of a position's `trades` list."""
    key = trade_key(position, fill)
    if fill["type"] == "OptionExpiry":
        return {"key": key, "date": fill["date"], "side": "EXPIRED", "price": 0,
                "portfolio_weight_pct": None, "decision_id": None}
    price = convert_price(fill["unit_price"], fill["currency"], currency, fill["date"], fx)
    return {"key": key, "date": fill["date"], "side": fill["sub_type"],
            "price": round(price / 100, 4) if position["option"] else round(price, 2),
            "portfolio_weight_pct": pct(cash_in_cad(fill, fx) / close_on(values, fill["date"])),
            "decision_id": claimed.get(key)}


def describe_position(position, as_of, market, fx, benchmark, values, claimed, evaluations, checks):
    """One entry of the `positions` list."""
    symbol, option, closed = position["symbol"], position["option"], position["closed"]
    history = market.get(symbol)
    last_trade = [fill for fill in position["fills"] if fill["type"] == "Trade"][-1]
    currency = history["currency"] if history else last_trade["currency"]
    end = closed or as_of
    if option and not closed and option["expiry"] < as_of:
        raise BuildError(f"{position['id']} is past its expiry but the export has no expiry row.")
    value = 0.0
    if not closed:
        last_trades = {symbol: (last_trade["unit_price"], last_trade["currency"])}
        value = holding_value(symbol, position["quantity"], as_of, market, last_trades, fx)
    if history:
        source = "market"
    else:
        source = "last_trade" if option and not closed else "trades"
    first, last = shift(position["opened"], -CHART_MARGIN_DAYS), min(as_of, shift(end, CHART_MARGIN_DAYS))
    adjusted = benchmark["adjusted"]
    kind = "option" if option else "etf" if re.search(r"\bETF\b", position["name"]) else "stock"
    return {
        "id": position["id"], "ticker": position["ticker"],
        "name": DISPLAY_NAMES.get(position["name"], position["name"]), "kind": kind,
        "underlying": position["ticker"] if option else None, "option": option,
        "status": "closed" if closed else "open", "opened": position["opened"], "closed": closed,
        "days_held": days_between(position["opened"], end),
        "weight_pct": None if closed else pct(value / values[as_of]),
        "return_pct": pct(position_return(position, value, fx)),
        "benchmark_return_pct": pct(close_on(adjusted, end) / close_on(adjusted, position["opened"]) - 1),
        "price_source": source, "currency": currency,
        "prices": [{"date": day, "close": round(close, 2)}
                   for day, close in (history["closes"] if history else {}).items() if first <= day <= last],
        "trades": [describe_trade(position, fill, currency, values, claimed, fx) for fill in position["fills"]],
        "evaluation": evaluations.get(position["id"]), "thesis_checks": checks.get(position["id"], []),
    }


# ---------- journal ----------

def check_fields(where, entry, allowed, required=()):
    if not isinstance(entry, dict):
        raise BuildError(f"{where}: expected fields, found something else.")
    # A misspelled needs_review would publish something that should be held back.
    for field in entry:
        if field not in allowed:
            raise BuildError(f"{where}: unknown field '{field}'.")
    for field in required:
        if not entry.get(field):
            raise BuildError(f"{where}: '{field}' is missing.")
    if entry.get("needs_review") not in (None, True, False):
        raise BuildError(f"{where}: needs_review must be true or false.")


def text_field(where, entry, field):
    value = entry.get(field)
    if value is not None and not isinstance(value, str):
        raise BuildError(f"{where}: '{field}' must be text.")
    return value or None


def text_list(where, entry, field):
    items = entry.get(field) or []
    if not isinstance(items, list) or not all(isinstance(item, str) for item in items):
        raise BuildError(f"{where}: every item in '{field}' must be text. "
                         "An item containing a colon needs quotes around it.")
    return items


def date_field(where, entry, field):
    value = entry.get(field)
    if value is None:
        return None
    try:
        return str(date.fromisoformat(str(value)))
    except ValueError:
        raise BuildError(f"{where}: '{field}' must be a date like 2026-01-31.") from None


def choice_field(where, entry, field, choices):
    value = entry.get(field)
    if value is not None and value not in choices:
        raise BuildError(f"{where}: '{field}' must be one of {', '.join(choices)}.")
    return value


def read_theses(journal, traded, held_back):
    """Every thesis that may be published, by ticker."""
    result = {}
    for ticker, versions in (journal.get("theses") or {}).items():
        if ticker not in traded:
            raise BuildError(f"theses.{ticker}: no trades in that ticker.")
        ready = []
        for entry in versions or []:
            where = f"thesis {ticker} {entry.get('date') if isinstance(entry, dict) else ''}".strip()
            check_fields(where, entry, ("date", "text", "catalysts", "exit_conditions", "entry_conditions",
                                        "needs_review"), required=["date"])
            thesis = {"date": date_field(where, entry, "date"), "text": text_field(where, entry, "text"),
                      "catalysts": text_field(where, entry, "catalysts"),
                      "exit_conditions": text_list(where, entry, "exit_conditions"),
                      "entry_conditions": text_list(where, entry, "entry_conditions")}
            if entry.get("needs_review"):
                held_back.append((ticker, where))
            elif not thesis["text"]:
                held_back.append((ticker, where + " (no text yet)"))
            else:
                ready.append(thesis)
        if ready:
            result[ticker] = sorted(ready, key=lambda thesis: thesis["date"])
    return result


def read_decisions(journal, trades_by_key, held_back):
    """Every decision that may be published, with its `trades` still attached."""
    ready, seen, claimed = [], set(), {}
    for number, entry in enumerate(journal.get("decisions") or [], 1):
        where = f"decision '{entry['id']}'" if isinstance(entry, dict) and entry.get("id") else f"decision number {number}"
        check_fields(where, entry, ("id", "date", "type", "trades", "reason", "recorded", "recorded_on",
                                    "needs_review"),
                     required=["id", "date", "trades"])
        if entry["id"] in seen:
            raise BuildError(f"{where}: this id is used twice.")
        seen.add(entry["id"])
        keys = text_list(where, entry, "trades")
        for key in keys:
            if key not in trades_by_key:
                raise BuildError(f"{where}: no trade matches '{key}'.")
            if key in claimed:
                raise BuildError(f"{where}: '{key}' is already claimed by decision '{claimed[key]}'.")
            claimed[key] = entry["id"]
        decision = {"id": text_field(where, entry, "id"), "date": date_field(where, entry, "date"),
                    "reason": text_field(where, entry, "reason"),
                    "recorded": choice_field(where, entry, "recorded", ("at_the_time", "looking_back")),
                    "recorded_on": date_field(where, entry, "recorded_on"), "trades": keys}
        if entry.get("type") and entry["type"] != decision_type(keys):
            print(f"NOTE: {where} says type '{entry['type']}' but its trades make it '{decision_type(keys)}'.")
        tickers = {trades_by_key[key] for key in keys}
        ticker = tickers.pop() if len(tickers) == 1 else None
        if entry.get("needs_review"):
            held_back.append((ticker, where))
        elif not decision["reason"]:
            held_back.append((ticker, where + " (no reason yet)"))
        else:
            ready.append(decision)
    return ready


def read_evaluations(journal, positions, held_back):
    """Every evaluation that may be published, by position id."""
    tickers = {position["id"]: position["ticker"] for position in positions}
    result = {}
    for position_id, entry in (journal.get("evaluations") or {}).items():
        where = f"evaluation '{position_id}'"
        if position_id not in tickers:
            raise BuildError(f"{where}: no position has that id.")
        check_fields(where, entry, ("result", "decision", "exit_condition_triggered", "text", "needs_review"))
        grades = ("good", "mixed", "bad")
        evaluation = {"result": choice_field(where, entry, "result", grades),
                      "decision": choice_field(where, entry, "decision", grades),
                      "exit_condition_triggered": text_field(where, entry, "exit_condition_triggered"),
                      "text": text_field(where, entry, "text")}
        if entry.get("needs_review"):
            held_back.append((tickers[position_id], where))
        else:
            result[position_id] = evaluation
    return result


def read_thesis_checks(journal, positions, held_back):
    """Every thesis check that may be published, by position id, newest first."""
    tickers = {position["id"]: position["ticker"] for position in positions}
    result = {}
    for position_id, checks in (journal.get("thesis_checks") or {}).items():
        if position_id not in tickers:
            raise BuildError(f"thesis_checks '{position_id}': no position has that id.")
        ready = []
        for entry in checks or []:
            where = f"thesis check {position_id} {entry.get('date') if isinstance(entry, dict) else ''}".strip()
            check_fields(where, entry, ("date", "status", "text", "needs_review"), required=["date", "status"])
            check = {"date": date_field(where, entry, "date"),
                     "status": choice_field(where, entry, "status", ("intact", "weakened", "broken")),
                     "text": text_field(where, entry, "text")}
            if entry.get("needs_review"):
                held_back.append((tickers[position_id], where))
            else:
                ready.append(check)
        result[position_id] = sorted(ready, key=lambda check: check["date"], reverse=True)
    return result


def decision_type(keys):
    """buy, sell or mixed, worked out from the trades themselves."""
    sides = {key.split()[1].lower() for key in keys}
    return "mixed" if len(sides) == 2 else sides.pop()


def publish_decisions(decisions, listed_keys):
    """Keep only what covers listed trades. `listed_keys` maps each trade key to its ticker."""
    result = []
    for decision in decisions:
        keys = [key for key in decision["trades"] if key in listed_keys]
        if not keys:
            continue
        result.append({"id": decision["id"], "date": decision["date"],
                       "tickers": sorted({listed_keys[key] for key in keys}),
                       "type": decision_type(keys),
                       "reason": decision["reason"], "recorded": decision["recorded"],
                       "recorded_on": decision["recorded_on"]})
    return sorted(result, key=lambda decision: decision["date"])


def keys_to_tickers(positions):
    """{trade key: ticker} for every buy and sell. An expiry is not a decision, so it is left out."""
    return {trade_key(position, fill): position["ticker"]
            for position in positions for fill in position["fills"] if fill["type"] == "Trade"}


def check_nothing_hidden(node, hidden, path="data"):
    """Last look: no hidden ticker anywhere, including inside journal text."""
    if isinstance(node, dict):
        for key, value in node.items():
            check_nothing_hidden(key, hidden, path)
            check_nothing_hidden(value, hidden, f"{path}.{key}")
    elif isinstance(node, list):
        for item in node:
            name = item["id"] if isinstance(item, dict) and "id" in item else ""
            check_nothing_hidden(item, hidden, f"{path}[{name}]")
    elif isinstance(node, str):
        if any(re.search(rf"(?<![A-Za-z0-9]){re.escape(ticker)}(?![A-Za-z0-9])", node) for ticker in hidden):
            raise BuildError(f"A hidden ticker is mentioned in {path}.")


# ---------- putting it together ----------

def build(rows, settings, journal, market, fx, benchmark, export_date):
    """Returns the contents of data.json and a few facts for the console summary."""
    rows = assign_tax_tickers(classify_deposits(rows, settings))
    first_day = str(settings["starting_deposit"]["date"])
    starting_deposit = float(settings["starting_deposit"]["amount"])
    if rows and rows[0]["date"] < first_day:
        raise BuildError("The export has a row before the starting deposit.")

    as_of = find_as_of(rows, market, benchmark, export_date)
    too_new = sum(row["date"] > as_of for row in rows)
    rows = [row for row in rows if row["date"] <= as_of]
    calendar = trading_calendar(market, benchmark, first_day, as_of)
    values = daily_values(rows, calendar, starting_deposit, market, fx)
    flows = flows_by_day(rows, calendar)
    portfolio = time_weighted(values, flows, starting_deposit)
    adjusted = benchmark["adjusted"]
    benchmark_return = {day: close_on(adjusted, day) / close_on(adjusted, first_day) - 1 for day in calendar}

    positions = merge_dust(split_positions(rows), values, fx)
    number_positions(positions)
    check_every_trade_used_once(rows, positions)

    hidden = journal.get("hidden_tickers") or []
    traded = {position["ticker"] for position in positions}
    if not isinstance(hidden, list) or not set(hidden) <= traded:
        raise BuildError("hidden_tickers: every entry must be a ticker that was traded.")
    if journal.get("show_options") not in (True, False):
        raise BuildError("show_options must be true or false.")
    listed = [position for position in positions if position["ticker"] not in hidden
              and (journal["show_options"] or not position["option"])]

    held_back = []
    theses = read_theses(journal, traded, held_back)
    decisions = read_decisions(journal, keys_to_tickers(positions), held_back)
    evaluations = read_evaluations(journal, positions, held_back)
    checks = read_thesis_checks(journal, positions, held_back)
    listed_keys = keys_to_tickers(listed)
    claimed = {key: decision["id"] for decision in decisions for key in decision["trades"]}

    data = {
        "as_of": as_of,
        "portfolio": {
            "return_pct": pct(headline_return(values[as_of], flows, starting_deposit)),
            "benchmark_return_pct": pct(benchmark_return[as_of]),
            "series": [{"date": day, "portfolio_pct": whole_pct(portfolio[day]),
                        "benchmark_pct": whole_pct(benchmark_return[day])}
                       for day in calendar],
            "commentary": text_field("journal", journal, "commentary"),
            "missing_rationale_count": sum(key not in claimed for key in listed_keys),
            "hidden_trade_count": sum(position["ticker"] in hidden for position in positions),
        },
        "positions": [describe_position(position, as_of, market, fx, benchmark, values, claimed, evaluations, checks)
                      for position in sorted(listed, key=lambda position: position["opened"])],
        "theses": {ticker: versions for ticker, versions in theses.items() if ticker not in hidden},
        "decisions": publish_decisions(decisions, listed_keys),
    }
    check_nothing_hidden(data, hidden)
    facts = {"held_back": [where for ticker, where in held_back if ticker not in hidden],
             "too_new": too_new, "days_behind": days_between(as_of, export_date),
             "options_left_out": 0 if journal["show_options"] else sum(
                 bool(position["option"]) and position["ticker"] not in hidden for position in positions)}
    return data, facts


def print_summary(data, facts, fallbacks):
    portfolio, positions = data["portfolio"], data["positions"]
    print(f"As of {data['as_of']}")
    print(f"Portfolio return {portfolio['return_pct']}%, benchmark {portfolio['benchmark_return_pct']}%")
    open_count = sum(position["status"] == "open" for position in positions)
    print(f"Positions: {open_count} open, {len(positions) - open_count} closed, "
          f"{portfolio['hidden_trade_count']} hidden")
    print(f"Trades with no rationale: {portfolio['missing_rationale_count']}")
    print("Held back: " + (", ".join(facts["held_back"]) or "nothing"))
    print("No market prices, using trade prices: " + (", ".join(fallbacks) or "none"))
    if facts["days_behind"] > 5:
        print(f"WARNING: prices stop {facts['days_behind']} days before the export. Is a holding halted or delisted?")
    if facts["options_left_out"]:
        print(f"Options are switched off: {facts['options_left_out']} left out of the list but still in the totals")
    if facts["too_new"]:
        print(f"Not included yet, dated after {data['as_of']}: {facts['too_new']} export rows")


def print_private_check(rows, settings, export_date):
    """For checking by hand against the broker's app. Console only."""
    print("PRIVATE: do not paste this anywhere.")
    for symbol, quantity in sorted(holdings_on(rows, export_date).items()):
        print(f"  {symbol}: {quantity:.4f}")
    total = float(settings["starting_deposit"]["amount"])
    print(f"  Net deposits {settings['starting_deposit']['date']}: {total:.2f}")
    for row in classify_deposits(rows, settings):
        if row["type"] == "Flow":
            total += row["cash"]
            print(f"  Net deposits {row['date']}: {total:.2f}")


def main():
    path, export_date = latest_export()
    rows = read_export(path)
    settings = yaml.safe_load((PRIVATE / "settings.yaml").read_text(encoding="utf-8"))
    if "--check-private" in sys.argv:
        print_private_check(rows, settings, export_date)
        return
    journal = yaml.safe_load((PRIVATE / "journal.yaml").read_text(encoding="utf-8"))
    market, fx, benchmark, fallbacks = load_prices(
        rows, str(settings["starting_deposit"]["date"]), settings.get("use_trade_prices") or ())
    data, facts = build(rows, settings, journal, market, fx, benchmark, export_date)
    text = json.dumps(data, indent=1, ensure_ascii=False, allow_nan=False) + "\n"
    (REPO / "site" / "data.json").write_text(text, encoding="utf-8", newline="\n")
    print_summary(data, facts, fallbacks)


if __name__ == "__main__":
    try:
        main()
    except BuildError as error:
        sys.exit(f"BUILD STOPPED: {error}")
