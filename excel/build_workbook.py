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
        "input_money": {"num_format": MONEY},
        "input_number": {"num_format": "0.0000"},
        "input_date": {"num_format": "yyyy-mm-dd"},
        "editable_money": {"num_format": MONEY, "font_color": "#0054A6", "bg_color": "#EDF5FF"},
        "editable_rate": {"num_format": "0.00%", "font_color": "#0054A6", "bg_color": "#EDF5FF"},
        "choice": {"font_color": "#0054A6", "bg_color": "#EDF5FF", "bold": True},
        "result": {"num_format": MONEY, "font_size": 20, "bold": True},
        "cash_shortfall": {"num_format": '"Stock cash shortfall before CGT in "0" of the recorded months";"";""',
                           "font_color": "#9B1717", "bold": True},
        "integer": {"num_format": "0"},
        "text": {},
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


def add_table(sheet, formats, name, headers, last_row, first_col=0, header_row=6):
    sheet.set_row(header_row, 32)
    sheet.add_table(header_row, first_col, last_row, first_col + len(headers) - 1, {
        "name": name, "style": "Table Style Light 9",
        "columns": [{"header": header, "header_format": formats["header"]} for header in headers],
    })


def write_parameters(workbook, sheet, formats, initial, base_month, base):
    config = json.loads((RESULTS / "ledgers" / "baseline_summary.json").read_text(encoding="utf-8"))["configuration"]
    prepare_sheet(sheet, formats, "Parameters", [
        "Edit the blue cells. Select a strategy on Summary to see its results.",
        "ETF deposits and fund tax recalculate the ETF lots. Stock cases keep the original orders, deposits and lot matches.",
    ], [34, 18, 83], "#0071E3")
    sheet.freeze_panes(5, 0)
    sheet.write_row(4, 0, ["Assumption", "Value", "Effect"], formats["header"])
    settings = [
        ("ETF monthly contribution", "InitialContribution", float(initial), "editable_money",
         "Starting monthly deposit for the ETF."),
        ("Adjust ETF deposits for inflation", "IndexContributions", "Yes", "choice",
         "Use each August Irish CPI to adjust deposits from September."),
        ("ETF fund tax rate", "FundTaxRate", 0.38, "editable_rate",
         "Applies to eight-year deemed disposals and sales of ETF units."),
        ("Stock capital gains tax rate", "ShareCGTRate", config["cgt_rate"], "editable_rate",
         "Applies to taxable gains from the recorded stock trades."),
        ("Annual stock CGT exemption", "AnnualCGTExemption", config["cgt_exemption"], "editable_money",
         "Applies to stock cases that use the exemption."),
        ("Stock currency conversion fee", "ShareFXFee", config["fx_fee"], "editable_rate",
         "Changes stock cash costs. Tax still uses the recorded proceeds and cost bases."),
        ("Stock half spread", "ShareHalfSpread", config["half_spread"], "editable_rate",
         "Changes stock cash costs on each market trade."),
        ("Stock dividend income tax", "DividendIncomeTax", config["dividend_income_tax"], "editable_rate",
         "Applies to recorded gross dividends, with a credit for foreign withholding."),
        ("Stock dividend USC", "DividendUSC", config["dividend_usc"], "editable_rate",
         "Applies to recorded gross dividends."),
        ("Stock dividend PRSI", "DividendPRSI", config["dividend_prsi"], "editable_rate",
         "Applies to recorded gross dividends."),
        ("Foreign dividend withholding", "DividendWithholding", config["foreign_dividend_withholding"],
         "editable_rate", "Applies to recorded gross dividends."),
    ]
    for row, (label, name, value, style, note) in enumerate(settings, 5):
        workbook.define_name(name, f"=Parameters!$B${row + 1}")
        sheet.write_row(row, 0, [label, value, note], formats["text"])
        sheet.write(row, 1, value, formats[style])
        if style == "choice":
            validation = {"validate": "list", "source": ["Yes", "No"]}
        elif style == "editable_rate":
            validation = {"validate": "decimal", "criteria": "between", "minimum": 0, "maximum": 1}
        else:
            validation = {"validate": "decimal", "criteria": ">=", "value": 0}
        sheet.data_validation(row, 1, row, 1, validation | {"ignore_blank": False})
    workbook.define_name("BaseCPI", "=Parameters!$B$18")
    sheet.write(17, 0, f"Base Irish CPI ({base_month})", formats["text"])
    sheet.write_formula(17, 1, f'=INDEX(CpiObservations[CPI index],MATCH("{base_month}",CpiObservations[August CPI month],0))',
                        formats["number"], float(base))
    sheet.write(17, 2, "Source value from the archived CPI table.", formats["note"])


