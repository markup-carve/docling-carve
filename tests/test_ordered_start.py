import json

import pytest
from docling_core.types.doc import DoclingDocument

from docling_carve import _native, export_docling, export_json


@pytest.mark.parametrize("strict", [False, True])
@pytest.mark.parametrize("start", [1, 3])
def test_ordered_start_in_object_and_json_exports(start, strict):
    doc = DoclingDocument(name="Steps")
    group = doc.add_list_group()
    doc.add_list_item("Count", parent=group, enumerated=True, marker=f"{start}.")

    direct = export_docling(doc, strict=strict)
    converted = export_json(doc.export_to_dict(), strict=strict)
    for result in (direct, converted):
        marker = result.ast["children"][0]["marker"]
        assert result.total_diagnostics == 0
        if start == 1:
            assert "start" not in marker
            assert result.value == ". Count\n"
        else:
            assert marker["start"] == start


def test_nested_default_start_keeps_independent_numbering():
    doc = DoclingDocument(name="Steps")
    outer = doc.add_list_group()
    first = doc.add_list_item("Count", parent=outer, enumerated=True, marker="3.")
    inner = doc.add_list_group(parent=first)
    doc.add_list_item("One", parent=inner, enumerated=True, marker="1.")
    doc.add_list_item("Two", parent=inner, enumerated=True, marker="2.")
    doc.add_list_item("Continue", parent=outer, enumerated=True, marker="4.")

    result = export_docling(doc, strict=True)
    top = result.ast["children"][0]
    nested = top["children"][0]["children"][1]
    assert top["marker"]["start"] == 3
    assert nested["marker"] == {"kind": "ordered", "style": "1", "delimiter": "."}
    assert len(nested["children"]) == 2
    assert result.total_diagnostics == 0


@pytest.mark.parametrize(
    "markers, style, start",
    [
        (["iii.", "iv."], "i", 3),
        (["i.", "ii."], "i", 1),
        (["i."], "i", 1),
        (["v.", "vi."], "i", 5),
        (["ix)", "x)", "xi)"], "i", 9),
        (["IV.", "V."], "I", 4),
        (["(i)", "(ii)"], "i", 1),
        (["a.", "b."], "a", 1),
        (["c)", "d)"], "a", 3),
        (["h.", "i.", "j."], "a", 8),
        (["i.", "j."], "a", 9),
        (["v."], "a", 22),
        (["C.", "D."], "A", 3),
        (["(3)", "(4)"], "1", 3),
        (["v.", None, "vii."], "i", 5),
        (["0" * 5000 + "3."], "1", 3),
        (["\uff10" * 9 + "\uff13."], "1", 3),
        (["(999999999)", "(1000000000)"], "1", 999999999),
        (["999999999.", "1000000000."], "1", 999999999),
    ],
)
def test_numbering_style_and_start_are_kept(markers, style, start):
    doc = DoclingDocument(name="Steps")
    group = doc.add_list_group()
    for marker in markers:
        doc.add_list_item("Step", parent=group, enumerated=True, marker=marker)
    result = export_docling(doc, strict=True)
    marker = {"kind": "ordered", "style": style, "delimiter": "."}
    if start != 1:
        marker["start"] = start
    assert result.ast["children"][0]["marker"] == marker
    (parsed,) = json.loads(_native.parse_json(result.value))["children"]
    assert len(parsed["children"]) == len(markers)
    html = _native.to_html(result.value)
    assert ('type="%s"' % style in html) == (style != "1")
    assert ('start="%d"' % start in html) == (start != 1)


@pytest.mark.parametrize(
    "markers, reported",
    [
        (["1.1.", "1.2."], 2),
        (["aa."], 1),
        (["iiii."], 1),
        (["a.", "c."], 2),
        (["i.", "2."], 1),
        (["c.", "2."], 1),
        (["(3)", "(5)"], 2),
        (["", "-"], 0),
        ([None, None], 0),
        (["(i", "(ii"], 2),
        (["(" + "9" * 5000 + ")"], 1),
    ],
)
def test_numbering_that_changes_is_reported(markers, reported):
    doc = DoclingDocument(name="Steps")
    group = doc.add_list_group()
    for marker in markers:
        doc.add_list_item("Step", parent=group, enumerated=True, marker=marker)
    result = export_docling(doc)
    assert result.value == ". Step\n" * len(markers)
    assert [d["code"] for d in result.diagnostics] == ["list-numbering-normalized"] * reported


def test_a_line_end_after_a_marker_is_not_reported():
    doc = DoclingDocument(name="Steps")
    group = doc.add_list_group()
    for marker in ("3.\n", "4.\n"):
        doc.add_list_item("Step", parent=group, enumerated=True, marker=marker)
    assert export_docling(doc, strict=True).ast["children"][0]["marker"]["start"] == 3


def test_a_marker_with_too_many_digits_is_reported():
    doc = DoclingDocument(name="Digits")
    doc.add_list_item("Step", parent=doc.add_list_group(), enumerated=True, marker="9" * 5000 + ".")
    result = export_docling(doc)
    assert result.value == ". Step\n"
    assert [entry["code"] for entry in result.diagnostics] == ["list-numbering-normalized"]


def test_letters_used_as_bullets_are_not_numbering():
    doc = DoclingDocument(name="Bullets")
    group = doc.add_list_group()
    for marker in ("o", "o"):
        doc.add_list_item("Point", parent=group, enumerated=False, marker=marker)
    assert export_docling(doc, strict=True).value == "- Point\n- Point\n"
