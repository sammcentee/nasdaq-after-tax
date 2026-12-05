"""Verify the workbook against the historical study, with optional Calc recalculation."""

import argparse
import csv
from datetime import date
import json
import math
import os
from pathlib import Path
import posixpath
import re
import subprocess
import tempfile
from typing import NamedTuple
from xml.etree import ElementTree as ET
from xml.sax.saxutils import escape
from zipfile import ZIP_DEFLATED, ZipFile


ROOT = Path(__file__).resolve().parents[1]
RESULTS = ROOT / "historical" / "results" / "latest"
WORKBOOK = ROOT / "excel" / "Nasdaq After Tax.xlsx"
SPREADSHEET = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
DOCUMENT_RELATIONSHIPS = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
EPOCH = date(1899, 12, 30)
HEADLINE_CASES = ("etf", "baseline", "monthly_tlh", "monthly_hybrid", "weekly_annual")
OUTPUT_SHEETS = {"Summary", "Parameters", "Outcomes", "Contributions", "Matched comparisons", "Stock CGT", "ETF Cash"}
PARAMETER_CELLS = {
    "InitialContribution": "B6", "IndexContributions": "B7", "FundTaxRate": "B8", "ShareCGTRate": "B9",
    "AnnualCGTExemption": "B10", "ShareFXFee": "B11", "ShareHalfSpread": "B12", "DividendIncomeTax": "B13",
    "DividendUSC": "B14", "DividendPRSI": "B15", "DividendWithholding": "B16", "BaseCPI": "B18",
}
SUMMARY_COLUMNS = {"B8": "B", "B9": "K", "B10": "C", "B11": "D", "B12": "E", "B13": "F",
                   "B14": "G", "B15": "I", "B16": "J"}
FORMULA_CACHE = re.compile(rb"(<f(?:\s[^>]*)?>[^<]*</f>)<v>[^<]*</v>")
EXTERNAL_REFERENCE = re.compile(r"\[[^\[\]]+\](?:[A-Za-z0-9._]+!|[A-Za-z0-9 ._()-]+'!)")
TABLE_REFERENCE = re.compile(r"\b([A-Za-z_][A-Za-z0-9_]*)\[")
SUMIFS = re.compile(r"\bSUMIFS\s*\(", re.IGNORECASE)


class Cell(NamedTuple):
    value: str | float
    formula: bool


def require(condition, message):
    if not condition:
        raise ValueError(message)


def worksheet_paths(archive):
    relationships = ET.fromstring(archive.read("xl/_rels/workbook.xml.rels"))
    targets = {
        rel.get("Id"): posixpath.normpath(posixpath.join("xl", rel.get("Target"))).lstrip("/")
        for rel in relationships
        if rel.get("Type").endswith("/worksheet")
    }
    workbook = ET.fromstring(archive.read("xl/workbook.xml"))
    return {
        sheet.get("name"): targets[sheet.get(DOCUMENT_RELATIONSHIPS + "id")]
        for sheet in workbook.iter(SPREADSHEET + "sheet")
    }


def all_text(element):
    return "".join(part.text or "" for part in element.iter(SPREADSHEET + "t"))


def workbook_names(archive):
    workbook = ET.fromstring(archive.read("xl/workbook.xml"))
    return {entry.get("name"): entry.text for entry in workbook.iter(SPREADSHEET + "definedName")
            if entry.get("localSheetId") is None}


def named_cell(reference):
    sheet, address = reference.lstrip("=").rsplit("!", 1)
    return sheet.strip("'"), address.replace("$", "")