def write_contributions(sheet, cpi_sheet, formats):
    schedule = read_csv(RESULTS / "contribution_schedule.csv")
    cpi = {row["reference_month"]: row for row in read_csv(
        RESULTS.parent.parent / "inflation" / "irish_cpi.csv"
    )}
    months = list(dict.fromkeys(row["reference_month"] for row in schedule))
    initial = Decimal(schedule[0]["initial_contribution_eur"])
    base = Decimal(cpi[months[0]]["cpi_index"])
    headers = ["Payment date", "CPI review", "CPI month", "Publication date", "CPI index",
               "Contribution", "Study contribution"]
    prepare_sheet(sheet, formats, "Monthly contributions", [
        "The September review uses the August Irish CPI published before the payment date.",
        "The ETF uses the contribution in column F. Stock cases use the amounts in column G from the saved trades.",
        "See CPI data for the archived CSO figures.",
    ], [22, 17, 15, 17, 12, 17, 20], "#0071E3")
    add_table(sheet, formats, "ContributionSchedule", headers, len(schedule) + 6)
    prepare_sheet(cpi_sheet, formats, "Irish CPI data", [
        "Source figures from historical/inflation/irish_cpi.csv.",
    ], [22, 20, 14], "#0071E3")
    add_table(cpi_sheet, formats, "CpiObservations", ["August CPI month", "Publication date", "CPI index"],
              len(months) + 6)
    for row, month in enumerate(months, 7):
        source = cpi[month]
        cpi_sheet.write_string(row, 0, month, formats["text"])
        cpi_sheet.write_datetime(row, 1, date.fromisoformat(source["cpi_published_date"]), formats["input_date"])
        cpi_sheet.write_number(row, 2, float(source["cpi_index"]), formats["input_number"])

    refs, stock_refs = {}, {}
    for i, payment in enumerate(schedule):
        row, month = i + 7, payment["reference_month"]
        observation = cpi[month]
        published = date.fromisoformat(observation["cpi_published_date"])
        review = date.fromisoformat(payment["review_date"])
        if published >= review:
            raise ValueError(f"CPI for {month} was published after the review cutoff")
        index = Decimal(observation["cpi_index"])
        amount = float((initial * index / base).quantize(Decimal("0.01"), ROUND_HALF_UP))
        saved_amount = float(payment["contribution_eur"])
        verify(payment["date"], amount, saved_amount)
        if payment["date"] in refs:
            raise ValueError(f"Duplicate contribution date {payment['date']}")
        day = date.fromisoformat(payment["date"])
        find_payment = f"MATCH(DATE({day.year},{day.month},{day.day}),ContributionSchedule[Payment date],0)"
        refs[payment["date"]] = (f"INDEX(ContributionSchedule[Contribution],{find_payment})", amount)
        stock_refs[payment["date"]] = (f"INDEX(ContributionSchedule[Study contribution],{find_payment})", saved_amount)
        sheet.write_datetime(row, 0, day, formats["input_date"])
        sheet.write_datetime(row, 1, review, formats["input_date"])
        sheet.write_formula(row, 2, '=YEAR(ContributionSchedule[[#This Row],[CPI review]])&"-08"',
                            formats["text"], month)
        serial = (published - date(1899, 12, 30)).days
        find_cpi = "MATCH(ContributionSchedule[[#This Row],[CPI month]],CpiObservations[August CPI month],0)"
        sheet.write_formula(row, 3, f"=INDEX(CpiObservations[Publication date],{find_cpi})", formats["date"], serial)
        sheet.write_formula(row, 4, f"=INDEX(CpiObservations[CPI index],{find_cpi})", formats["number"], float(index))
        sheet.write_formula(row, 5, '=ROUND(InitialContribution*IF(IndexContributions="Yes",'
                            'ContributionSchedule[[#This Row],[CPI index]]/BaseCPI,1),2)', formats["money"], amount)
        sheet.write_number(row, 6, saved_amount, formats["input_money"])

    total_row = 7 + len(refs)
    total = sum(value for _, value in refs.values())
    sheet.write(total_row, 0, "Total contributions", formats["header"])
    saved_total = sum(value for _, value in stock_refs.values())
    etf_total = ("SUM(ContributionSchedule[Contribution])", total)
    stock_total = ("SUM(ContributionSchedule[Study contribution])", saved_total)
    sheet.write_formula(total_row, 5, f"={etf_total[0]}", formats["money"], total)
    sheet.write_formula(total_row, 6, f"={stock_total[0]}", formats["money"], saved_total)
    return refs, stock_refs, etf_total, stock_total, (initial, months[0], base)


