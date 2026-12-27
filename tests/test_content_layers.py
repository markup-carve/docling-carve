"""Captions and rich cells follow the selected content layers and keep their text."""

import pytest
from docling_core.types.doc import (
    ContentLayer,
    DocItemLabel,
    DoclingDocument,
    Formatting,
    ImageRef,
    RichTableCell,
    TableCell,
    TableData,
)
from PIL import Image

from docling_carve import export_docling


def cell(text, column=0):
    return TableCell(
        text=text,
        start_row_offset_idx=0,
        end_row_offset_idx=1,
        start_col_offset_idx=column,
        end_col_offset_idx=column + 1,
    )


def table(doc, *cells, **options):
    data = TableData(num_rows=1, num_cols=2, table_cells=list(cells))
    return doc.add_table(data=data, **options)


def rich(doc, outer, inner, text):
    doc.add_table_cell(outer, RichTableCell(**cell(text).model_dump(), ref=inner.get_ref()))


@pytest.mark.parametrize("layer", [ContentLayer.NOTES, ContentLayer.INVISIBLE])
def test_excluded_captions_leave_no_trace(layer):
    doc = DoclingDocument(name="captions")
    refs = []
    for add in ("picture", "table", "code"):
        caption = doc.add_text(label=DocItemLabel.CAPTION, text="hidden", content_layer=layer)
        refs.append(caption.self_ref)
        if add == "picture":
            image = ImageRef.from_pil(Image.new("RGB", (2, 2)), dpi=72)
            doc.add_picture(image=image, caption=caption)
        elif add == "table":
            table(doc, cell("x"), caption=caption)
        else:
            doc.add_code("y", caption=caption)
    result = export_docling(doc, strict=True)
    assert "hidden" not in result.value
    assert not {entry["ref"] for entry in result.provenance} & set(refs)
    selected = export_docling(doc, included_content_layers=["body", layer.value])
    assert selected.value.count("^ hidden") == 3
    assert "![hidden]" in selected.value


@pytest.mark.parametrize("supplied", ["Paid", ""])
def test_nested_table_text_survives_flattening(supplied):
    doc = DoclingDocument(name="nested")
    outer = table(doc, cell("total", 1))
    caption = doc.add_text(label=DocItemLabel.CAPTION, text="State:")
    inner = table(doc, cell("Paid"), cell("now", 1), parent=outer, caption=caption)
    rich(doc, outer, inner, supplied)
    result = export_docling(doc)
    assert result.value == "| State: Paid now | total |\n"
    assert [d["code"] for d in result.diagnostics] == ["block-cell-flattened"]
    assert {inner.self_ref, caption.self_ref} <= {entry["ref"] for entry in result.provenance}


def test_a_rich_cell_without_text_items_uses_the_supplied_text():
    doc = DoclingDocument(name="supplied")
    outer = table(doc, cell("total", 1))
    rich(doc, outer, doc.add_group(parent=outer), "Paid")
    assert export_docling(doc).value == "| Paid | total |\n"


def test_rich_cells_follow_the_selected_layers():
    doc = DoclingDocument(name="layers")
    outer = table(doc, cell("total", 1), content_layer=ContentLayer.NOTES)
    group = doc.add_group(parent=outer)
    doc.add_text(label=DocItemLabel.TEXT, text="body", parent=group)
    doc.add_text(
        label=DocItemLabel.TEXT, text="notes", parent=group, content_layer=ContentLayer.NOTES
    )
    rich(doc, outer, group, "body notes")
    result = export_docling(doc, included_content_layers=["notes"])
    assert result.value == "| notes | total |\n"


@pytest.mark.parametrize("nested", ["text", "caption", "cell"])
def test_the_supplied_text_does_not_reveal_excluded_content(nested):
    doc = DoclingDocument(name="excluded")
    outer = table(doc, cell("total", 1))
    target = doc.add_group(parent=outer) if nested == "text" else table(doc, parent=outer)
    note = doc.add_text(
        label=DocItemLabel.CAPTION if nested == "caption" else DocItemLabel.TEXT,
        text="secret",
        content_layer=ContentLayer.NOTES,
        parent=None if nested == "caption" else target,
    )
    if nested == "caption":
        target.captions.append(note.get_ref())
    elif nested == "cell":
        rich(doc, target, note, "secret")
    rich(doc, outer, target, "secret")
    assert export_docling(doc).value == "| | total |\n"


def test_formatting_boundaries_inside_a_rich_cell_add_no_space():
    doc = DoclingDocument(name="inline")
    outer = table(doc, cell("total", 1))
    group = doc.add_group(parent=outer)
    inline = doc.add_inline_group(parent=group)
    doc.add_text(label=DocItemLabel.TEXT, text="inter", parent=inline)
    doc.add_text(
        label=DocItemLabel.TEXT,
        text="national",
        parent=inline,
        formatting=Formatting(bold=True),
    )
    doc.add_text(label=DocItemLabel.TEXT, text="calls", parent=group)
    rich(doc, outer, group, "international calls")
    assert export_docling(doc).value == "| international calls | total |\n"


def test_block_children_of_an_inline_run_stay_separate_words():
    doc = DoclingDocument(name="block child")
    outer = table(doc, cell("total", 1))
    inline = doc.add_inline_group(parent=outer)
    title = doc.add_text(label=DocItemLabel.TEXT, text="title", parent=inline)
    doc.add_text(label=DocItemLabel.TEXT, text="body", parent=title)
    rich(doc, outer, inline, "title body")
    assert export_docling(doc).value == "| title body | total |\n"


def test_selected_runs_join_when_their_inline_group_is_on_another_layer():
    doc = DoclingDocument(name="run layers")
    outer = table(doc, cell("total", 1), content_layer=ContentLayer.NOTES)
    inline = doc.add_inline_group(parent=outer)
    for text in ("inter", "national"):
        doc.add_text(
            label=DocItemLabel.TEXT, text=text, parent=inline, content_layer=ContentLayer.NOTES
        )
    rich(doc, outer, inline, "international")
    result = export_docling(doc, included_content_layers=["notes"])
    assert result.value == "| international | total |\n"


def test_a_code_caption_stays_in_a_rich_cell():
    doc = DoclingDocument(name="code caption")
    outer = table(doc, cell("total", 1))
    caption = doc.add_text(label=DocItemLabel.CAPTION, text="Listing", parent=outer)
    code = doc.add_code("run()", caption=caption, parent=outer)
    rich(doc, outer, code, "")
    result = export_docling(doc)
    assert result.value == "| run() Listing | total |\n"
    assert caption.self_ref in {entry["ref"] for entry in result.provenance}


def test_inline_code_without_a_caption_does_not_end_the_run():
    doc = DoclingDocument(name="inline code")
    outer = table(doc, cell("total", 1))
    inline = doc.add_inline_group(parent=outer)
    doc.add_text(label=DocItemLabel.TEXT, text="Use ", parent=inline)
    doc.add_code("run()", parent=inline)
    doc.add_text(label=DocItemLabel.TEXT, text=".", parent=inline)
    rich(doc, outer, inline, "Use run().")
    assert export_docling(doc).value == "| Use run(). | total |\n"


def test_cyclic_inline_parents_do_not_hang():
    doc = DoclingDocument(name="cycle")
    outer = table(doc, cell("total", 1))
    inline = doc.add_inline_group(parent=outer)
    nested = doc.add_inline_group(parent=inline)
    doc.add_text(label=DocItemLabel.TEXT, text="x", parent=nested)
    rich(doc, outer, inline, "x")
    inline.parent = nested.get_ref()
    assert export_docling(doc).value == "| x | total |\n"
