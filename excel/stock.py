"""Rebuild direct-share cash flows from the study's recorded fills and receipts."""

import csv
import gzip
import json
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date
from math import isclose


@dataclass
class Month:
    deposits: list[str] = field(default_factory=list)
    trades: dict = field(default_factory=lambda: defaultdict(float))
    corporate_cash: float = 0.0
    gross_dividends: float = 0.0


def _check(actual, expected, context):
    if not isclose(actual, expected, abs_tol=0.000001, rel_tol=0):
        raise ValueError(f"{context}: rebuilt {actual:.9f}, saved {expected:.9f}")


def _months(ledger, currencies, config):
    months = defaultdict(Month)
    with gzip.open(ledger, mode="rt", encoding="utf-8", newline="") as source:
        for row in csv.DictReader(source):
            event = row["event"]
            month = row["date"][:7]
            if event == "contribution":
                months[month].deposits.append(row["scheduled_date"])
            elif event in ("buy", "sell"):
                gross = float(row["units"]) * float(row["price_eur"])
                if event == "sell" and row["reason"] == "cash_merger":
                    _check(float(row["fees_eur"]), 0.0, f"{ledger.name} merger fees")
                    months[month].corporate_cash += gross
                    continue
                non_euro = currencies.get(row["security_id"]) != "EUR"
                fee_rate = config["half_spread"] + (config["fx_fee"] if non_euro else 0.0)
                _check(gross * fee_rate, float(row["fees_eur"]), f"{ledger.name} trade fee")
                category = "liquidation" if row["reason"] == "final_liquidation" else event
                months[month].trades[category, non_euro] += gross
            elif event == "contingent_payment" or (
                event == "lot_disposal" and row["reason"] in ("mixed_merger", "capital_distribution")
            ):
                _check(float(row["fees_eur"]), 0.0, f"{ledger.name} corporate receipt fees")
                months[month].corporate_cash += float(row["gross_proceeds_eur"])
            elif event == "dividend":
                gross = float(row["gross_eur"])
                withheld = gross * config["foreign_dividend_withholding"]
                _check(withheld, float(row["withholding_eur"]), f"{ledger.name} dividend withholding")
                months[month].gross_dividends += gross
    return months