def outcome_ref(column, case):
    return f"INDEX(CaseOutcomes[{column}],MATCH({case},CaseOutcomes[Case],0))"


def write_outcomes(sheet, formats, etf, stock, tax, etf_total, stock_total):
    headers = ["Strategy", "Final cash", "Total tax", "Trade costs", "vs. direct baseline",
               "Saved final cash", "Replay difference", "Case", "CGT or fund tax", "Dividend tax",
               "Total contributions", "Exemption value"]
    prepare_sheet(sheet, formats, "Outcomes", [], [73, 18, 18, 15, 19, 18, 17, 26, 18, 17, 18, 17], "#1D1D1F")
    sheet.write(4, 0, "Recorded stock contributions", formats["header"])
    sheet.write_formula(4, 1, f"={stock_total[0]}", formats["money"], stock_total[1])
    policies = json.loads((RESULTS / "policy_definitions.json").read_text(encoding="utf-8"))
    labels = HEADLINES | {item["key"]: item["label"].replace("; ", ", ")
                          for item in policies if item["key"] not in HEADLINES}
    add_table(sheet, formats, "CaseOutcomes", headers, len(labels) + 6)
    snapshots = {case: json.loads((RESULTS / "ledgers" / f"{case}_summary.json").read_text(encoding="utf-8"))
                 for case in stock}
    snapshots["etf"] = json.loads((RESULTS / "etf" / "summary.json").read_text(encoding="utf-8"))
    baseline = stock["baseline"]["cash_before_cgt"][1] - tax["baseline"]["cgt"][1]
    lookup = {}

    for row, (case, label) in enumerate(labels.items(), 7):
        contributions = etf_total if case == "etf" else stock_total
        if case == "etf":
            final, total_tax, costs = etf["final_cash"], etf["tax"], ("0", 0)
            investment_tax, dividend_tax, shelter = total_tax, ("0", 0), ("0", 0)
        else:
            before_cgt, costs, dividend_tax = (stock[case][field] for field in
                                               ("cash_before_cgt", "costs", "dividend_tax"))
            investment_tax = tax[case]["cgt"]
            shelter = tax[case]["exemption_shelter"]
            final = (f"{before_cgt[0]}-{investment_tax[0]}", before_cgt[1] - investment_tax[1])
            total_tax = (f"{investment_tax[0]}+{dividend_tax[0]}", investment_tax[1] + dividend_tax[1])
        saved = snapshots[case]
        for field, value in [("final_cash", final[1]), ("total_tax", total_tax[1]), ("transaction_costs", costs[1])]:
            verify(f"{case} {field}", value, saved.get(field, 0))
        verify(f"{case} contributions", contributions[1], saved["contributions"])
        sheet.write(row, 0, label, formats["text"])
        for col, (reference, value) in enumerate((final, total_tax, costs), 1):
            sheet.write_formula(row, col, f"={reference}", formats["money"], value)
        direct_baseline = outcome_ref("Final cash", '"baseline"')
        sheet.write_formula(row, 4, f"=CaseOutcomes[[#This Row],[Final cash]]-{direct_baseline}",
                            formats["money"], final[1] - baseline)
        sheet.write_number(row, 5, saved["final_cash"], formats["input_money"])
        sheet.write_formula(row, 6, "=ROUND(CaseOutcomes[[#This Row],[Final cash]]-"
                            "CaseOutcomes[[#This Row],[Saved final cash]],2)", formats["money"], 0)
        sheet.write(row, 7, case, formats["text"])
        for col, (reference, value) in enumerate((investment_tax, dividend_tax, contributions, shelter), 8):
            sheet.write_formula(row, col, f"={reference}", formats["money"], value)
        lookup[case] = {"Final cash": final[1], "Total tax": total_tax[1], "Trade costs": costs[1],
                        "vs. direct baseline": final[1] - baseline, "Saved final cash": saved["final_cash"],
                        "Replay difference": 0, "CGT or fund tax": investment_tax[1],
                        "Dividend tax": dividend_tax[1], "Total contributions": contributions[1],
                        "Exemption value": shelter[1]}
    sheet.hide()
    return lookup


