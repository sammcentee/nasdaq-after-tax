"""Recalculate realized stock gains and annual capital gains tax in Excel."""

import csv
import gzip
import json
from datetime import date
from math import isclose


def _check(actual, expected, label):
    if not isclose(actual, float(expected), rel_tol=0, abs_tol=0.00002):
        raise ValueError(f"{label}: calculated {actual}, saved {expected}")


def _write_disposals(workbook, ledgers, stock_cases, formats):
    sheet = workbook.add_worksheet("Stock Disposals")
    sheet.hide_gridlines(2)
    sheet.freeze_panes(4, 2)
    sheet.set_column("A:A", 24)
    sheet.set_column("B:B", 13)
    sheet.set_column("C:E", 22)
    sheet.set_column("F:F", 10)
    sheet.set_column("G:L", 17)
    sheet.write("A1", "Stock disposals", formats["title"])
    sheet.write("A2", "Each row uses the recorded proceeds and basis of one matched lot or contingent payment.", formats["note"])
    sheet.write("A3", "Matched proceeds include trade fees. The separate fee column applies to contingent payments.", formats["note"])
    sheet.set_row(3, 29)
    sheet.write_row("A4", (
        "Case", "Date", "Event", "Reason", "Security", "Lot ID", "Proceeds",
        "Separate fee", "Matched basis", "Realized result", "Gain", "Loss",
    ), formats["header"])

    annual_disposals = {}
    row_index = 4
    for case in stock_cases:
        by_year = {}
        with gzip.open(ledgers / f"{case}_transactions.csv.gz", "rt", newline="", encoding="utf-8") as source:
            for record in csv.DictReader(source):
                event = record["event"]
                if event == "lot_disposal":
                    proceeds = float(record["net_proceeds_eur"])
                    fee = 0.0
                    basis = float(record["basis_eur"])
                elif event == "contingent_payment":
                    proceeds = float(record["gross_proceeds_eur"])
                    fee = float(record["fees_eur"])
                    basis = 0.0
                else:
                    continue

                day = date.fromisoformat(record["date"])
                pnl = proceeds - fee - basis
                gain, loss = max(0.0, pnl), max(0.0, -pnl)
                _check(pnl, record["realized_gain_eur"], f"{case} {day} disposal")

                row = row_index + 1
                year = by_year.setdefault(day.year, {"gain": 0.0, "loss": 0.0})
                year["gain"] += gain
                year["loss"] += loss

                sheet.write_string(row_index, 0, case, formats["text"])
                sheet.write_datetime(row_index, 1, day, formats["date"])
                sheet.write_row(row_index, 2, (event, record["reason"], record["security_id"]), formats["text"])
                if record["lot_id"]:
                    sheet.write_number(row_index, 5, int(float(record["lot_id"])), formats["integer"])
                sheet.write_row(row_index, 6, (proceeds, fee, basis), formats["input_money"])
                sheet.write_formula(row_index, 9, f"=G{row}-H{row}-I{row}", formats["money"], pnl)
                sheet.write_formula(row_index, 10, f"=MAX(0,J{row})", formats["money"], gain)
                sheet.write_formula(row_index, 11, f"=MAX(0,-J{row})", formats["money"], loss)
                row_index += 1

        annual_disposals[case] = by_year

    sheet.autofilter(3, 0, row_index - 1, 11)
    return annual_disposals, row_index


