"""Build the standalone Excel companion from the repository's saved study."""

import csv
import json
import math
from datetime import date, datetime
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from tempfile import TemporaryDirectory

import xlsxwriter

from etf import write_etf
from stock import write_stock
from stock_tax import write_stock_tax


HERE = Path(__file__).resolve().parent
RESULTS = HERE.parent / "historical" / "results" / "latest"
OUTPUT = HERE / "Nasdaq After Tax.xlsx"
HEADLINES = {
    "etf": "Hold the accumulating ETF",
    "baseline": "Hold direct shares and keep former index stocks",
    "monthly_tlh": "Monthly tax-loss checks",
    "monthly_hybrid": "Monthly tax-loss checks and December gains, former stocks first",
    "weekly_annual": "Weekly tax-loss checks and December gains in current stocks",
}
MONEY = '"€"#,##0.00;[Red]("€"#,##0.00);"€"0.00'


def read_csv(path):
    with path.open(encoding="utf-8", newline="") as source:
        return list(csv.DictReader(source))


def verify(label, value, saved):
    if not math.isclose(value, float(saved), rel_tol=0, abs_tol=0.005):
        raise ValueError(f"{label}: Excel cache {value} differs from study {saved}")


def make_formats(workbook):
    styles = {
        "title": {"font_size": 23, "bold": True},
        "note": {"font_color": "#515154"},
        "header": {"bold": True, "bg_color": "#F2F2F5", "bottom": 1,
                   "bottom_color": "#D2D2D7", "text_wrap": True},
        "money": {"num_format": MONEY},
        "number": {"num_format": "#,##0.0000"},
        "date": {"num_format": "yyyy-mm-dd"},
        "percent": {"num_format": "0.00%"},
        "input_money": {"num_format": MONEY, "font_color": "#0054A6"},
        "input_number": {"num_format": "0.0000", "font_color": "#0054A6"},
        "input_date": {"num_format": "yyyy-mm-dd", "font_color": "#0054A6"},
        "integer": {"num_format": "0"},
        "text": {},
        "difference": {"bg_color": "#FFE5E5", "font_color": "#9B1717"},
    }
    return {
        name: workbook.add_format({"font_name": "Aptos", "valign": "vcenter", **style})
        for name, style in styles.items()
    }


def prepare_sheet(sheet, formats, title, notes, widths, tab_color):
    sheet.hide_gridlines(2)
    sheet.set_tab_color(tab_color)
    sheet.set_row(0, 40)
    sheet.write(0, 0, title, formats["title"])
    for row, note in enumerate(notes, 1):
        sheet.write(row, 0, note, formats["note"])
    for col, width in enumerate(widths):
        sheet.set_column(col, col, width)
    sheet.freeze_panes(7, 1)


def write_headers(sheet, formats, headers):
    sheet.set_row(6, 32)
    sheet.write_row(6, 0, headers, formats["header"])


def write_contributions(sheet, formats):
    schedule = read_csv(RESULTS / "contribution_schedule.csv")
    cpi = {row["reference_month"]: row for row in read_csv(
        RESULTS.parent.parent / "inflation" / "irish_cpi.csv"
    )}
    months = list(dict.fromkeys(row["reference_month"] for row in schedule))
    cpi_rows = {month: i + 8 for i, month in enumerate(months)}
    initial = Decimal(schedule[0]["initial_contribution_eur"])
    base = Decimal(cpi[months[0]]["cpi_index"])
    headers = ["Payment date", "CPI review", "CPI month", "Publication date", "CPI index",
               "Contribution", "", "August CPI month", "Publication date", "CPI index"]
    prepare_sheet(sheet, formats, "Monthly contributions", [
        "The September review uses the August Irish CPI published before the payment date.",
        "Source inputs appear in blue. The archived CSO figures are in historical/inflation/irish_cpi.csv.",
    ], [33, 17, 15, 17, 12, 17, 4, 17, 17, 12], "#0071E3")
    sheet.write(4, 0, "Initial monthly contribution", formats["header"])
    sheet.write_number(4, 1, float(initial), formats["input_money"])
    write_headers(sheet, formats, headers)

    refs = {}
    for i, payment in enumerate(schedule):
        row, month = i + 7, payment["reference_month"]
        number, cpi_row = row + 1, cpi_rows[month]
        observation = cpi[month]
        published = date.fromisoformat(observation["cpi_published_date"])
        review = date.fromisoformat(payment["review_date"])
        if published >= review:
            raise ValueError(f"CPI for {month} was published after the review cutoff")
        index = Decimal(observation["cpi_index"])
        amount = float((initial * index / base).quantize(Decimal("0.01"), ROUND_HALF_UP))
        verify(payment["date"], amount, payment["contribution_eur"])
        if payment["date"] in refs:
            raise ValueError(f"Duplicate contribution date {payment['date']}")
        refs[payment["date"]] = (f"Contributions!F{number}", amount)
        sheet.write_datetime(row, 0, date.fromisoformat(payment["date"]), formats["input_date"])
        sheet.write_datetime(row, 1, review, formats["input_date"])
        sheet.write_formula(row, 2, f"=H{cpi_row}", formats["text"], month)
        serial = (published - date(1899, 12, 30)).days
        sheet.write_formula(row, 3, f"=I{cpi_row}", formats["date"], serial)
        sheet.write_formula(row, 4, f"=J{cpi_row}", formats["number"], float(index))
        sheet.write_formula(row, 5, f"=ROUND($B$5*E{number}/$J$8,2)", formats["money"], amount)
        if i < len(months):
            source = cpi[months[i]]
            sheet.write(row, 7, months[i], formats["text"])
            sheet.write_datetime(row, 8, date.fromisoformat(source["cpi_published_date"]), formats["input_date"])
            sheet.write_number(row, 9, float(source["cpi_index"]), formats["input_number"])

    total_row = 7 + len(refs)
    total = sum(value for _, value in refs.values())
    sheet.write(total_row, 0, "Total contributions", formats["header"])
    sheet.write_formula(total_row, 5, f"=SUM(F8:F{total_row})", formats["money"], total)
    return refs, (f"Contributions!F{total_row + 1}", total)


