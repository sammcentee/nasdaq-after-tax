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


def _share_total(metric, case, year=None):
    criteria = f'(ShareCash[Case]="{case}")'
    if year is not None:
        criteria += (f"*(ShareCash[Month]>=DATE({year},1,1))"
                     f"*(ShareCash[Month]<DATE({year + 1},1,1))")
    return f"SUMPRODUCT({criteria}*ShareCash[{metric}])"


def _row_ref(first, last=None):
    columns = f"[{first}]:[{last}]" if last else f"[{first}]"
    return f"ShareCash[[#This Row],{columns}]"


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
    cash.write(1, 0, "The cash flows use the study contributions, fills and receipts. Contributions follow their effective trade dates.", formats["note"])
    cash.write(2, 0, "FX columns show trades in non-euro currencies. The cash balance includes dividend tax and excludes CGT.", formats["note"])
    cash.write(3, 0, "FX fees and spread affect cash costs. CGT uses the recorded proceeds and cost bases.", formats["note"])
    headers = [
        "Case", "Month", "Study contributions", "EUR purchases", "FX purchases", "EUR sales",
        "FX sales", "Final EUR sales", "Final FX sales", "Corporate receipts", "Gross dividends",
        "Foreign withholding", "Irish dividend tax", "Total dividend tax", "Purchase costs",
        "Sale costs", "Total trade costs", "Net final sale proceeds", "Cash movement before CGT",
        "Cash to date before CGT",
    ]
    cash.set_row(4, 33)
    cash.freeze_panes(5, 2)

    case_metrics = {}
    row_index = 5
    for policy in policies:
        key = policy["key"]
        saved = json.loads((ledgers / f"{key}_summary.json").read_text(encoding="utf-8"))
        config = saved["configuration"]
        fx, spread, income, usc, prsi, withholding = (
            config[name] for name in ("fx_fee", "half_spread", "dividend_income_tax",
                                      "dividend_usc", "dividend_prsi", "foreign_dividend_withholding")
        )
        months = _months(ledgers / f"{key}_transactions.csv.gz", currencies, config)
        cumulative = total_costs = total_dividend_tax = total_gross = total_deposits = 0.0
        yearly_dividends = defaultdict(float)
        yearly_dividend_tax = defaultdict(float)
        for month, facts in sorted(months.items()):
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
            formulas = [
                (f"{_row_ref('Gross dividends')}*DividendWithholding", foreign_tax),
                (f"{_row_ref('Gross dividends')}*(DividendIncomeTax+DividendUSC+DividendPRSI"
                 "-MIN(DividendIncomeTax,DividendWithholding))", irish_tax),
                (f"SUM({_row_ref('Foreign withholding', 'Irish dividend tax')})", dividend_tax),
                (f"SUM({_row_ref('EUR purchases', 'FX purchases')})*ShareHalfSpread"
                 f"+{_row_ref('FX purchases')}*ShareFXFee", purchase_costs),
                (f"SUM({_row_ref('EUR sales', 'Final FX sales')})*ShareHalfSpread"
                 f"+({_row_ref('FX sales')}+{_row_ref('Final FX sales')})*ShareFXFee", sale_costs),
                (f"SUM({_row_ref('Purchase costs', 'Sale costs')})", trade_costs),
                (f"SUM({_row_ref('Final EUR sales', 'Final FX sales')})*(1-ShareHalfSpread)"
                 f"-{_row_ref('Final FX sales')}*ShareFXFee", net_final_sale),
                (f"{_row_ref('Study contributions')}+SUM({_row_ref('EUR sales', 'Gross dividends')})"
                 f"-SUM({_row_ref('EUR purchases', 'FX purchases')})"
                 f"-{_row_ref('Total dividend tax')}-{_row_ref('Total trade costs')}", movement),
                (f"SUMPRODUCT((ShareCash[Case]={_row_ref('Case')})*(ShareCash[Month]<={_row_ref('Month')})"
                 "*ShareCash[Cash movement before CGT])", cumulative),
            ]
            for column, (formula, value) in enumerate(formulas, start=11):
                cash.write_formula(row_index, column, f"={formula}", formats["money"], value)

            yearly_dividends[month_start.year] += facts.gross_dividends
            yearly_dividend_tax[month_start.year] += dividend_tax
            row_index += 1

        _check(cumulative, saved["final_cash"] + saved["total_cgt"], f"{key} cash before CGT")
        _check(total_costs, saved["transaction_costs"], f"{key} trade costs")
        _check(total_dividend_tax, saved["total_dividend_tax"], f"{key} dividend tax")
        _check(total_gross, saved["total_gross_dividends"], f"{key} gross dividends")
        _check(total_deposits, saved["contributions"], f"{key} contributions")

        case_metrics[key] = {
            "cash_before_cgt": (_share_total("Cash movement before CGT", key), cumulative),
            "costs": (_share_total("Total trade costs", key), total_costs),
            "dividend_tax": (_share_total("Total dividend tax", key), total_dividend_tax),
            "annual_dividends": {
                year: (_share_total("Gross dividends", key, year), total)
                for year, total in yearly_dividends.items()
            },
            "annual_dividend_taxes": {
                year: (_share_total("Total dividend tax", key, year), total)
                for year, total in yearly_dividend_tax.items()
            },
        }

    cash.add_table(4, 0, row_index - 1, len(headers) - 1, {
        "name": "ShareCash",
        "style": "Table Style Light 9",
        "columns": [{"header": header, "header_format": formats["header"]} for header in headers],
    })
    return case_metrics
