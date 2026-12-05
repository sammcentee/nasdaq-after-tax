"""Rebuild the accumulating ETF from its reference NAV and the deposit schedule."""

import csv
import json
from bisect import bisect_left
from calendar import monthrange
from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from math import isclose


RATE = 0.38
CASH = "'ETF Cash'!"
RATE_NAME = "FundTaxRate"
CASH_HEADER = 7
LOTS_HEADER = 5
CASH_COLUMNS = (
    "Event date", "USD NAV", "USD per EUR", "FX date", "EUR NAV", "Contribution",
    "Deemed tax", "Deposit used for tax", "Tax to fund", "FIFO sale proceeds",
    "Tax on FIFO sales", "Unfunded tax", "Invested cash", "Units bought",
    "Final proceeds", "Tax on final sale", "Final cash",
)
LOT_COLUMNS = (
    "Event date", "Acquired", "Cost per unit", "EUR NAV", "Opening units",
    "Opening credit per unit", "Anniversary (1 = yes)", "Deemed tax",
    "Credit per unit", "Sale tax per unit", "Tax still to fund", "FIFO units sold",
    "FIFO gross proceeds", "FIFO sale tax", "Tax left after sale", "Closing units",
    "Final proceeds", "Final sale tax",
)


@dataclass
class Lot:
    acquired: date
    buy_row: int
    basis: float
    units: float
    credit: float = 0.0
    previous_row: int | None = None


def _read_nav(results):
    source = (
        results.parents[1] / "benchmark" / "issuer"
        / "cndx_nav_eur_2010-09-30_to_2026-09-30.csv"
    )
    with source.open(newline="") as stream:
        rows = {
            date.fromisoformat(record["date"]): (
                float(record["nav_usd"]),
                float(record["usd_per_eur"]),
                date.fromisoformat(record["fx_date"]),
            )
            for record in csv.DictReader(stream)
        }
    return {day: rows[day] for day in sorted(rows) if day.weekday() < 5}


def _anniversaries(nav_days, acquisition_days):
    final = nav_days[-1]
    schedule = defaultdict(set)
    for acquired in acquisition_days:
        for year in range(acquired.year + 8, final.year + 1, 8):
            month = acquired.month
            anniversary = date(year, month, min(acquired.day, monthrange(year, month)[1]))
            position = bisect_left(nav_days, anniversary)
            if position < len(nav_days) - 1:
                schedule[nav_days[position]].add(acquired)
    return schedule


def _format_sheet(sheet, formats, title, notes, header_row, widths):
    sheet.hide_gridlines(2)
    sheet.freeze_panes(header_row, 2)
    sheet.set_row(0, 29)
    last_col = len(widths) - 1
    sheet.merge_range(0, 0, 0, last_col, title, formats["title"])
    for row, note in enumerate(notes, start=1):
        sheet.merge_range(row, 0, row, last_col, note, formats["note"])
    sheet.set_row(header_row - 1, 28)
    for col, width in enumerate(widths):
        sheet.set_column(col, col, width)


def _add_table(sheet, formats, name, headers, header_row, last_row):
    sheet.add_table(header_row - 1, 0, last_row - 1, len(headers) - 1, {
        "name": name,
        "autofilter": False,
        "style": "Table Style Light 9",
        "columns": [{"header": header, "header_format": formats["header"]} for header in headers],
    })


def _bill_for_lot(lot, price):
    if lot.units <= 1e-12:
        return 0.0
    gain = max(0.0, price * lot.units - lot.basis * lot.units)
    return max(0.0, gain * RATE - lot.credit * lot.units)