def write_summary(workbook, sheet, formats, default):
    prepare_sheet(sheet, formats, "Nasdaq After Tax", [
        "Historical study · 30 September 2010 to 30 September 2026",
        "Select one strategy from the list. Use Parameters to change its assumptions.",
    ], [36, 76], "#1D1D1F")
    sheet.freeze_panes(5, 0)
    workbook.define_name("SelectedOutcome", "=Summary!$B$5")
    workbook.define_name("OutcomeOptions", "=CaseOutcomes[Strategy]")
    sheet.set_row(4, 28)
    sheet.write(4, 0, "Strategy", formats["header"])
    sheet.write(4, 1, HEADLINES["etf"], formats["choice"])
    sheet.data_validation("B5", {"validate": "list", "source": "=OutcomeOptions", "ignore_blank": False})

    metrics = [
        ("Final cash", "Final cash"), ("Total contributions", "Total contributions"),
        ("Total tax", "Total tax"), ("Trade costs", "Trade costs"),
        ("Difference from direct baseline", "vs. direct baseline"),
        ("Saved final cash", "Saved final cash"), ("Difference from saved outcome", "Replay difference"),
        ("Capital gains tax or fund tax", "CGT or fund tax"), ("Dividend tax", "Dividend tax"),
    ]
    selected_row = "MATCH(SelectedOutcome,OutcomeOptions,0)"
    for row, (label, column) in enumerate(metrics, 7):
        sheet.set_row(row, 34 if row == 7 else 22)
        sheet.write(row, 0, label, formats["header"] if row == 7 else formats["text"])
        value = f"INDEX(CaseOutcomes[{column}],{selected_row})"
        if column == "vs. direct baseline":
            changed = "SUMPRODUCT(--(ContributionSchedule[Contribution]<>ContributionSchedule[Study contribution]))>0"
            value = f'=IF(AND(INDEX(CaseOutcomes[Case],{selected_row})="etf",{changed}),"Different funding",{value})'
        sheet.write_formula(row, 1, value if value.startswith("=") else f"={value}",
                            formats["result"] if row == 7 else formats["money"], default[column])
    sheet.write(17, 0, "The direct baseline keeps the recorded funding and trades.", formats["note"])
    selected_case = f"INDEX(CaseOutcomes[Case],{selected_row})"
    sheet.write_formula(18, 1, f"=SUMPRODUCT(--(ShareCash[Case]={selected_case}),"
                        "--(ShareCash[Cash to date before CGT]<-0.005))", formats["cash_shortfall"], 0)


