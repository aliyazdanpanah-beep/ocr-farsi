"""XLSX text must keep every character of every cell (reported in discussion #10).

The row line used to be built with ``" | ".join(row).rstrip(" |")``, which also removed spaces and
pipes belonging to the last real cell: "A|" became "A" and a cell made of "||" vanished from the text,
while the JSON table (``meta.table.grid``) still had them.
"""

import json

import pytest

from helpers import FA_LONG, make_xlsx
from parsextract.app import run_process
from parsextract.extractors.xlsx import XlsxExtractor, _row_text
from parsextract.output.schemas import validate_output_dict


@pytest.mark.parametrize(
    ("cells", "expected"),
    [
        (["الف", "A|", ""], "الف | A|"),  # a pipe that belongs to the cell survives
        (["x", "||", ""], "x | ||"),  # a cell made only of pipes does not disappear
        (["x", "||"], "x | ||"),
        (["x", "||", "y"], "x | || | y"),
        (["a", "b ", ""], "a | b "),  # trailing space of a cell is kept
        (["a", "", "c"], "a |  | c"),  # an empty middle cell keeps its place
        (["a", "", ""], "a"),  # empty cells at the end are dropped
        (["صفر", "0", ""], "صفر | 0"),  # zero is data
        (["x", "| |", "|"], "x | | | | |"),  # last cell is a lone pipe
        (["a", " ", ""], "a"),  # a cell with nothing but spaces carries nothing
        (["", "b"], " | b"),  # empty leading cell keeps its place
        (["", ""], ""),
        ([], ""),
    ],
)
def test_row_text_drops_only_empty_trailing_cells(cells, expected):
    assert _row_text(cells) == expected


REPORTED_ROWS = [
    ["الف", "A|", None],
    ["x", "||", None],
    ["x", "||", "y"],
    ["a", "b ", None],
    ["a", None, "c"],
    ["a", None, None],
    ["صفر", 0, None],
    ["x", "| |", "|"],
    ["متن فارسی", "ب", "ج"],
    ["1", "2", "3"],
    ["end", "ok|", "|"],
]
EXPECTED_LINES = [
    "الف | A|",
    "x | ||",
    "x | || | y",
    "a | b ",
    "a |  | c",
    "a",
    "صفر | 0",
    "x | | | | |",
    "متن فارسی | ب | ج",
    "1 | 2 | 3",
    "end | ok| | |",
]


def test_the_reported_workbook_keeps_every_character(project, info_for, ctx):
    path = make_xlsx(project / "data" / "t.xlsx", {"S": REPORTED_ROWS})
    page = XlsxExtractor().extract(info_for(path), ctx).pages[0]
    assert page.text.split("\n") == EXPECTED_LINES


def test_the_text_agrees_with_the_json_table(project, info_for, ctx):
    path = make_xlsx(project / "data" / "t.xlsx", {"S": REPORTED_ROWS})
    page = XlsxExtractor().extract(info_for(path), ctx).pages[0]
    grid = page.meta["table"]["grid"]
    lines = page.text.split("\n")
    assert len(lines) == len(grid) == 11
    for line, row in zip(lines, grid):
        filled = [cell for cell in row if cell.strip()]
        assert all(cell in line for cell in filled)  # nothing the table has is missing from the text
        assert line.endswith(filled[-1])  # and the last real cell is complete, not trimmed
    assert grid[0] == ["الف", "A|", ""] and grid[1] == ["x", "||", ""]  # the table itself is unchanged


def test_ordinary_sheets_read_exactly_as_before(project, info_for, ctx):
    path = make_xlsx(project / "data" / "a.xlsx", {"فروش": [["محصول", "تعداد"], ["کتاب", 5], [None, None]]})
    assert XlsxExtractor().extract(info_for(path), ctx).pages[0].text == "محصول | تعداد\nکتاب | 5"


def test_text_raw_in_the_output_file_keeps_the_pipes(project, config):
    rows = [[FA_LONG, "A|", None], ["x", "||", None], ["پایان", "ok ", None]]
    make_xlsx(project / "data" / "t.xlsx", {"S": rows})
    config.ocr.providers = []
    summary, _ = run_process(config)
    assert (summary.success, summary.failed) == (1, 0)
    data = json.loads((config.output_path / "t.json").read_text(encoding="utf-8"))
    validate_output_dict(data)
    raw = data["content"]["pages"][0]["text_raw"].split("\n")
    assert raw[0].endswith("| A|") and raw[1] == "x | ||" and raw[2] == "پایان | ok "