def _write_lot(sheet, formats, lot, row, cash_row, day, price, bill, due, first, final):
    """Write one FIFO step and advance the lot's cached state."""
    is_anniversary, deemed_tax = bill
    credit = lot.credit + deemed_tax / lot.units if lot.units > 1e-12 else lot.credit
    unit_tax = max(0.0, price - lot.basis) * RATE - credit
    net_unit_price = price - unit_tax
    sold = min(lot.units, due / net_unit_price) if due > 1e-8 and lot.units > 1e-12 else 0.0
    gross = sold * price
    sale_tax = sold * unit_tax
    next_due = due - sold * net_unit_price
    closing = lot.units - sold

    previous = lot.previous_row
    buy_index = lot.buy_row - CASH_HEADER
    event_index = cash_row - CASH_HEADER
    opening_ref = f"P{previous}" if previous else f"INDEX(ETFCash[Units bought],{buy_index})"
    credit_ref = f"I{previous}" if previous else "0"
    due_ref = f"INDEX(ETFCash[Tax to fund],{event_index})" if first else f"O{row - 1}"

    sheet.write_datetime(row - 1, 0, day, formats["date"])
    sheet.write_datetime(row - 1, 1, lot.acquired, formats["date"])
    sheet.write_number(row - 1, 6, int(is_anniversary), formats["integer"])
    formulas = (
        (2, f"INDEX(ETFCash[EUR NAV],{buy_index})", lot.basis, "money"),
        (3, f"INDEX(ETFCash[EUR NAV],{event_index})", price, "money"),
        (4, opening_ref, lot.units, "number"),
        (5, credit_ref, lot.credit, "money"),
        (7, f"IF(AND(G{row},E{row}>1E-12),"
            f"MAX(0,MAX(0,D{row}*E{row}-C{row}*E{row})*{RATE_NAME}-F{row}*E{row}),0)",
         deemed_tax, "money"),
        (8, f"IF(E{row}>1E-12,F{row}+H{row}/E{row},F{row})", credit, "money"),
        (9, f"MAX(0,D{row}-C{row})*{RATE_NAME}-I{row}", unit_tax, "money"),
        (10, due_ref, due, "money"),
        (11, f"IF(OR(K{row}<=1E-8,E{row}<=1E-12),0,MIN(E{row},K{row}/(D{row}-J{row})))",
         sold, "number"),
        (12, f"L{row}*D{row}", gross, "money"),
        (13, f"L{row}*J{row}", sale_tax, "money"),
        (14, f"K{row}-L{row}*(D{row}-J{row})", next_due, "money"),
        (15, f"E{row}-L{row}", closing, "number"),
    )
    for col, formula, value, kind in formulas:
        sheet.write_formula(row - 1, col, f"={formula}", formats[kind], value)

    final_gross = final_tax = 0.0
    if final:
        final_gross = closing * price
        final_tax = max(0.0, final_gross - closing * lot.basis) * RATE - closing * credit
        sheet.write_formula(row - 1, 16, f"=P{row}*D{row}", formats["money"], final_gross)
        sheet.write_formula(
            row - 1, 17, f"=MAX(0,Q{row}-P{row}*C{row})*{RATE_NAME}-P{row}*I{row}",
            formats["money"], final_tax,
        )

    lot.units = closing
    lot.credit = credit
    lot.previous_row = row
    return next_due, gross, sale_tax, final_gross, final_tax


def _write_cash_day(
    sheet, formats, row, day, price_input, contribution, bill, lot_rows, cash_flows, final,
):
    usd_nav, fx_rate, fx_date = price_input
    contrib_ref, amount = contribution
    gross, sale_tax, due_left, final_gross, final_tax = cash_flows
    price = usd_nav / fx_rate
    used = min(amount, bill)
    invested = amount - used
    units = invested / price
    sheet.write_datetime(row - 1, 0, day, formats["input_date"])
    sheet.write_number(row - 1, 1, usd_nav, formats["input_number"])
    sheet.write_number(row - 1, 2, fx_rate, formats["input_number"])
    sheet.write_datetime(row - 1, 3, fx_date, formats["input_date"])
    formulas = [
        (4, "ETFCash[[#This Row],[USD NAV]]/ETFCash[[#This Row],[USD per EUR]]", price, "money"),
        (5, contrib_ref, amount, "money"),
        (6, lot_rows["H"], bill, "money"),
        (7, f"MIN(F{row},G{row})", used, "money"),
        (8, f"G{row}-H{row}", bill - used, "money"),
        (9, lot_rows["M"], gross, "money"),
        (10, lot_rows["N"], sale_tax, "money"),
        (11, f"I{row}-J{row}+K{row}", due_left, "money"),
        (12, f"F{row}-H{row}", invested, "money"),
        (13, f"M{row}/E{row}", units, "number"),
    ]
    if final:
        formulas.extend((
            (14, lot_rows["Q"], final_gross, "money"),
            (15, lot_rows["R"], final_tax, "money"),
            (16, f"O{row}-P{row}", final_gross - final_tax, "money"),
        ))
    for col, formula, value, kind in formulas:
        sheet.write_formula(row - 1, col, f"={formula}", formats[kind], value)
    return invested, units


