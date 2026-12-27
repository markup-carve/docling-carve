"""Valid Docling content is normalized instead of being refused by the native writer."""

import pytest
from docling_core.types.doc import (
    ContentLayer,
    DocItemLabel,
    DoclingDocument,
    Formatting,
    TableCell,
    TableData,
)

from docling_carve import _native, export_docling


def cell(text, column, columns=1, header=False):
    return TableCell(
        text=text,
        start_row_offset_idx=0,
        end_row_offset_idx=1,
        start_col_offset_idx=column,
        end_col_offset_idx=column + columns,
        col_span=columns,
        column_header=header,
    )


def codes(result):
    return [entry["code"] for entry in result.diagnostics]


@pytest.mark.parametrize("text", [" A", "\tA ", "  A"])
def test_heading_and_caption_edges_follow_the_paragraph_rule(text):
    doc = DoclingDocument(name="edges")
    doc.add_heading(text)
    caption = doc.add_text(label=DocItemLabel.CAPTION, text=text)
    doc.add_code("x", caption=caption)
    result = export_docling(doc, strict=True)
    assert result.value == "= A\n\n```\nx\n```\n^ A\n"
    assert _native.to_carve(result.value) == result.value


def test_a_blank_caption_is_left_out():
    doc = DoclingDocument(name="blank caption")
    doc.add_code("x", caption=doc.add_text(label=DocItemLabel.CAPTION, text=" \t"))
    assert export_docling(doc, strict=True).value == "```\nx\n```\n"


def test_cell_edges_are_trimmed_beside_headers_and_spans():
    doc = DoclingDocument(name="cells")
    doc.add_table(
        data=TableData(num_rows=1, num_cols=2, table_cells=[cell(" abc", 0, 1, True), cell("x", 1)])
    )
    doc.add_table(data=TableData(num_rows=1, num_cols=2, table_cells=[cell(" abc\t", 0, 2)]))
    assert export_docling(doc, strict=True).value == "|= abc | x |\n\n| abc | < |\n"


@pytest.mark.parametrize("text", ["x\ny", "x\r\ny", "x\ry", "\nx\ny\n"])
def test_multiline_formulas_keep_their_lines(text):
    doc = DoclingDocument(name="math")
    doc.add_formula(text=text)
    assert export_docling(doc, strict=True).value == "$$`x\ny`\n"


def test_a_formula_with_only_edge_line_breaks_stays_a_math_block():
    doc = DoclingDocument(name="math")
    doc.add_formula(text="x\n")
    result = export_docling(doc, strict=True)
    assert result.ast["children"][0]["role"] == "math"


@pytest.mark.parametrize(
    "text, expected",
    [
        ("x\n\n  y", "$$`x\ny`\n"),
        ("x \\% % one\n::: y", "$$`x \\% ::: y`\n"),
    ],
)
def test_formula_lines_without_a_spelling_are_reported(text, expected):
    doc = DoclingDocument(name="math")
    doc.add_formula(text=text)
    result = export_docling(doc)
    assert result.value == expected
    assert codes(result) == ["formula-linebreaks-normalized"]


def test_a_formula_line_that_would_open_a_list_is_joined_inside_a_list_item():
    doc = DoclingDocument(name="math")
    doc.add_formula(text="x\n- y")
    doc.add_formula(text="x\n- y", parent=doc.add_list_item("z", parent=doc.add_list_group()))
    result = export_docling(doc)
    assert result.value.startswith("$$`x\n- y`\n")
    assert "$$`x - y`" in result.value
    assert codes(result) == ["formula-linebreaks-normalized"]


def test_empty_list_items_keep_their_position():
    doc = DoclingDocument(name="empty items")
    group = doc.add_list_group()
    for text in ("", "a", " "):
        doc.add_list_item(text, parent=group)
    result = export_docling(doc, strict=True)
    assert result.value == "- %%\n- a\n- %%\n"
    assert _native.to_html(result.value).count("<li>") == 3


def test_excluded_list_items_leave_no_list_behind():
    doc = DoclingDocument(name="excluded")
    outer = doc.add_list_group()
    kept = doc.add_list_item("kept", parent=outer)
    for parent in (None, kept):
        group = doc.add_list_group(parent=parent)
        doc.add_list_item("excluded", parent=group, content_layer=ContentLayer.INVISIBLE)
    result = export_docling(doc, strict=True)
    assert result.value == "- kept\n"
    assert {entry["ref"] for entry in result.provenance} == {outer.self_ref, kept.self_ref}


def test_a_list_starts_at_its_first_selected_item():
    doc = DoclingDocument(name="start")
    group = doc.add_list_group()
    doc.add_list_item(
        "excluded",
        parent=group,
        enumerated=True,
        marker="1.",
        content_layer=ContentLayer.INVISIBLE,
    )
    doc.add_list_item("kept", parent=group, enumerated=True, marker="2.")
    assert export_docling(doc, strict=True).ast["children"][0]["marker"]["start"] == 2


@pytest.mark.parametrize(
    "runs, expected, reported",
    [
        ([("a\n", False), (" b", False)], "a\nb\n", False),
        ([("a", False), (" \n", False), (" b", True)], "a\n*b*\n", False),
        ([("a\n", True), (" ", False), ("b", False)], "{*a\n*}b\n", False),
        ([("a\n", False), ("\nb", False)], "a b\n", True),
        ([("a \n", False), (" \n b", True)], "a *b*\n", True),
        ([("a\n", False), ("\n", True), ("\nb", False)], "a b\n", True),
    ],
)
def test_line_breaks_are_normalized_across_inline_runs(runs, expected, reported):
    doc = DoclingDocument(name="runs")
    group = doc.add_inline_group()
    for text, bold in runs:
        doc.add_text(
            label=DocItemLabel.TEXT,
            text=text,
            parent=group,
            formatting=Formatting(bold=True) if bold else None,
        )
    result = export_docling(doc)
    assert result.value == expected
    assert codes(result) == (["text-linebreaks-normalized"] if reported else [])


@pytest.mark.parametrize(
    "text, expected",
    [
        ("x\\ \ny", "$$`x\\ \ny`\n"),
        ("x\ny\\ \n", "$$`x\ny\\ `\n"),
        ("x % note\\\n  ", "$$`x % note\\`\n"),
    ],
)
def test_a_tex_control_space_survives_line_trimming(text, expected):
    doc = DoclingDocument(name="control space")
    doc.add_formula(text=text)
    assert export_docling(doc, strict=True).value == expected


def test_a_list_start_beyond_the_native_limit_is_reported():
    doc = DoclingDocument(name="limit")
    group = doc.add_list_group()
    doc.add_list_item("x", parent=group, enumerated=True, marker="1234567890.")
    result = export_docling(doc)
    assert result.value == ". x\n"
    assert codes(result) == ["list-numbering-normalized"]
