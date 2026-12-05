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
from zipfile import ZIP_DEFLATED, ZipFile


ROOT = Path(__file__).resolve().parents[1]
RESULTS = ROOT / "historical" / "results" / "latest"
WORKBOOK = ROOT / "excel" / "Nasdaq After Tax.xlsx"
SPREADSHEET = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
DOCUMENT_RELATIONSHIPS = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
EPOCH = date(1899, 12, 30)
HEADLINE_CASES = ("etf", "baseline", "monthly_tlh", "monthly_hybrid", "weekly_annual")
SUMMARY_SHEETS = {"Summary", "Contributions", "Matched comparisons", "Stock CGT", "ETF Cash"}
FORMULA_CACHE = re.compile(rb"(<f(?:\s[^>]*)?>[^<]*</f>)<v>[^<]*</v>")
EXTERNAL_REFERENCE = re.compile(r"\[[^]]+\][^!]*!")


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


def read_workbook(path):
    """Scan all worksheets for errors and retain values for the cross-checks."""
    outputs = {}
    formula_count = 0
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
            saved = name in SUMMARY_SHEETS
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
                            require(not EXTERNAL_REFERENCE.search(formula.text or ""),
                                    f"External workbook reference in {name}!{address}")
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
    return outputs, formula_count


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


def check_summary(cells):
    stock = {entry["key"]: entry for entry in json_result("ledgers/all_summaries.json")}
    etf = json_result("etf/summary.json")
    expected = {"etf": dict(etf, transaction_costs=0.0), **stock}
    check_cell(cells, "B5", etf["contributions"], formula=True)
    for row, key in enumerate(HEADLINE_CASES, 8):
        check_cell(cells, f"H{row}", key)
    observed = [cell.value for address, cell in cells.items() if address.startswith("H")
                and cell.value in expected]
    require(len(observed) == len(expected) and set(observed) == set(expected),
            "Summary case IDs differ from the study")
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
    return len(expected)


def check_contributions(cells):
    schedule = csv_rows("contribution_schedule.csv")
    for row, entry in enumerate(schedule, 8):
        for col, key in (("A", "date"), ("B", "review_date"), ("D", "cpi_published_date")):
            expected_date = date.fromisoformat(entry[key])
            check_cell(cells, f"{col}{row}", (expected_date - EPOCH).days, formula=col == "D")
        check_cell(cells, f"C{row}", entry["reference_month"], formula=True)
        check_cell(cells, f"E{row}", float(entry["cpi_index"]), formula=True)
        check_cell(cells, f"F{row}", float(entry["contribution_eur"]), formula=True)
    check_cell(cells, f"F{len(schedule) + 8}",
               math.fsum(float(entry["contribution_eur"]) for entry in schedule), formula=True)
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


def check(path):
    sheets, formulas = read_workbook(path)
    cases = check_summary(sheets["Summary"])
    contributions = check_contributions(sheets["Contributions"])
    comparisons, interactions = check_comparisons(sheets["Matched comparisons"])
    tax_years = check_stock_tax(sheets["Stock CGT"])
    check_etf(sheets["ETF Cash"])
    print(f"{path.name}: {cases} cases, {contributions} contributions, {comparisons} comparisons, "
          f"{interactions} interactions, {tax_years} stock tax years and the ETF funding flows "
          f"checked across {formulas:,} formula cells", flush=True)


def calc_copy(original, soffice, directory):
    """Force an independent calculation by removing the saved formula values first."""
    workbook = directory / "Recalculated.xlsx"
    output = directory / "output"
    output.mkdir()
    with ZipFile(original) as source, ZipFile(workbook, "w", ZIP_DEFLATED) as target:
        sheets = set(worksheet_paths(source).values())
        for name in source.namelist():
            content = source.read(name)
            if name in sheets:
                content = FORMULA_CACHE.sub(rb"\1<v></v>", content)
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


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workbook", nargs="?", type=Path, default=WORKBOOK)
    parser.add_argument("--recalculate-with", metavar="SOFFICE",
                        help="Path to LibreOffice soffice for a headless recalculation check")
    options = parser.parse_args()
    check(options.workbook)
    if options.recalculate_with:
        with tempfile.TemporaryDirectory(prefix="nasdaq-after-tax-calc-") as directory:
            check(calc_copy(options.workbook, options.recalculate_with, Path(directory)))


if __name__ == "__main__":
    main()