def write_etf(workbook, results, formats, contributions):
    """Write the cash and lot calculations. Return links and cached totals."""
    prices = _read_nav(results)
    nav_days = list(prices)
    acquisition_days = {date.fromisoformat(day): value for day, value in contributions.items()}
    final_day = nav_days[-1]
    anniversaries = _anniversaries(nav_days, acquisition_days)
    event_days = sorted(set(acquisition_days) | set(anniversaries) | {final_day})

    cash = workbook.add_worksheet("ETF Cash")
    lot_sheet = workbook.add_worksheet("ETF Lots")
    _format_sheet(
        cash, formats, "ETF cash and tax",
        (
            "EUR NAV uses the issuer’s USD NAV and ECB rates. NAV includes fund expenses and fund-level taxes.",
            "A same-day contribution pays deemed tax first. FIFO sales fund the balance and include tax on those sales.",
            "Final liquidation replaces any same-day anniversary. Keep cash events in date order.",
        ),
        CASH_HEADER,
        (14, 14, 14, 14, 14, 15, 15, 19, 15, 17, 18, 15, 15, 15, 17, 17, 17),
    )
    cash.write_string(4, 0, "Fund tax rate", formats["text"])
    cash.write_formula(4, 1, f"={RATE_NAME}", formats["percent"], RATE)
    _format_sheet(
        lot_sheet, formats, "ETF lots and FIFO sales",
        (
            "For each tax date, rows list prior purchases in acquisition order. The first available weekday NAV sets the anniversary price.",
            "Each unit retains its original cost and prior deemed-disposal tax credit. Keep the dates and lots in row order.",
        ),
        LOTS_HEADER,
        (14, 14, 16, 14, 16, 20, 20, 16, 16, 17, 17, 17, 20, 16, 19, 16, 16, 16),
    )
    lots = []
    lot_row = LOTS_HEADER + 1
    total_contrib = total_dd = total_funding_tax = total_invested = 0.0
    for cash_row, day in enumerate(event_days, start=CASH_HEADER + 1):
        price_input = prices[day]
        price = price_input[0] / price_input[1]
        contribution = acquisition_days.get(day, ("0", 0.0))
        final = day == final_day
        due_acquisitions = anniversaries.get(day, set())
        bills = {
            lot.acquired: _bill_for_lot(lot, price)
            for lot in lots if lot.acquired in due_acquisitions
        }
        bill = sum(bills.values())
        due = max(0.0, bill - contribution[1])
        gross = sale_tax = final_gross = final_tax = 0.0
        lot_sums = dict.fromkeys("HMNQR", "0")
        if due_acquisitions or final:
            first = lot_row
            for lot in lots:
                due, proceeds, tax, gross_on_final, tax_on_final = _write_lot(
                    lot_sheet, formats, lot, lot_row, cash_row, day, price,
                    (lot.acquired in bills, bills.get(lot.acquired, 0.0)),
                    due, lot_row == first, final,
                )
                gross += proceeds
                sale_tax += tax
                final_gross += gross_on_final
                final_tax += tax_on_final
                lot_row += 1
            if due > 1e-6:
                raise ValueError(f"Insufficient ETF assets to fund tax on {day}")
            begin, end = first - LOTS_HEADER, lot_row - LOTS_HEADER - 1
            lot_sums = {}
            for col in "HMNQR":
                values = f"ETFLotSteps[{LOT_COLUMNS[ord(col) - ord('A')]}]"
                lot_sums[col] = f"SUM(INDEX({values},{begin}):INDEX({values},{end}))"
        invested, units = _write_cash_day(
            cash, formats, cash_row, day, price_input, contribution, bill,
            lot_sums, (gross, sale_tax, due, final_gross, final_tax), final,
        )
        if day in acquisition_days:
            lots.append(Lot(day, cash_row, price, units))
        total_contrib += contribution[1]
        total_dd += bill
        total_funding_tax += sale_tax
        total_invested += invested

    _add_table(cash, formats, "ETFCash", CASH_COLUMNS, CASH_HEADER, cash_row)
    _add_table(lot_sheet, formats, "ETFLotSteps", LOT_COLUMNS, LOTS_HEADER, lot_row - 1)
    total_row = cash_row + 2
    final_cash = final_gross - final_tax
    total_tax = total_dd + total_funding_tax + final_tax
    cash.write_string(total_row - 1, 0, "Study totals", formats["header"])
    for col, value in (
        (5, total_contrib), (6, total_dd), (10, total_funding_tax), (12, total_invested),
    ):
        cash.write_formula(
            total_row - 1, col, f"=SUM(ETFCash[{CASH_COLUMNS[col]}])",
            formats["money"], value,
        )
    cash.write_string(total_row, 0, "Total ETF tax", formats["header"])
    cash.write_formula(
        total_row, 1, f"=G{total_row}+K{total_row}+P{cash_row}", formats["money"], total_tax,
    )
    expected = json.loads((results / "etf" / "summary.json").read_text())
    calculated = {
        "contribution_count": len(acquisition_days),
        "contributions": total_contrib,
        "deemed_disposal_tax": total_dd,
        "funding_sales_tax": total_funding_tax,
        "final_value_before_final_tax": final_gross,
        "final_tax": final_tax,
        "final_cash": final_cash,
        "total_tax": total_tax,
    }
    for key, value in calculated.items():
        if not isclose(value, expected[key], abs_tol=1e-6, rel_tol=0.0):
            raise ValueError(f"ETF {key} differs from the saved model: {value} vs {expected[key]}")
    return {
        "final_cash": (f"{CASH}Q{cash_row}", final_cash),
        "tax": (f"{CASH}B{total_row + 1}", total_tax),
        "contributions": (f"{CASH}F{total_row}", total_contrib),
        "deemed_disposal_tax": (f"{CASH}G{total_row}", total_dd),
        "funding_sales_tax": (f"{CASH}K{total_row}", total_funding_tax),
        "final_tax": (f"{CASH}P{cash_row}", final_tax),
    }