def check_structure(path, table_references):
    cases = {item["key"] for item in json_result("ledgers/all_summaries.json")}
    disposal_tables = {f"Disposals_{case}" for case in cases}
    source_tables = {"ContributionSchedule", "CpiObservations", "ShareCash", "ETFCash", "ETFLotSteps"} | disposal_tables
    with ZipFile(path) as archive:
        names = workbook_names(archive)
        for name, address in PARAMETER_CELLS.items():
            require(name in names and named_cell(names[name]) == ("Parameters", address),
                    f"Named input {name} must refer to Parameters!{address}")
        require("SelectedOutcome" in names and named_cell(names["SelectedOutcome"]) == ("Summary", "B5"),
                "SelectedOutcome must refer to Summary!B5")
        require(names.get("OutcomeOptions", "").lstrip("=") == "CaseOutcomes[Strategy]",
                "OutcomeOptions must use the strategy list in CaseOutcomes")
        workbook = ET.fromstring(archive.read("xl/workbook.xml"))
        states = {sheet.get("name"): sheet.get("state") for sheet in workbook.iter(SPREADSHEET + "sheet")}
        require(states.get("Outcomes") in {"hidden", "veryHidden"}, "Outcomes must be hidden behind Summary")
        summary = ET.fromstring(archive.read(worksheet_paths(archive)["Summary"]))
        dropdowns = {entry.get("sqref"): entry.findtext(SPREADSHEET + "formula1", "").lstrip("=")
                     for entry in summary.iter(SPREADSHEET + "dataValidation") if entry.get("type") == "list"}
        require(dropdowns.get("B5") == "OutcomeOptions", "Summary!B5 must list the named outcomes")

        tables = {table.get("name"): table.get("ref") for table in (
            ET.fromstring(archive.read(member)) for member in archive.namelist()
            if re.fullmatch(r"xl/tables/table\d+\.xml", member)
        )}
        required_tables = source_tables | {"CaseOutcomes", "AnnualTax"}
        require(required_tables <= tables.keys(), f"Missing Excel tables: {sorted(required_tables - tables.keys())}")
        require(tables["CaseOutcomes"] == "A7:L22", "CaseOutcomes must contain all 15 result rows")
        require(required_tables <= table_references,
                f"Missing structured references: {sorted(required_tables - table_references)}")


def read_workbook(path):
    """Scan all worksheets for errors and retain values for the cross-checks."""
    outputs = {}
    formula_count = 0
    table_references = set()
    with ZipFile(path) as archive:
        members = archive.namelist()
        require(len(members) == len(set(members)), "Duplicate XLSX archive members")
        require(archive.testzip() is None, "Damaged XLSX archive")
        for member in members:
            require(not member.startswith(("xl/externalLinks/", "xl/queryTables/"))
                    and member != "xl/connections.xml", f"External data source: {member}")
            if member.endswith(".rels"):
                for relation in ET.fromstring(archive.read(member)):
                    require(relation.get("TargetMode") != "External"
                            or relation.get("Type").endswith("/hyperlink"),
                            f"External workbook relationship: {relation.get('Target')}")
        strings = []
        if "xl/sharedStrings.xml" in members:
            root = ET.fromstring(archive.read("xl/sharedStrings.xml"))
            strings = [all_text(item) for item in root]
        for name, sheet_path in worksheet_paths(archive).items():
            saved = name in OUTPUT_SHEETS
            cells = {}
            with archive.open(sheet_path) as source:
                sheet = ET.iterparse(source, events=("start", "end"))
                table = None
                for event, element in sheet:
                    if event == "start" and element.tag == SPREADSHEET + "sheetData":
                        table = element
                    if event != "end" or element.tag != SPREADSHEET + "row":
                        continue
                    for cell in element:
                        address = cell.get("r")
                        kind = cell.get("t", "n")
                        value = cell.findtext(SPREADSHEET + "v")
                        formula = cell.find(SPREADSHEET + "f")
                        require(kind != "e", f"Formula error in {name}!{address}: {value}")
                        if formula is not None:
                            formula_count += 1
                            require(value not in (None, ""), f"Missing formula cache in {name}!{address}")
                            expression = formula.text or ""
                            require(not SUMIFS.search(expression), f"SUMIFS in {name}!{address}")
                            require(not EXTERNAL_REFERENCE.search(expression),
                                    f"External workbook reference in {name}!{address}")
                            if "[" in expression:
                                table_references.update(TABLE_REFERENCE.findall(expression))
                            if kind == "n":
                                require(math.isfinite(float(value)), f"Invalid number in {name}!{address}")
                        if saved and kind == "inlineStr":
                            cells[address] = Cell(all_text(cell), formula is not None)
                        elif saved and value is not None:
                            if kind == "s":
                                value = strings[int(value)]
                            elif kind == "n":
                                value = float(value)
                            cells[address] = Cell(value, formula is not None)
                    if table is not None:
                        table.remove(element)
            if saved:
                outputs[name] = cells
    return outputs, formula_count, table_references


def csv_rows(name):
    with (RESULTS / name).open(encoding="utf-8", newline="") as source:
        return list(csv.DictReader(source))


def json_result(name):
    return json.loads((RESULTS / name).read_text(encoding="utf-8"))


def check_cell(cells, address, expected, *, formula=False):
    cell = cells.get(address)
    require(cell is not None, f"Missing cell {address}")
    if isinstance(expected, (float, int)):
        require(isinstance(cell.value, (float, int))
                and math.isclose(cell.value, expected, rel_tol=0, abs_tol=0.00005),
                f"{address}: expected {expected}, found {cell.value}")
    else:
        require(cell.value == expected, f"{address}: expected {expected!r}, found {cell.value!r}")
    require(not formula or cell.formula, f"{address} must contain a formula")


