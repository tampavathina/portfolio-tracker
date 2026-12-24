"""Writes an invented data.json (made-up tickers and numbers) for working on the screens.

  python tests/make_sample.py <output path>
"""
import json
import random
import sys
from datetime import date, timedelta

random.seed(4)
START, END = date(2025, 1, 6), date(2025, 6, 27)
DAYS = [START + timedelta(i) for i in range((END - START).days + 1) if (START + timedelta(i)).weekday() < 5]


def walk(start, drift, vol):
    out, p = {}, start
    for d in DAYS:
        out[str(d)] = round(p, 2)
        p *= 1 + random.gauss(drift, vol)
    return out


def trade(key_name, day, side, price, decision=None):
    return {"key": f"{day} {side} {key_name}", "date": day, "side": side, "price": price,
            "portfolio_weight_pct": None if side == "EXPIRED" else 4.2, "decision_id": decision}


def position(pid, ticker, name, kind, opened, closed, ret, bench, trades, prices=None, weight=None,
             source="market", currency="USD", option=None, evaluation=None, checks=()):
    last = closed or str(END)
    return {"id": pid, "ticker": ticker, "name": name, "kind": kind,
            "underlying": ticker if option else None, "option": option,
            "status": "closed" if closed else "open", "opened": opened, "closed": closed,
            "days_held": (date.fromisoformat(last) - date.fromisoformat(opened)).days,
            "weight_pct": weight, "return_pct": ret, "benchmark_return_pct": bench, "price_source": source,
            "currency": currency, "prices": [{"date": d, "close": c} for d, c in (prices or {}).items() if d <= last],
            "trades": trades, "evaluation": evaluation, "thesis_checks": list(checks)}


acme, wdgt, idx = walk(20, .003, .03), walk(80, -.002, .025), walk(50, .0006, .008)
total, bench = walk(100, .0008, .009), walk(100, .0006, .007)
fills = [trade("ACME", d, s, acme[d], i) for d, s, i in [
    ("2025-01-07", "BUY", "acme-start"), ("2025-01-07", "BUY", "acme-start"),
    ("2025-02-11", "BUY", None), ("2025-04-02", "SELL", "april-shuffle"), ("2025-05-20", "BUY", None)]]
data = {
    "as_of": str(END),
    "portfolio": {
        "return_pct": 7.41, "benchmark_return_pct": round(bench[str(END)] - 100, 2),
        "series": [{"date": d, "portfolio_pct": round(total[d] - 100), "benchmark_pct": round(bench[d] - 100)}
                   for d in total],
        "commentary": None, "missing_rationale_count": 6, "hidden_trade_count": 2},
    "positions": [
        position("INDX-1", "INDX", "Sample Broad Market ETF", "etf", "2025-01-06", None, 3.2, 4.1,
                 [trade("INDX", "2025-01-06", "BUY", idx["2025-01-06"])], idx, 38.4, currency="CAD"),
        position("ACME-1", "ACME", "Acme Rockets Inc.", "stock", "2025-01-07", None, 24.6, 4.0, fills, acme, 27.3,
                 checks=[{"date": "2025-06-20", "status": "weakened", "text": "Invented check: one launch slipped."},
                         {"date": "2025-05-20", "status": "intact", "text": "Invented check: orders kept growing."}]),
        position("WDGT-1", "WDGT", "Widget Makers Corp", "stock", "2025-02-03", "2025-04-02", -11.8, 1.3, [
            trade("WDGT", "2025-02-03", "BUY", wdgt["2025-02-03"], "wdgt-start"),
            trade("WDGT", "2025-04-02", "SELL", wdgt["2025-04-02"], "april-shuffle")], wdgt,
            evaluation={"result": "bad", "decision": "mixed", "exit_condition_triggered": "Margins shrink two quarters running",
                        "text": "Invented evaluation text for layout. The exit rule was followed, but late."}),
        position("ACME-2025-03-21-C-22.5", "ACME", "Acme Rockets Inc.", "option", "2025-03-10", "2025-03-21", -100.0, .4, [
            trade("ACME-2025-03-21-C-22.5", "2025-03-10", "BUY", .06),
            trade("ACME-2025-03-21-C-22.5", "2025-03-21", "EXPIRED", 0)],
            option={"type": "call", "strike": 22.5, "expiry": "2025-03-21"}, source="trades"),
        position("WDGT-2", "WDGT", "Widget Makers Corp", "stock", "2025-05-05", "2025-05-05", 0.0, 0.0, [
            trade("WDGT", "2025-05-05", "BUY", 71.2), trade("WDGT", "2025-05-05", "SELL", 71.2)], source="trades"),
        position("ACME-2025-09-19-P-18", "ACME", "Acme Rockets Inc.", "option", "2025-06-02", None, 50.0, .9, [
            trade("ACME-2025-09-19-P-18", "2025-06-02", "BUY", .4, "acme-put")], weight=1.6,
            option={"type": "put", "strike": 18, "expiry": "2025-09-19"}, source="last_trade")],
    "theses": {"ACME": [
        {"date": "2025-01-06", "text": "Invented thesis, version one. Rockets sell.\n\nA second paragraph for layout.",
         "catalysts": "Launch season", "exit_conditions": ["Two failed launches", "Growth below 20%"], "entry_conditions": []},
        {"date": "2025-05-19", "text": "Invented thesis, version two. " + "Rockets still sell, and this sentence repeats. " * 12,
         "catalysts": None, "exit_conditions": ["Two failed launches"], "entry_conditions": ["Price under its spring high"]}]},
    "decisions": [
        {"id": i, "date": d, "tickers": t, "type": k, "reason": r, "recorded": rec, "recorded_on": on} for i, d, t, k, r, rec, on in [
            ("acme-start", "2025-01-07", ["ACME"], "buy", "Invented reason: first position in rockets.", "at_the_time", "2025-01-07"),
            ("wdgt-start", "2025-02-03", ["WDGT"], "buy", "Invented reason: widgets looked cheap.", "looking_back", "2025-06-27"),
            ("april-shuffle", "2025-04-02", ["ACME", "WDGT"], "sell", "Invented reason: one decision covering two sales.", "looking_back", "2025-06-27"),
            ("acme-put", "2025-06-02", ["ACME"], "buy", "Invented reason: a small hedge.", "at_the_time", "2025-06-02")]],
}
with open(sys.argv[1], "w", encoding="utf-8", newline="\n") as fh:
    json.dump(data, fh, indent=1)
