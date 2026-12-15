import pytest
from docling_core.types.doc import DoclingDocument

from docling_carve import export_docling, export_json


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