def write_comparisons(sheet, formats, summaries):
    headers = ["Rule", "Comparison", "Control", "Variant", "Final cash change", "CGT reduction",
               "Value of extra exemption used", "Extra trade costs"]
    prepare_sheet(sheet, formats, "Matched comparisons", [
        "Each pair uses two Python replays with one rule changed. The replays supply the trades for each case.",
        "Parameter edits use those same trades. A positive CGT reduction means the variant pays less CGT.",
        "Final cash can change with holdings, prices, taxes and costs. The exemption column shows its modeled CGT value.",
    ], [27, 49, 26, 23, 18, 18, 22, 18], "#0071E3")
    matched = read_csv(RESULTS / "marginal_effects.csv")
    diagnostics = read_csv(RESULTS / "underperformers.csv")
    add_table(sheet, formats, "MatchedCases", headers, 6 + len(matched))
    add_table(sheet, formats, "AdditionalCases", headers, 7 + len(matched) + len(diagnostics),
              header_row=7 + len(matched))
    for row, pair in enumerate(matched + diagnostics, 7):
        is_matched = row < 7 + len(matched)
        if not is_matched:
            row += 1
        table = "MatchedCases" if is_matched else "AdditionalCases"
        control = pair["control"] if is_matched else pair["comparator"]
        variant = pair["variant"] if is_matched else pair["key"]
        label = pair["feature"] if is_matched else "Strategy variant"
        detail = pair["context"] if is_matched else pair["label"]
        sheet.write_row(row, 0, [label, detail.replace("; ", ", "), control, variant], formats["text"])
        calculations = [
            ("Final cash", "after_tax_gain_eur" if is_matched else "difference_vs_comparator_eur", 1),
            ("CGT or fund tax", "cgt_reduction_eur", -1),
            ("Exemption value", "additional_nominal_exemption_shelter_eur", 1),
            ("Trade costs", "additional_cost_eur" if is_matched else "additional_transaction_cost_eur", 1),
        ]
        for col, (metric, field, sign) in enumerate(calculations, 4):
            value = sign * (summaries[variant][metric] - summaries[control][metric])
            verify(f"{control} to {variant} {field}", value, pair[field])
            variant_ref = outcome_ref(metric, f"{table}[[#This Row],[Variant]]")
            control_ref = outcome_ref(metric, f"{table}[[#This Row],[Control]]")
            left, right = (variant_ref, control_ref) if sign == 1 else (control_ref, variant_ref)
            sheet.write_formula(row, col, f"={left}-{right}", formats["money"], value)

    row += 2
    interactions = read_csv(RESULTS / "interactions.csv")
    add_table(sheet, formats, "RuleInteractions", ["Combined case", "Rule interaction", "Gains case", "Losses case",
                                                   "Interaction in final cash"], row + len(interactions), header_row=row)
    pairs = [("annual_only", "weekly_annual", "weekly_tlh"),
             ("hybrid_only", "monthly_hybrid", "monthly_tlh")]
    for row, (source, (gains, both, losses)) in enumerate(zip(interactions, pairs, strict=True), row + 1):
        value = sum(sign * summaries[case]["Final cash"]
                    for sign, case in ((1, both), (-1, gains), (-1, losses), (1, "exits")))
        verify(source["context"], value, source["interaction_eur"])
        sheet.write_row(row, 0, [both, source["context"], gains, losses], formats["text"])
        combined_ref, gains_ref, losses_ref = (
            outcome_ref("Final cash", f"RuleInteractions[[#This Row],[{column}]]")
            for column in ("Combined case", "Gains case", "Losses case")
        )
        exits_ref = outcome_ref("Final cash", '"exits"')
        sheet.write_formula(row, 4, f"={combined_ref}-{gains_ref}-{losses_ref}+{exits_ref}", formats["money"], value)


def main():
    with TemporaryDirectory(prefix="excel-build-", dir=HERE) as temporary:
        candidate = Path(temporary) / OUTPUT.name
        with xlsxwriter.Workbook(candidate, {
            "strings_to_urls": False, "strings_to_formulas": False,
        }) as workbook:
            workbook.set_properties({"title": "Nasdaq After Tax", "created": datetime(2026, 10, 4)})
            summary = workbook.add_worksheet("Summary")
            parameters = workbook.add_worksheet("Parameters")
            schedule = workbook.add_worksheet("Contributions")
            cpi_sheet = workbook.add_worksheet("CPI data")
            comparisons = workbook.add_worksheet("Matched comparisons")
            outcomes = workbook.add_worksheet("Outcomes")
            formats = make_formats(workbook)
            payments, stock_payments, etf_total, stock_total, cpi = write_contributions(schedule, cpi_sheet, formats)
            write_parameters(workbook, parameters, formats, *cpi)
            etf = write_etf(workbook, RESULTS, formats, payments)
            stock = write_stock(workbook, RESULTS, formats, stock_payments)
            tax = write_stock_tax(workbook, RESULTS, formats, stock)
            summaries = write_outcomes(outcomes, formats, etf, stock, tax, etf_total, stock_total)
            write_summary(workbook, summary, formats, summaries["etf"])
            write_comparisons(comparisons, formats, summaries)
        candidate.replace(OUTPUT)
    print(OUTPUT)


if __name__ == "__main__":
    main()