def check_outcomes(cells):
    stock = {entry["key"]: entry for entry in json_result("ledgers/all_summaries.json")}
    etf = json_result("etf/summary.json")
    expected = {"etf": dict(etf, transaction_costs=0.0), **stock}
    check_cell(cells, "B5", stock["baseline"]["contributions"], formula=True)
    for row, key in enumerate(HEADLINE_CASES, 8):
        check_cell(cells, f"H{row}", key)
    observed = [cell.value for address, cell in cells.items() if address.startswith("H")
                and cell.value in expected]
    require(len(observed) == len(expected) and set(observed) == set(expected),
            "Outcome case IDs differ from the study")
    baseline = stock["baseline"]["final_cash"]
    for address, cell in cells.items():
        if not address.startswith("H") or cell.value not in expected:
            continue
        row = address[1:]
        case = expected[cell.value]
        for col, value in zip("BCDEF", (case["final_cash"], case["total_tax"],
                                      case["transaction_costs"], case["final_cash"] - baseline,
                                      case["final_cash"])):
            check_cell(cells, col + row, value, formula=col != "F")
        check_cell(cells, "G" + row, 0.0, formula=True)
        check_cell(cells, "I" + row, case.get("total_cgt", case["total_tax"]), formula=True)
        check_cell(cells, "J" + row, case.get("total_dividend_tax", 0.0), formula=True)
        check_cell(cells, "K" + row, case["contributions"], formula=True)
        check_cell(cells, "L" + row, case.get("nominal_cgt_sheltered_by_exemption_eur", 0.0), formula=True)
    return len(expected)


def check_summary(cells, outcomes, selection):
    check_cell(cells, "B5", selection)
    rows = [address[1:] for address, cell in outcomes.items() if address.startswith("A") and cell.value == selection]
    require(len(rows) == 1, f"Expected one case named {selection!r}")
    for cell, column in SUMMARY_COLUMNS.items():
        check_cell(cells, cell, outcomes[column + rows[0]].value, formula=True)


def check_parameters(cells):
    config = json_result("ledgers/baseline_summary.json")["configuration"]
    schedule = csv_rows("contribution_schedule.csv")
    defaults = [float(schedule[0]["initial_contribution_eur"]), "Yes", 0.38, config["cgt_rate"],
                config["cgt_exemption"], config["fx_fee"], config["half_spread"], config["dividend_income_tax"],
                config["dividend_usc"], config["dividend_prsi"], config["foreign_dividend_withholding"],
                float(schedule[0]["base_cpi_index"])]
    for (name, address), value in zip(PARAMETER_CELLS.items(), defaults, strict=True):
        check_cell(cells, address, value, formula=name == "BaseCPI")


def check_contributions(cells):
    schedule = csv_rows("contribution_schedule.csv")
    for row, entry in enumerate(schedule, 8):
        for col, key in (("A", "date"), ("B", "review_date"), ("D", "cpi_published_date")):
            expected_date = date.fromisoformat(entry[key])
            check_cell(cells, f"{col}{row}", (expected_date - EPOCH).days, formula=col == "D")
        check_cell(cells, f"C{row}", entry["reference_month"])
        check_cell(cells, f"E{row}", float(entry["cpi_index"]), formula=True)
        check_cell(cells, f"F{row}", float(entry["contribution_eur"]), formula=True)
        check_cell(cells, f"G{row}", float(entry["contribution_eur"]))
    total = math.fsum(float(entry["contribution_eur"]) for entry in schedule)
    for column in "FG":
        check_cell(cells, f"{column}{len(schedule) + 8}", total, formula=True)
    return len(schedule)


def check_comparisons(cells):
    comparisons = csv_rows("marginal_effects.csv")
    for row, entry in enumerate(comparisons, 8):
        for col, key in zip("CD", ("control", "variant")):
            check_cell(cells, f"{col}{row}", entry[key])
        for col, key in zip("EFGH", ("after_tax_gain_eur", "cgt_reduction_eur",
                                     "additional_nominal_exemption_shelter_eur", "additional_cost_eur")):
            check_cell(cells, f"{col}{row}", float(entry[key]), formula=True)
    diagnostics = csv_rows("underperformers.csv")
    for row, entry in enumerate(diagnostics, len(comparisons) + 9):
        for col, key in zip("CD", ("comparator", "key")):
            check_cell(cells, f"{col}{row}", entry[key])
        for col, key in zip("EFGH", ("difference_vs_comparator_eur", "cgt_reduction_eur",
                                     "additional_nominal_exemption_shelter_eur",
                                     "additional_transaction_cost_eur")):
            check_cell(cells, f"{col}{row}", float(entry[key]), formula=True)
    interactions = csv_rows("interactions.csv")
    for entry in interactions:
        rows = [address[1:] for address, cell in cells.items()
                if address.startswith("B") and cell.value == entry["context"]]
        require(len(rows) == 1, f"Missing or duplicate interaction: {entry['context']}")
        check_cell(cells, "E" + rows[0], float(entry["interaction_eur"]), formula=True)
    return len(comparisons) + len(diagnostics), len(interactions)