def write_summary(workbook, sheet, formats, etf, stock, tax, contributions):
    headers = ["Strategy", "Final cash", "Total tax", "Trade costs", "vs. direct baseline",
               "Saved final cash", "Replay difference", "Case", "CGT or fund tax", "Dividend tax"]
    prepare_sheet(sheet, formats, "Nasdaq After Tax", [
        "30 September 2010 to 30 September 2026  ·  Final cash in euros after modeled taxes and costs",
        "Excel recalculates contributions, ETF cash and tax, and stock cash and tax from recorded stock trades and lot matches.",
        "The share tabs audit the saved trades. Run the Python model again to test changes to stock policies or funding.",
    ], [73, 18, 18, 15, 19, 18, 17, 26, 18, 17], "#1D1D1F")
    sheet.write(4, 0, "Total contributed per case", formats["header"])
    sheet.write_formula(4, 1, f"={contributions[0]}", formats["money"], contributions[1])
    write_headers(sheet, formats, headers)
    policies = json.loads((RESULTS / "policy_definitions.json").read_text(encoding="utf-8"))
    labels = HEADLINES | {item["key"]: item["label"].replace("; ", ", ")
                          for item in policies if item["key"] not in HEADLINES}
    snapshots = {case: json.loads((RESULTS / "ledgers" / f"{case}_summary.json").read_text(encoding="utf-8"))
                 for case in stock}
    snapshots["etf"] = json.loads((RESULTS / "etf" / "summary.json").read_text(encoding="utf-8"))
    baseline = stock["baseline"]["cash_before_cgt"][1] - tax["baseline"]["cgt"][1]
    lookup = {}

    for i, (case, label) in enumerate(labels.items()):
        row = i + 7
        if case not in HEADLINES:
            if i == len(HEADLINES):
                sheet.write(row + 1, 0, "Additional stock cases", formats["header"])
            row += 2
        number = row + 1
        if case == "etf":
            final, total_tax, costs = etf["final_cash"], etf["tax"], ("0", 0)
            investment_tax, dividend_tax = total_tax, ("0", 0)
        else:
            before_cgt, costs, dividend_tax = (stock[case][field] for field in
                                               ("cash_before_cgt", "costs", "dividend_tax"))
            investment_tax = tax[case]["cgt"]
            final = (f"{before_cgt[0]}-{investment_tax[0]}", before_cgt[1] - investment_tax[1])
            total_tax = (f"{investment_tax[0]}+{dividend_tax[0]}", investment_tax[1] + dividend_tax[1])
        saved = snapshots[case]
        for field, value in [("final_cash", final[1]), ("total_tax", total_tax[1]), ("transaction_costs", costs[1])]:
            verify(f"{case} {field}", value, saved.get(field, 0))
        verify(f"{case} contributions", contributions[1], saved["contributions"])
        sheet.write(row, 0, label, formats["text"])
        for col, (reference, value) in enumerate((final, total_tax, costs), 1):
            sheet.write_formula(row, col, f"={reference}", formats["money"], value)
        sheet.write_formula(row, 4, f"=B{number}-$B$9", formats["money"], final[1] - baseline)
        sheet.write_number(row, 5, saved["final_cash"], formats["input_money"])
        sheet.write_formula(row, 6, f"=ROUND(B{number}-F{number},2)", formats["money"], 0)
        sheet.write(row, 7, case, formats["text"])
        sheet.write_formula(row, 8, f"={investment_tax[0]}", formats["money"], investment_tax[1])
        sheet.write_formula(row, 9, f"={dividend_tax[0]}", formats["money"], dividend_tax[1])
        lookup[case] = {"cash": (f"Summary!B{number}", final[1]),
                        "costs": (f"Summary!D{number}", costs[1])}

    sheet.conditional_format(7, 6, row, 6, {"type": "cell", "criteria": "!=", "value": 0,
                                           "format": formats["difference"]})
    chart = workbook.add_chart({"type": "bar"})
    chart.add_series({"categories": "=Summary!$A$8:$A$12", "categories_data": list(HEADLINES.values()),
                      "values": "=Summary!$B$8:$B$12", "values_data": [lookup[key]["cash"][1] for key in HEADLINES],
                      "fill": {"color": "#0071E3"}, "border": {"none": True}, "gap": 65})
    chart.set_title({"name": "Final cash after liquidation"})
    chart.set_legend({"none": True})
    chart.set_x_axis({"min": 0, "num_format": '"€"0.0,,"m"'})
    chart.set_y_axis({"reverse": True})
    chart.set_size({"width": 950, "height": 295})
    sheet.insert_chart(row + 3, 0, chart, {"description": "Final cash for the five headline strategies"})
    return lookup


