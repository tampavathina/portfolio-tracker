"""Tests for build.py. Every ticker, price and amount here is invented, and nothing reads the
private folder or the network. Expected numbers are worked out by hand in the comments.

  python -m unittest discover tests
"""
import csv
import json
import re
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import build as b

D1, D2, D3, D4, D5 = "2025-03-03", "2025-03-04", "2025-03-05", "2025-03-06", "2025-03-07"  # Monday to Friday
DAYS = [D1, D2, D3, D4, D5]
CALL = "ABC  250307C00030000"
CALL_ID = "ABC-2025-03-07-C-30"
COLUMNS = ["effective_date", "effective_time", "activity_type", "activity_sub_type", "symbol", "name",
           "currency", "quantity", "unit_price", "net_cash_amount"]


def raw(day, clock, kind, sub="-", symbol="", name="", currency="CAD", quantity="", price="", cash=""):
    return dict(zip(COLUMNS, map(str, [day, clock, kind, sub, symbol, name, currency, quantity, price, cash])))


def trade(day, side, symbol, quantity, price, currency="CAD", clock="10:00:00", name="Some Company"):
    sign = 1 if side == "BUY" else -1
    return b.parse_row(raw(day, clock, "Trade", side, symbol, name, currency, sign * quantity, price,
                           -sign * quantity * price))


def money(day, kind, cash, currency="CAD", sub="-", symbol="", clock="0:00:00"):
    return b.parse_row(raw(day, clock, kind, sub, symbol, "", currency, "", "", cash))


def expiry(day, symbol, quantity):
    return b.parse_row(raw(day, "16:15:00", "OptionExpiry", "-", symbol, "Some Company", "", -quantity))


def history(prices, currency="CAD", days=DAYS):
    closes = dict(zip(days, prices))
    return {"currency": currency, "closes": closes, "adjusted": closes, "lows": closes, "highs": closes}


FX = dict.fromkeys(DAYS, 1.5)
BENCHMARK = history([100, 101, 102, 103, 104])


def sample_rows():
    """One small portfolio that starts with 1000 CAD. HID is the hidden ticker."""
    return b.sort_rows([
        trade(D1, "BUY", "XYZ", 10, 20, name="Xyz Index ETF"),
        money(D1, "FxExchange", -300, clock="9:00:00"), money(D1, "FxExchange", 200, "USD", clock="9:00:00"),
        trade(D1, "BUY", "ABC", 4, 25, "USD"),
        money(D2, "MoneyMovement", 100, sub="EFT"),
        money(D2, "MoneyMovement", 7, sub="EFT"), money(D2, "Fee", -7),
        trade(D3, "BUY", "HID", 2, 10), trade(D4, "SELL", "HID", 2, 5),
        trade(D3, "BUY", CALL, 1, 10, "USD"), expiry(D5, CALL, 1),
    ])


def sample_settings():
    return {"starting_deposit": {"date": D1, "amount": 1000}, "investment_eft": [{"date": D2, "amount": 100}],
            "subscription_eft_amount": 7}


def sample_market():
    return {"XYZ": history([20, 21, 22, 22, 24]), "ABC": history([25, 25, 30, 30, 20], "USD"),
            "HID": history([10, 10, 10, 5, 5])}


def sample_journal(**changes):
    return {"hidden_tickers": ["HID"], "show_options": True, "commentary": None, "theses": {}, "decisions": [],
            "evaluations": {}, **changes}


def decision(**changes):
    return {"id": "first", "date": D1, "trades": [f"{D1} BUY ABC"], "reason": "Invented reason.",
            "recorded": "looking_back", "recorded_on": D5, **changes}


def run(journal=None, rows=None, settings=None, export_date=D5):
    return b.build(rows or sample_rows(), settings or sample_settings(), journal or sample_journal(),
                   sample_market(), FX, BENCHMARK, export_date)


def positions_by_id(data):
    return {position["id"]: position for position in data["positions"]}