def write_stock(workbook, results, formats, contributions):
    """Write cash flows for each policy and return cells for the other sheets."""
    ledgers = results / "ledgers"
    with (ledgers / "metadata_used.csv").open(encoding="utf-8", newline="") as source:
        currencies = {row["security_id"]: row["currency"].upper() for row in csv.DictReader(source)}
    policies = json.loads((results / "policy_definitions.json").read_text(encoding="utf-8"))

    cash = workbook.add_worksheet("Share cash")
    cash.hide_gridlines(2)
    cash.set_column("A:A", 24)
    cash.set_column("B:B", 13)
    cash.set_column("C:T", 16)
    cash.write(0, 0, "Direct-share cash flows", formats["title"])
    cash.write(1, 0, "Monthly totals use the recorded fills and receipts. Contributions follow their effective trade dates.", formats["note"])
    cash.write(2, 0, "FX columns show trades in non-euro currencies. Corporate receipts include mergers, distributions and rights payments.", formats["note"])
    cash.write(3, 0, "Keep the rows in date order within each case. The cash balance includes dividend tax and excludes CGT.", formats["note"])
    headers = [
        "Case", "Month", "Contributions", "EUR purchases", "FX purchases", "EUR sales",
        "FX sales", "Final EUR sales", "Final FX sales", "Corporate receipts", "Gross dividends",
        "Foreign withholding", "Irish dividend tax", "Total dividend tax", "Purchase costs",
        "Sale costs", "Total trade costs", "Net final sale proceeds", "Cash movement before CGT",
        "Cash to date before CGT",
    ]
    cash.set_row(4, 33)
    cash.write_row(4, 0, headers, formats["header"])
    cash.freeze_panes(5, 2)

    rates = workbook.add_worksheet("Share rates")
    rates.hide_gridlines(2)
    rates.set_column("A:A", 24)
    rates.set_column("B:G", 19)
    rates.write(0, 0, "Direct-share rates", formats["title"])
    rates.write(1, 0, "Changes to FX fees or spreads affect cash costs only. Lot proceeds and cost bases use the original rates.", formats["note"])
    rates.set_row(2, 32)
    rates.write_row(2, 0, ["Case", "FX fee", "Half spread", "Income tax", "USC", "PRSI", "Foreign withholding"], formats["header"])
    rates.freeze_panes(3, 1)

    case_metrics = {}
    row_index = 5
    for rate_index, policy in enumerate(policies, start=3):
        key = policy["key"]
        saved = json.loads((ledgers / f"{key}_summary.json").read_text(encoding="utf-8"))
        config = saved["configuration"]
        fx, spread, income, usc, prsi, withholding = (
            config[name] for name in ("fx_fee", "half_spread", "dividend_income_tax",
                                      "dividend_usc", "dividend_prsi", "foreign_dividend_withholding")
        )
        rates.write(rate_index, 0, key, formats["text"])
        rates.write_row(rate_index, 1, [fx, spread, income, usc, prsi, withholding], formats["percent"])
        rate_cells = {
            name: f"'Share rates'!${column}${rate_index + 1}"
            for name, column in zip(("fx", "spread", "income", "usc", "prsi", "withholding"), "BCDEFG")
        }
        months = _months(ledgers / f"{key}_transactions.csv.gz", currencies, config)
        cumulative = total_costs = total_dividend_tax = total_gross = total_deposits = 0.0
        first_row = row_index + 1
        year_ranges = defaultdict(list)
        for month, facts in sorted(months.items()):
            excel_row = row_index + 1
            month_start = date.fromisoformat(f"{month}-01")
            linked = [contributions[scheduled] for scheduled in facts.deposits]
            deposit_formula = "+".join(ref for ref, _ in linked) or "0"
            deposits = sum(amount for _, amount in linked)
            buy_eur, buy_fx, sale_eur, sale_fx, final_eur, final_fx = [
                facts.trades[category, non_euro]
                for category in ("buy", "sell", "liquidation") for non_euro in (False, True)
            ]
            foreign_tax = facts.gross_dividends * withholding
            irish_tax = facts.gross_dividends * (income + usc + prsi - min(income, withholding))
            dividend_tax = foreign_tax + irish_tax
            purchase_costs = (buy_eur + buy_fx) * spread + buy_fx * fx
            gross_sales = sale_eur + sale_fx + final_eur + final_fx
            sale_costs = gross_sales * spread + (sale_fx + final_fx) * fx
            trade_costs = purchase_costs + sale_costs
            net_final_sale = (final_eur + final_fx) * (1 - spread) - final_fx * fx
            movement = (deposits + gross_sales + facts.corporate_cash + facts.gross_dividends
                        - buy_eur - buy_fx - dividend_tax - trade_costs)
            cumulative += movement
            total_costs += trade_costs
            total_dividend_tax += dividend_tax
            total_gross += facts.gross_dividends
            total_deposits += deposits

            cash.write(row_index, 0, key, formats["text"])
            cash.write_datetime(row_index, 1, month_start, formats["date"])
            cash.write_formula(row_index, 2, f"={deposit_formula}", formats["money"], deposits)
            cash.write_row(row_index, 3, [buy_eur, buy_fx, sale_eur, sale_fx, final_eur, final_fx,
                                         facts.corporate_cash, facts.gross_dividends], formats["input_money"])
            n = excel_row
            r = rate_cells
            cumulative_formula = f"S{n}" if n == first_row else f"T{n - 1}+S{n}"
            formulas = [
                (f"K{n}*{r['withholding']}", foreign_tax),
                (f"K{n}*({r['income']}+{r['usc']}+{r['prsi']}-MIN({r['income']},{r['withholding']}))", irish_tax),
                (f"SUM(L{n}:M{n})", dividend_tax),
                (f"SUM(D{n}:E{n})*{r['spread']}+E{n}*{r['fx']}", purchase_costs),
                (f"SUM(F{n}:I{n})*{r['spread']}+(G{n}+I{n})*{r['fx']}", sale_costs),
                (f"SUM(O{n}:P{n})", trade_costs),
                (f"SUM(H{n}:I{n})*(1-{r['spread']})-I{n}*{r['fx']}", net_final_sale),
                (f"C{n}+SUM(F{n}:K{n})-SUM(D{n}:E{n})-N{n}-Q{n}", movement),
                (cumulative_formula, cumulative),
            ]
            for column, (formula, value) in enumerate(formulas, start=11):
                cash.write_formula(row_index, column, f"={formula}", formats["money"], value)

            year_ranges[month_start.year].append((n, facts.gross_dividends, dividend_tax))
            row_index += 1

        _check(cumulative, saved["final_cash"] + saved["total_cgt"], f"{key} cash before CGT")
        _check(total_costs, saved["transaction_costs"], f"{key} trade costs")
        _check(total_dividend_tax, saved["total_dividend_tax"], f"{key} dividend tax")
        _check(total_gross, saved["total_gross_dividends"], f"{key} gross dividends")
        _check(total_deposits, saved["contributions"], f"{key} contributions")

        case_metrics[key] = {
            "cash_before_cgt": (f"'Share cash'!T{row_index}", cumulative),
            "costs": (f"SUM('Share cash'!Q{first_row}:Q{row_index})", total_costs),
            "dividend_tax": (f"SUM('Share cash'!N{first_row}:N{row_index})", total_dividend_tax),
            "annual_dividends": {
                year: (f"SUM('Share cash'!K{rows[0][0]}:K{rows[-1][0]})", sum(item[1] for item in rows))
                for year, rows in year_ranges.items()
            },
            "annual_dividend_taxes": {
                year: (f"SUM('Share cash'!N{rows[0][0]}:N{rows[-1][0]})", sum(item[2] for item in rows))
                for year, rows in year_ranges.items()
            },
        }

    return case_metrics