def write_stock_tax(workbook, results, formats, stock_refs):
    """Use recorded lot matches to rebuild each scenario's annual CGT payments."""
    ledgers = results / "ledgers"
    disposals, last_disposal_row = _write_disposals(workbook, ledgers, stock_refs, formats)
    ranges = {col: f"'Stock Disposals'!${col}$5:${col}${last_disposal_row}" for col in "ABKL"}

    sheet = workbook.add_worksheet("Stock CGT")
    sheet.hide_gridlines(2)
    sheet.set_column("A:A", 24)
    sheet.set_column("B:C", 15)
    sheet.set_column("D:P", 16)
    sheet.write("A1", "Stock capital gains tax", formats["title"])
    sheet.write("A2", "Losses offset gains before the annual exemption. Only unused losses carry forward.", formats["note"])
    sheet.write("A3", "Recorded repurchase blocks implement the model's treatment of replacement losses.", formats["note"])
    sheet.write("A4", "Edit the first year's rate or exemption for each case to recalculate CGT on its recorded trades.", formats["note"])
    sheet.write("A5", "Keep tax rows in date order so each year can use the balance from the previous year.", formats["note"])
    header_index = 5
    sheet.set_row(header_index, 29)
    sheet.write_row(header_index, 0, (
        "Case", "Tax year", "Payment date", "Realized gains", "Current losses", "Loss carried in",
        "Losses used", "Loss carried out", "CGT rate", "Annual exemption", "Exemption used",
        "Taxable gain", "CGT paid", "Gross dividends", "Dividend tax", "Total tax",
    ), formats["header"])
    sheet.freeze_panes(header_index + 1, 2)
    row_index = header_index + 1

    refs = {}
    for case, stock_case in stock_refs.items():
        with (ledgers / f"{case}_summary.json").open(encoding="utf-8") as source:
            summary = json.load(source)
        rate = summary["configuration"]["cgt_rate"]
        exemption = summary["configuration"]["cgt_exemption"]
        first = row_index + 1
        carry = total_tax = total_exemption = 0.0

        with (ledgers / f"{case}_yearly_tax.csv").open(newline="", encoding="utf-8") as source:
            for record in csv.DictReader(source):
                year = int(record["year"])
                row = row_index + 1
                matched = disposals[case].get(year)
                gains = matched["gain"] if matched else 0.0
                losses = matched["loss"] if matched else 0.0
                available_losses = losses + carry
                used_losses = min(gains, available_losses)
                carry_next = available_losses - used_losses
                exemption_used = min(exemption, gains - used_losses)
                taxable = gains - used_losses - exemption_used
                due = taxable * rate
                dividend_ref, dividends = stock_case["annual_dividends"][year]
                dividend_tax_ref, dividend_tax = stock_case["annual_dividend_taxes"][year]

                for field, amount in (
                    ("gains_eur", gains), ("losses_eur", losses), ("brought_forward_loss_eur", carry),
                    ("losses_used", used_losses), ("loss_carry_forward", carry_next),
                    ("exemption_used", exemption_used), ("taxable_gain", taxable), ("tax_due", due),
                    ("gross_dividends_eur", dividends), ("dividend_tax_eur", dividend_tax),
                ):
                    _check(amount, record[field], f"{case} {year} {field}")

                sheet.write_string(row_index, 0, case, formats["text"])
                sheet.write_number(row_index, 1, year, formats["integer"])
                sheet.write_datetime(row_index, 2, date.fromisoformat(record["settled_on"]), formats["date"])
                criteria = (f'{ranges["A"]},A{row},{ranges["B"]},">="&DATE(B{row},1,1),'
                            f'{ranges["B"]},"<"&DATE(B{row}+1,1,1)')
                sheet.write_formula(row_index, 3, f'=SUMIFS({ranges["K"]},{criteria})', formats["money"], gains)
                sheet.write_formula(row_index, 4, f'=SUMIFS({ranges["L"]},{criteria})', formats["money"], losses)
                if row == first:
                    sheet.write_number(row_index, 5, 0, formats["money"])
                    sheet.write_number(row_index, 8, rate, formats["percent"])
                    sheet.write_number(row_index, 9, exemption, formats["input_money"])
                else:
                    sheet.write_formula(row_index, 5, f"=H{row - 1}", formats["money"], carry)
                    sheet.write_formula(row_index, 8, f"=$I${first}", formats["percent"], rate)
                    sheet.write_formula(row_index, 9, f"=$J${first}", formats["money"], exemption)
                for col, formula, value, style in (
                    (6, f"=MIN(D{row},E{row}+F{row})", used_losses, "money"),
                    (7, f"=E{row}+F{row}-G{row}", carry_next, "money"),
                    (10, f"=MIN(J{row},D{row}-G{row})", exemption_used, "money"),
                    (11, f"=D{row}-G{row}-K{row}", taxable, "money"),
                    (12, f"=L{row}*I{row}", due, "money"),
                    (13, f"={dividend_ref}", dividends, "money"),
                    (14, f"={dividend_tax_ref}", dividend_tax, "money"),
                    (15, f"=M{row}+O{row}", due + dividend_tax, "money"),
                ):
                    sheet.write_formula(row_index, col, formula, formats[style], value)

                carry = carry_next
                total_tax += due
                total_exemption += exemption_used
                row_index += 1

        _check(total_tax, summary["total_cgt"], f"{case} total CGT")
        _check(due, summary["final_tax"], f"{case} final CGT")
        exemption_ref = f"SUM('Stock CGT'!K{first}:K{row_index})"
        refs[case] = {
            "cgt": (f"SUM('Stock CGT'!M{first}:M{row_index})", total_tax),
            "exemption_used": (exemption_ref, total_exemption),
            "exemption_shelter": (f"{exemption_ref}*'Stock CGT'!$I${first}", total_exemption * rate),
        }

    return refs