class ReadingTheExport(unittest.TestCase):
    def test_times_sort_as_numbers_not_text(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "invented.csv"
            with open(path, "w", encoding="utf-8-sig", newline="") as file:
                writer = csv.DictWriter(file, COLUMNS)
                writer.writeheader()
                writer.writerow(raw(D1, "10:00:00", "Trade", "SELL", "ABC", "", "CAD", -1, 5, 5))
                writer.writerow(raw(D1, "9:30:01", "Trade", "BUY", "ABC", "", "CAD", 1, 5, -5))
            self.assertEqual([row["sub_type"] for row in b.read_export(path)], ["BUY", "SELL"])

    def test_option_symbol(self):
        ticker, option = b.parse_symbol("ABC  260116P00015500")
        self.assertEqual((ticker, option), ("ABC", {"type": "put", "strike": 15.5, "expiry": "2026-01-16"}))
        self.assertEqual(b.option_id(ticker, option), "ABC-2026-01-16-P-15.5")

    def test_trailing_zeros_are_dropped_from_the_strike(self):
        self.assertEqual(b.option_id(*b.parse_symbol("ABC  260116C00016000")), "ABC-2026-01-16-C-16")

    def test_plain_ticker_has_no_option(self):
        self.assertEqual(b.parse_symbol("ABC"), ("ABC", None))

    def test_unknown_activity_stops_without_showing_the_amount(self):
        with self.assertRaisesRegex(b.BuildError, "StockSplit") as caught:
            money(D1, "StockSplit", 987.65)
        self.assertNotIn("987", str(caught.exception))


class DepositsAndTax(unittest.TestCase):
    def test_unknown_deposit_stops_without_showing_the_amount(self):
        with self.assertRaisesRegex(b.BuildError, D3) as caught:
            b.classify_deposits([*sample_rows(), money(D3, "MoneyMovement", 987.65, sub="EFT")], sample_settings())
        self.assertNotIn("987", str(caught.exception))

    def test_settings_deposit_without_a_row_stops(self):
        settings = {**sample_settings(), "investment_eft": [{"date": D2, "amount": 100}, {"date": D4, "amount": 55}]}
        with self.assertRaisesRegex(b.BuildError, D4):
            b.classify_deposits(sample_rows(), settings)

    def test_tax_goes_to_the_dividend_payer(self):
        rows = [money(D2, "Tax", -1, "USD", "NRT"), money(D2, "Dividend", 8, "USD", symbol="ABC"),
                money(D2, "Dividend", 3, "CAD", symbol="XYZ")]
        self.assertEqual(b.assign_tax_tickers(rows)[0]["ticker"], "ABC")

    def test_two_dividends_and_two_taxes_from_one_ticker_are_fine(self):
        rows = [money(D2, "Dividend", 8, symbol="ABC"), money(D2, "Dividend", 2, symbol="ABC"),
                money(D2, "Tax", -1, sub="NRT"), money(D2, "Tax", -0.5, sub="NRT")]
        self.assertEqual([row["ticker"] for row in b.assign_tax_tickers(rows)], ["ABC"] * 4)

    def test_tax_that_could_belong_to_two_tickers_stops(self):
        rows = [money(D2, "Dividend", 8, symbol="ABC"), money(D2, "Dividend", 3, symbol="XYZ"),
                money(D2, "Tax", -1, sub="NRT")]
        with self.assertRaises(b.BuildError):
            b.assign_tax_tickers(rows)


class OtherFees(unittest.TestCase):
    def test_a_fee_that_is_not_the_subscription_stops_the_build(self):
        with self.assertRaisesRegex(b.BuildError, "not the subscription fee"):
            run(rows=b.sort_rows(sample_rows() + [money(D3, "Fee", -3)]))


class Positions(unittest.TestCase):
    def split(self, rows, portfolio_value=1000):
        positions = b.merge_dust(b.split_positions(rows), dict.fromkeys(DAYS, portfolio_value), FX)
        b.number_positions(positions)
        return positions

    def test_buying_back_after_zero_starts_a_new_position(self):
        # 0.1 + 0.2 - 0.3 is not exactly zero in floating point, but the position is closed.
        positions = self.split([trade(D1, "BUY", "ABC", 0.1, 500), trade(D1, "BUY", "ABC", 0.2, 500),
                                trade(D2, "SELL", "ABC", 0.3, 500), trade(D3, "BUY", "ABC", 1, 500)])
        self.assertEqual([(p["id"], p["opened"], p["closed"]) for p in positions],
                         [("ABC-1", D1, D2), ("ABC-2", D3, None)])

    def test_tiny_short_rebuy_is_merged(self):
        # The rebuy is worth 5 of 1000 = 0.5%, and closes 2 days after the last exit.
        rows = [trade(D1, "BUY", "ABC", 10, 10), trade(D2, "SELL", "ABC", 10, 12),
                trade(D3, "BUY", "ABC", 0.5, 10), trade(D4, "SELL", "ABC", 0.5, 10)]
        positions = self.split(rows)
        self.assertEqual([(p["id"], p["closed"], len(p["fills"])) for p in positions], [("ABC-1", D4, 4)])
        # Cost 100 + 5, sales 120 + 5: 20 / 105.
        self.assertAlmostEqual(b.position_return(positions[0], 0, FX), 20 / 105)

    def test_larger_or_slower_rebuys_are_not_merged(self):
        first = [trade(D1, "BUY", "ABC", 10, 10), trade(D1, "SELL", "ABC", 10, 12)]
        larger = [trade(D3, "BUY", "ABC", 1, 10), trade(D4, "SELL", "ABC", 1, 10)]  # exactly 1%
        slower = [trade(D3, "BUY", "ABC", 0.5, 10), trade("2025-03-14", "SELL", "ABC", 0.5, 10)]  # 11 days
        still_open = [trade(D3, "BUY", "ABC", 0.5, 10)]
        for rebuy in (larger, slower, still_open):
            self.assertEqual(len(self.split(first + rebuy)), 2)

    def test_selling_out_and_rebuying_on_one_day(self):
        rows = b.sort_rows([trade(D1, "BUY", "ABC", 5, 10), trade(D2, "BUY", "ABC", 5, 10, clock="10:30:00"),
                            trade(D2, "SELL", "ABC", 5, 10, clock="9:30:00")])
        self.assertEqual([(p["id"], p["closed"]) for p in self.split(rows)], [("ABC-1", D2), ("ABC-2", None)])

    def test_option_sold_in_part_and_the_rest_expires(self):
        rows = [trade(D1, "BUY", CALL, 4, 10), trade(D2, "SELL", CALL, 1, 20), expiry(D5, CALL, 3)]
        position = self.split(rows)[0]
        self.assertEqual(position["closed"], D5)
        self.assertAlmostEqual(b.position_return(position, 0, FX), -0.5)  # cost 40, sales 20

    def test_buying_the_same_contract_again_adds_2(self):
        rows = [trade(D1, "BUY", CALL, 1, 1), trade(D1, "SELL", CALL, 1, 1), trade(D2, "BUY", CALL, 1, 1)]
        self.assertEqual([p["id"] for p in self.split(rows)], [CALL_ID, CALL_ID + "-2"])

    def test_return_with_two_currencies(self):
        # Buy for 300 CAD. Sell for 100 USD at 1.6 = 160 CAD, then 110 USD at 1.5 = 165 CAD. 25 / 300.
        rows = [trade(D1, "BUY", "ABC", 10, 30), trade(D2, "SELL", "ABC", 5, 20, "USD"),
                trade(D3, "SELL", "ABC", 5, 22, "USD")]
        fx = {D1: 1.4, D2: 1.6, D3: 1.5}
        self.assertAlmostEqual(b.position_return(b.split_positions(rows)[0], 0, fx), 25 / 300)

    def test_dividends_less_tax_count(self):
        # Cost 100, still worth 100, dividend 8, tax 1: 7%.
        rows = b.assign_tax_tickers([trade(D1, "BUY", "ABC", 10, 10), money(D2, "Dividend", 8, symbol="ABC"),
                                     money(D2, "Tax", -1, sub="NRT")])
        self.assertAlmostEqual(b.position_return(b.split_positions(rows)[0], 100, FX), 0.07)

    def test_dividend_after_the_exit_belongs_to_that_position(self):
        rows = [trade(D1, "BUY", "ABC", 1, 10), trade(D2, "SELL", "ABC", 1, 10), money(D3, "Dividend", 1, symbol="ABC"),
                trade(D4, "BUY", "ABC", 1, 10)]
        self.assertEqual([len(p["income"]) for p in b.split_positions(rows)], [1, 0])

    def test_selling_more_than_held_stops(self):
        rows = [trade(D1, "BUY", "ABC", 1, 10), trade(D2, "SELL", "ABC", 2, 10)]
        with self.assertRaisesRegex(b.BuildError, "More ABC sold"):
            b.daily_values(rows, DAYS, 100, sample_market(), FX)


class PortfolioReturn(unittest.TestCase):
    def test_deposit_and_withdrawal_do_not_move_the_time_weighted_return(self):
        # Up 10%, then money in and out with flat prices.
        values = {D1: 110, D2: 160, D3: 130}
        result = b.time_weighted(values, {D2: 50, D3: -30}, 100)
        for day in values:
            self.assertAlmostEqual(result[day], 0.10)

    def test_weekend_deposit_counts_on_the_next_trading_day(self):
        flow = {**money("2025-03-08", "MoneyMovement", 50, sub="EFT"), "type": "Flow"}
        self.assertEqual(b.flows_by_day([flow], [D5, "2025-03-10"]), {"2025-03-10": 50})

    def test_headline_is_profit_over_the_starting_deposit(self):
        # Ends at 1300 after 1000 + 200 - 100 of deposits: profit 200 on 1000.
        self.assertAlmostEqual(b.headline_return(1300, {D2: 200, D3: -100}, 1000), 0.20)

    def test_spending_more_cash_than_there_is_stops(self):
        with self.assertRaisesRegex(b.BuildError, "CAD cash goes negative"):
            b.daily_values([trade(D1, "BUY", "ABC", 10, 25)], DAYS, 200, sample_market(), FX)

    def test_whole_portfolio(self):
        # Day 1: XYZ 200, ABC 4 x 25 x 1.5 = 150, cash 500 CAD + 100 USD x 1.5. Total 1000.
        # Day 2: XYZ 210, ABC 150, cash 600 + 150. Total 1110, of which 100 was deposited.
        # Day 5: XYZ 240, ABC 120, HID lost 10 and the call lost 10 USD, cash 590 + 135. Total 1085.
        data, _ = run()
        series = [point["portfolio_pct"] for point in data["portfolio"]["series"]]
        self.assertEqual(series[:2], [0, 1])   # 1110 / 1100 is +0.91%, shown as a whole percent
        self.assertEqual(series[-1], -1)       # 1085 / 1100 is -1.36%
        self.assertEqual(data["portfolio"]["return_pct"], -1.5)  # (1085 - 1100) / 1000
        self.assertEqual(data["portfolio"]["benchmark_return_pct"], 4.0)
        found = positions_by_id(data)
        self.assertEqual(found["XYZ-1"]["return_pct"], 20.0)
        self.assertEqual(found["XYZ-1"]["weight_pct"], 22.12)    # 240 / 1085
        self.assertEqual(found["ABC-1"]["trades"][0]["portfolio_weight_pct"], 15.0)
        self.assertIsNone(found[CALL_ID]["trades"][-1]["portfolio_weight_pct"])  # the expiry
        self.assertEqual(found["XYZ-1"]["kind"], "etf")
        self.assertEqual(found["ABC-1"]["return_pct"], -20.0)

    def test_subscription_money_changes_nothing(self):
        without = [row for row in sample_rows() if row["type"] != "Fee" and abs(row["cash"]) != 7]
        self.assertEqual(run()[0], run(rows=without)[0])

    def test_expired_option_loses_everything(self):
        call = positions_by_id(run()[0])[CALL_ID]
        self.assertEqual((call["return_pct"], call["status"], call["closed"]), (-100.0, "closed", D5))
        self.assertEqual([t["side"] for t in call["trades"]], ["BUY", "EXPIRED"])
        self.assertEqual(call["trades"][0]["price"], 0.1)  # 10 per contract is 0.10 per share

    def test_open_option_is_valued_at_its_last_trade(self):
        data, _ = run(export_date=D4)
        call = positions_by_id(data)[CALL_ID]
        self.assertEqual((data["as_of"], call["price_source"], call["return_pct"]), (D4, "last_trade", 0.0))


class Prices(unittest.TestCase):
    def test_trade_outside_the_days_range_fails_the_check(self):
        prices = history([10, 10, 10, 10, 10], "USD")
        # 15.45 CAD is 10.30 USD, inside 4%. 15.75 CAD is 10.50 USD, outside it.
        self.assertTrue(b.prices_match_trades(prices, [trade(D1, "BUY", "ABC", 1, 15.45)], FX))
        self.assertFalse(b.prices_match_trades(prices, [trade(D1, "BUY", "ABC", 1, 15.75)], FX))

    def test_weekend_trade_may_match_the_session_on_either_side(self):
        prices = history([10, 20], days=[D5, "2025-03-10"])
        self.assertTrue(b.prices_match_trades(prices, [trade("2025-03-08", "BUY", "ABC", 1, 20)], FX))
        self.assertFalse(b.prices_match_trades(prices, [trade("2025-03-08", "BUY", "ABC", 1, 15)], FX))

    def test_the_listing_that_matches_the_trades_is_chosen(self):
        american, canadian = history([90] * 5, "USD"), history([10] * 5)
        trades = [trade(D1, "BUY", "ABC", 1, 10)]
        self.assertIs(b.choose_history("ABC", [american, canadian], trades, FX), canadian)
        self.assertIsNone(b.choose_history("ABC", [], trades, FX))
        with self.assertRaisesRegex(b.BuildError, "more than one listing"):
            b.choose_history("ABC", [canadian, canadian], trades, FX)

    def test_a_stock_split_stops_the_build(self):
        # Bought at 10. After a 2-for-1 split, the price source shows that day as 5.
        with self.assertRaisesRegex(b.BuildError, "ABC: market prices exist but don't match"):
            b.choose_history("ABC", [history([5] * 5)], [trade(D1, "BUY", "ABC", 1, 10)], FX)

    def chart(self, downloaded_at):
        # 1741305600 is 2025-03-07 00:00 UTC. 1749164400 is 2025-06-05 23:00 UTC, midnight on the 6th in London.
        return {"downloaded_at": downloaded_at, "timestamp": [1741305600, 1749078000, 1749164400],
                "meta": {"symbol": "ABC", "currency": "USD", "exchangeTimezoneName": "Europe/London",
                         "currentTradingPeriod": {"regular": {"end": 1749250000}}},
                "indicators": {"quote": [{"close": [1, None, 3], "low": [1, None, 3], "high": [1, None, 3]}]}}

    def test_chart_uses_the_exchange_time_zone_and_skips_empty_closes(self):
        self.assertEqual(b.parse_chart(self.chart(1749260000))["closes"], {"2025-03-07": 1, "2025-06-06": 3})

    def test_unfinished_session_is_not_a_close(self):
        self.assertEqual(b.parse_chart(self.chart(1749200000))["closes"], {"2025-03-07": 1})


class Journal(unittest.TestCase):
    def assert_stops(self, pattern, **changes):
        with self.assertRaisesRegex(b.BuildError, pattern):
            run(sample_journal(**changes))

    def test_decision_is_linked_to_its_trades(self):
        data, _ = run(sample_journal(decisions=[decision(trades=[f"{D1} BUY ABC", f"{D3} BUY {CALL_ID}"])]))
        self.assertEqual(data["decisions"][0]["type"], "buy")
        self.assertEqual(data["decisions"][0]["tickers"], ["ABC"])
        self.assertEqual(positions_by_id(data)[CALL_ID]["trades"][0]["decision_id"], "first")
        self.assertEqual(data["portfolio"]["missing_rationale_count"], 1)  # only XYZ is left

    def test_missing_rationale_skips_hidden_trades_and_expiries(self):
        self.assertEqual(run()[0]["portfolio"]["missing_rationale_count"], 3)  # XYZ, ABC and the call

    def test_missing_rationale_counts_a_key_once(self):
        rows = b.sort_rows([*sample_rows(), trade(D1, "BUY", "XYZ", 1, 20, clock="11:00:00")])
        self.assertEqual(run(rows=rows)[0]["portfolio"]["missing_rationale_count"], 3)

    def test_needs_review_is_held_back_everywhere(self):
        held = {"needs_review": True}
        data, facts = run(sample_journal(
            theses={"ABC": [{"date": D1, "text": "SECRET", **held}, {"date": D2, "text": "Shown"}]},
            decisions=[decision(reason="SECRET", **held)],
            evaluations={"ABC-1": {"text": "SECRET", **held}}))
        self.assertNotIn("SECRET", json.dumps(data))
        self.assertEqual([thesis["text"] for thesis in data["theses"]["ABC"]], ["Shown"])
        self.assertEqual(data["portfolio"]["missing_rationale_count"], 3)
        self.assertEqual(len(facts["held_back"]), 3)

    def test_decision_without_a_reason_is_still_missing(self):
        data, _ = run(sample_journal(decisions=[decision(reason=None)]))
        self.assertEqual((data["decisions"], data["portfolio"]["missing_rationale_count"]), ([], 3))

    def test_hidden_ticker_counts_in_the_total_but_appears_nowhere(self):
        data, _ = run(sample_journal(
            theses={"HID": [{"date": D1, "text": "x"}]}, evaluations={"HID-1": {"result": "bad"}},
            decisions=[decision(id="a", trades=[f"{D3} BUY HID"]),
                       decision(id="b", trades=[f"{D4} SELL HID", f"{D1} BUY ABC"])]))
        self.assertNotIn("HID", json.dumps(data))
        self.assertEqual(data["portfolio"]["hidden_trade_count"], 1)
        self.assertEqual([(d["id"], d["tickers"], d["type"]) for d in data["decisions"]], [("b", ["ABC"], "buy")])
        self.assertEqual(data["portfolio"]["return_pct"], -1.5)  # HID's loss of 10 is in here

    def test_hidden_ticker_inside_text_stops(self):
        self.assert_stops(r"decisions\[first\]\.reason", decisions=[decision(reason="Sold HID for this.")])

    def test_options_can_be_left_out_of_the_list_but_not_the_total(self):
        data, facts = run(sample_journal(show_options=False))
        self.assertEqual(set(positions_by_id(data)), {"XYZ-1", "ABC-1"})
        self.assertEqual(data["portfolio"]["return_pct"], -1.5)
        self.assertEqual(facts["options_left_out"], 1)

    def test_thesis_checks_are_kept_newest_first(self):
        old, new = {"date": D1, "status": "intact", "text": "Old."}, {"date": D4, "status": "weakened", "text": "New."}
        held = {"date": D5, "status": "broken", "text": "SECRET", "needs_review": True}
        data, facts = run(sample_journal(thesis_checks={"XYZ-1": [old, held, new]}))
        self.assertEqual(positions_by_id(data)["XYZ-1"]["thesis_checks"], [new, old])
        self.assertEqual(positions_by_id(data)["ABC-1"]["thesis_checks"], [])
        self.assertEqual(facts["held_back"], [f"thesis check XYZ-1 {D5}"])
        self.assert_stops("ABC-9.*no position", thesis_checks={"ABC-9": [old]})
        self.assert_stops("'status' must be one of", thesis_checks={"XYZ-1": [{**old, "status": "fine"}]})

    def test_errors_name_the_entry(self):
        self.assert_stops("first.*no trade matches", decisions=[decision(trades=[f"{D2} BUY ABC"])])
        self.assert_stops("second.*already claimed by decision 'first'", decisions=[decision(), decision(id="second")])
        self.assert_stops("first.*used twice", decisions=[decision(), decision(trades=[f"{D1} BUY XYZ"])])
        self.assert_stops("ABC-9.*no position", evaluations={"ABC-9": {"result": "good"}})
        self.assert_stops("ABC-1.*'result' must be one of", evaluations={"ABC-1": {"result": "great"}})
        self.assert_stops("ABC-1.*'decision' must be one of", evaluations={"ABC-1": {"decision": "fine"}})
        self.assert_stops(f"thesis ABC {D1}.*exit_conditions",
                          theses={"ABC": [{"date": D1, "text": "x", "exit_conditions": [{"Growth": "slows"}]}]})
        self.assert_stops("first.*needs_reveiw", decisions=[decision(needs_reveiw=True)])

    def test_empty_optional_fields_are_fine(self):
        data, _ = run(sample_journal(theses={"ABC": [{"date": D1, "text": "x", "exit_conditions": None}], "XYZ": None},
                                     decisions=[decision(recorded=None, recorded_on=None)],
                                     evaluations={"ABC-1": {"result": "good", "text": None}}))
        self.assertEqual(data["theses"]["ABC"][0]["exit_conditions"], [])
        self.assertEqual(positions_by_id(data)["ABC-1"]["evaluation"]["result"], "good")


class PublicOutput(unittest.TestCase):
    def test_no_private_field_names(self):
        def names(node):
            if isinstance(node, dict):
                return set(node).union(*map(names, node.values()))
            return set().union(*map(names, node)) if isinstance(node, list) else set()
        data, _ = run(sample_journal(decisions=[decision()], theses={"ABC": [{"date": D1, "text": "x"}]},
                                     evaluations={"ABC-1": {"result": "good"}}))
        private = re.compile("quantity|shares|cash|deposit|amount|cost|value|dollar|account|currency_rate", re.I)
        self.assertEqual([name for name in names(data) if private.search(name)], [])
        json.dumps(data, allow_nan=False)


if __name__ == "__main__":
    unittest.main()