def check_stock_tax(cells):
    rows = {
        (cells["A" + address[1:]].value, int(cell.value)): address[1:]
        for address, cell in cells.items()
        if address.startswith("B") and isinstance(cell.value, (float, int)) and cell.value >= 2010
    }
    tax = csv_rows("annual_tax_and_exemptions.csv")
    require(len(rows) == len(tax), "Annual CGT row count differs from the study")
    for entry in tax:
        row = rows[entry["strategy"], int(entry["year"])]
        payment_date = date.fromisoformat(entry["settled_on"])
        check_cell(cells, "C" + row, (payment_date - EPOCH).days)
        for col, field in (
            ("D", "gains_eur"), ("E", "losses_eur"), ("F", "brought_forward_loss_eur"),
            ("G", "losses_used"), ("H", "loss_carry_forward"), ("K", "exemption_used"),
            ("L", "taxable_gain"), ("M", "tax_due"),
            ("N", "gross_dividends_eur"), ("O", "dividend_tax_eur"),
        ):
            check_cell(cells, col + row, float(entry[field]), formula=col not in "DEF")
        check_cell(cells, "P" + row, float(entry["tax_due"]) + float(entry["dividend_tax_eur"]), formula=True)
    return len(tax)


def check_etf(cells):
    expected = json_result("etf/summary.json")
    rows = {
        address[1:]: cell.value
        for address, cell in cells.items()
        if address.startswith("A") and isinstance(cell.value, (int, float))
    }
    final_row = max(rows, key=rows.get)
    for col, key in zip("OPQ", ("final_value_before_final_tax", "final_tax", "final_cash")):
        check_cell(cells, col + final_row, expected[key], formula=True)
    for col, key in zip("FGK", ("contributions", "deemed_disposal_tax", "funding_sales_tax")):
        amount = math.fsum(cells[col + row].value for row in rows)
        require(math.isclose(amount, expected[key], rel_tol=0, abs_tol=0.00005),
                f"ETF Cash: expected {key} {expected[key]}, found {amount}")
    for row in rows:
        check_cell(cells, "L" + row, 0.0, formula=True)


def check(path, *, structure=True):
    sheets, formulas, table_references = read_workbook(path)
    if structure:
        check_structure(path, table_references)
    cases = check_outcomes(sheets["Outcomes"])
    check_summary(sheets["Summary"], sheets["Outcomes"], "Hold the accumulating ETF")
    check_parameters(sheets["Parameters"])
    contributions = check_contributions(sheets["Contributions"])
    comparisons, interactions = check_comparisons(sheets["Matched comparisons"])
    tax_years = check_stock_tax(sheets["Stock CGT"])
    check_etf(sheets["ETF Cash"])
    print(f"{path.name}: {cases} cases, {contributions} contributions, {comparisons} comparisons, "
          f"{interactions} interactions, {tax_years} stock tax years and the ETF funding flows "
          f"checked across {formulas:,} formula cells", flush=True)


def replace_input(content, address, value):
    pattern = rb'<c r="' + address.encode() + rb'"(?: [^>]*)?>.*?</c>'

    def replacement(match):
        start = re.sub(rb' t="[^"]*"', b"", match[0].split(b">", 1)[0])
        if isinstance(value, str):
            text = escape(value).encode()
            return start + b' t="inlineStr"><is><t>' + text + b"</t></is></c>"
        return start + b"><v>" + str(value).encode() + b"</v></c>"

    replaced, count = re.subn(pattern, replacement, content, count=1, flags=re.DOTALL)
    require(count == 1, f"Could not change test input {address}")
    return replaced