def write_comparisons(sheet, formats, summaries, tax):
    headers = ["Rule", "Comparison", "Control", "Variant", "Final cash change", "CGT reduction",
               "Value of extra exemption used", "Extra trade costs"]
    prepare_sheet(sheet, formats, "Matched comparisons", [
        "Each pair changes one rule in the Python replay. A positive CGT reduction means the variant pays less CGT.",
        "Final cash can change with holdings, prices, taxes and costs. The exemption column shows its modeled CGT value.",
    ], [27, 49, 26, 23, 18, 18, 22, 18], "#0071E3")
    write_headers(sheet, formats, headers)
    matched = read_csv(RESULTS / "marginal_effects.csv")
    diagnostics = read_csv(RESULTS / "underperformers.csv")
    effects = {}
    for row, pair in enumerate(matched + diagnostics, 7):
        if row == 7 + len(matched):
            sheet.write(row, 0, "Additional comparisons", formats["header"])
        is_matched = row < 7 + len(matched)
        if not is_matched:
            row += 1
        control = pair["control"] if is_matched else pair["comparator"]
        variant = pair["variant"] if is_matched else pair["key"]
        label = pair["feature"] if is_matched else "Strategy variant"
        detail = pair["context"] if is_matched else pair["label"]
        sheet.write_row(row, 0, [label, detail.replace("; ", ", "), control, variant], formats["text"])
        calculations = [
            (summaries[variant]["cash"], summaries[control]["cash"],
             "after_tax_gain_eur" if is_matched else "difference_vs_comparator_eur"),
            (tax[control]["cgt"], tax[variant]["cgt"], "cgt_reduction_eur"),
            (tax[variant]["exemption_shelter"], tax[control]["exemption_shelter"],
             "additional_nominal_exemption_shelter_eur"),
            (summaries[variant]["costs"], summaries[control]["costs"],
             "additional_cost_eur" if is_matched else "additional_transaction_cost_eur"),
        ]
        for col, (left, right, field) in enumerate(calculations, 4):
            value = left[1] - right[1]
            verify(f"{control} to {variant} {field}", value, pair[field])
            sheet.write_formula(row, col, f"={left[0]}-{right[0]}", formats["money"], value)
            if col == 4:
                effects[control, variant] = (f"E{row + 1}", value)

    row += 2
    sheet.write(row, 0, "Rule interactions", formats["header"])
    sheet.write(row, 4, "Interaction in final cash", formats["header"])
    interactions = read_csv(RESULTS / "interactions.csv")
    pairs = [("annual_only", "weekly_annual", "weekly_tlh"),
             ("hybrid_only", "monthly_hybrid", "monthly_tlh")]
    for row, (source, (gains, both, losses)) in enumerate(zip(interactions, pairs, strict=True), row + 1):
        with_gains, without_gains = effects[gains, both], effects["exits", losses]
        value = with_gains[1] - without_gains[1]
        verify(source["context"], value, source["interaction_eur"])
        sheet.write(row, 1, source["context"], formats["text"])
        sheet.write_formula(row, 4, f"={with_gains[0]}-{without_gains[0]}", formats["money"], value)


def main():
    with TemporaryDirectory(prefix="excel-build-", dir=HERE) as temporary:
        candidate = Path(temporary) / OUTPUT.name
        with xlsxwriter.Workbook(candidate, {
            "constant_memory": True, "strings_to_urls": False, "strings_to_formulas": False,
        }) as workbook:
            workbook.set_properties({"title": "Nasdaq After Tax", "created": datetime(2026, 10, 4)})
            summary = workbook.add_worksheet("Summary")
            schedule = workbook.add_worksheet("Contributions")
            comparisons = workbook.add_worksheet("Matched comparisons")
            formats = make_formats(workbook)
            payments, total = write_contributions(schedule, formats)
            etf = write_etf(workbook, RESULTS, formats, payments)
            stock = write_stock(workbook, RESULTS, formats, payments)
            tax = write_stock_tax(workbook, RESULTS, formats, stock)
            summaries = write_summary(workbook, summary, formats, etf, stock, tax, total)
            write_comparisons(comparisons, formats, summaries, tax)
        candidate.replace(OUTPUT)
    print(OUTPUT)


if __name__ == "__main__":
    main()