def calc_copy(original, soffice, directory, changes=None):
    """Force an independent calculation by removing the saved formula values first."""
    workbook = directory / "Recalculated.xlsx"
    output = directory / "output"
    output.mkdir()
    with ZipFile(original) as source, ZipFile(workbook, "w", ZIP_DEFLATED) as target:
        sheet_paths = worksheet_paths(source)
        sheets = set(sheet_paths.values())
        edits = {}
        names = workbook_names(source)
        for name, value in (changes or {}).items():
            sheet, address = named_cell(names[name])
            edits.setdefault(sheet_paths[sheet], {})[address] = value
        for name in source.namelist():
            content = source.read(name)
            if name in sheets:
                content = FORMULA_CACHE.sub(rb"\1<v></v>", content)
            for address, value in edits.get(name, {}).items():
                content = replace_input(content, address, value)
            target.writestr(name, content)

    env = os.environ.copy()
    env.pop("DISPLAY", None)
    env.pop("WAYLAND_DISPLAY", None)
    env["SAL_USE_VCLPLUGIN"] = "svp"
    args = [soffice, f"-env:UserInstallation={(directory / 'profile').as_uri()}",
            "--headless", "--convert-to", "xlsx:Calc MS Excel 2007 XML",
            "--outdir", output, workbook]
    result = subprocess.run(args, env=env, capture_output=True, text=True, timeout=300)
    recalculated = output / workbook.name
    require(result.returncode == 0 and recalculated.is_file(),
            f"LibreOffice conversion failed: {result.stdout}\n{result.stderr}")
    return recalculated


def check_scenario(path, soffice, directory):
    selection = "Hold direct shares and keep former index stocks"
    monthly = 1100.0
    share_rate = 0.20
    changes = {"SelectedOutcome": selection, "InitialContribution": monthly, "IndexContributions": "No",
               "FundTaxRate": 0, "ShareCGTRate": share_rate, "AnnualCGTExemption": 0}
    scenario = calc_copy(path, soffice, directory, changes)
    sheets, _, _ = read_workbook(scenario)
    outcomes = sheets["Outcomes"]
    schedule = csv_rows("contribution_schedule.csv")
    nav_path = RESULTS.parents[1] / "benchmark" / "issuer" / "cndx_nav_eur_2010-09-30_to_2026-09-30.csv"
    with nav_path.open(encoding="utf-8", newline="") as source:
        nav = {row["date"]: float(row["nav_eur"]) for row in csv.DictReader(source)}
    etf_value = math.fsum(monthly / nav[row["date"]] for row in schedule) * nav[max(nav)]
    check_cell(outcomes, "B8", etf_value, formula=True)
    check_cell(outcomes, "C8", 0.0, formula=True)
    check_cell(outcomes, "K8", monthly * len(schedule), formula=True)

    annual_gains = {}
    for row in csv_rows("annual_tax_and_exemptions.csv"):
        case = row["strategy"]
        before_exemption = float(row["taxable_gain"]) + float(row["exemption_used"])
        annual_gains[case] = annual_gains.get(case, 0) + before_exemption
    stock = {entry["key"]: entry for entry in json_result("ledgers/all_summaries.json")}
    for address, cell in outcomes.items():
        if not address.startswith("H") or cell.value not in stock:
            continue
        row = address[1:]
        case = stock[cell.value]
        cgt = annual_gains[cell.value] * share_rate
        check_cell(outcomes, "B" + row, case["final_cash"] + case["total_cgt"] - cgt, formula=True)
        check_cell(outcomes, "C" + row, case["total_dividend_tax"] + cgt, formula=True)
        check_cell(outcomes, "I" + row, cgt, formula=True)
        check_cell(outcomes, "K" + row, case["contributions"], formula=True)
    check_summary(sheets["Summary"], outcomes, selection)
    print("Scenario recalculation checked ETF funding, ETF and stock tax changes, and the selected outcome", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workbook", nargs="?", type=Path, default=WORKBOOK)
    parser.add_argument("--recalculate-with", metavar="SOFFICE",
                        help="Path to LibreOffice soffice for a headless recalculation check")
    parser.add_argument("--check-scenario", action="store_true", help="Also recalculate one edited scenario")
    options = parser.parse_args()
    if options.check_scenario and not options.recalculate_with:
        parser.error("--check-scenario requires --recalculate-with")
    check(options.workbook)
    if options.recalculate_with:
        with tempfile.TemporaryDirectory(prefix="nasdaq-after-tax-calc-") as directory:
            check(calc_copy(options.workbook, options.recalculate_with, Path(directory)), structure=False)
    if options.check_scenario:
        with tempfile.TemporaryDirectory(prefix="nasdaq-after-tax-scenario-") as directory:
            check_scenario(options.workbook, options.recalculate_with, Path(directory))


if __name__ == "__main__":
    main()
