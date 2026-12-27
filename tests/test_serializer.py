"""Docling's serializer protocol: visited references, spans and rich headings."""

import pytest
from docling_core.types.doc import (
    BoundingBox,
    ContentLayer,
    DocItemLabel,
    DoclingDocument,
    Formatting,
    ProvenanceItem,
    TableCell,
    TableData,
)

from docling_carve import CarveDocSerializer, CarveSerializerProvider, export_docling


def inline(doc, *runs, **options):
    group = doc.add_inline_group(**options)
    for text, bold in runs:
        doc.add_text(
            label=DocItemLabel.TEXT,
            text=text,
            parent=group,
            formatting=Formatting(bold=True) if bold else None,
        )
    return group


def sample():
    doc = DoclingDocument(name="chunks")
    heading = doc.add_heading("", level=2)
    inline(doc, ("Rich", True), (" title", False), parent=heading)
    inline(doc, ("Hello ", False), ("world", True))
    group = doc.add_list_group()
    doc.add_list_item("item", parent=group)
    caption = doc.add_text(label=DocItemLabel.CAPTION, text="Totals")
    data = TableCell(
        text="42",
        start_row_offset_idx=0,
        end_row_offset_idx=1,
        start_col_offset_idx=0,
        end_col_offset_idx=1,
    )
    doc.add_table(data=TableData(num_rows=1, num_cols=1, table_cells=[data]), caption=caption)
    return doc


def refs(result):
    return [span.item.self_ref for span in result.spans]


def test_visited_collects_consumed_references():
    doc = sample()
    serializer = CarveSerializerProvider().get_serializer(doc)
    visited = set()
    group = doc.groups[1]
    result = serializer.serialize(item=group, visited=visited)
    assert result.text == "Hello *world*\n"
    assert visited == {group.self_ref, *(child.cref for child in group.children)}
    table = doc.tables[0]
    caption = table.captions[0].cref
    assert serializer.serialize(item=doc.texts[-1], visited=visited).text == ""
    assert caption in visited
    assert serializer.serialize(item=doc.texts[-1]).text == "Totals\n"
    visited = set()
    assert serializer.serialize(item=table, visited=visited).text == "| 42 |\n^ Totals\n"
    assert visited == {table.self_ref, caption}
    assert serializer.serialize(visited={doc.body.self_ref}).text == ""
    with pytest.raises(TypeError):
        serializer.serialize(strict=True)


def test_the_hierarchical_chunker_accepts_the_provider():
    pytest.importorskip("tree_sitter")
    pytest.importorskip("semchunk")
    from docling_core.transforms.chunker.hierarchical_chunker import HierarchicalChunker

    chunker = HierarchicalChunker(serializer_provider=CarveSerializerProvider())
    chunks = list(chunker.chunk(sample()))
    assert [chunk.text for chunk in chunks] == [
        "Hello *world*\n",
        "- item\n",
        "| 42 |\n^ Totals\n",
    ]
    assert all(chunk.meta.headings == ["*Rich* title"] for chunk in chunks)


def test_spans_cover_inline_runs_and_selected_layers():
    doc = DoclingDocument(name="spans")
    group = inline(doc, ("Hello ", False), ("", False), ("world", True))
    assert refs(CarveDocSerializer(doc).serialize()) == [
        group.children[0].cref,
        group.children[2].cref,
    ]
    note = doc.add_text(label=DocItemLabel.TEXT, text="note", content_layer=ContentLayer.NOTES)
    result = CarveDocSerializer(doc, included_content_layers=["notes"]).serialize()
    assert (result.text, refs(result)) == ("note\n", [note.self_ref])


def test_a_rich_heading_stays_a_heading():
    doc = DoclingDocument(name="rich heading")
    heading = doc.add_heading("", level=2)
    group = doc.add_inline_group(parent=heading)
    doc.add_text(
        label=DocItemLabel.TEXT,
        text=" Rich",
        parent=group,
        formatting=Formatting(bold=True),
        prov=ProvenanceItem(page_no=3, bbox=BoundingBox(l=0, t=1, r=1, b=0), charspan=(0, 5)),
    )
    doc.add_text(label=DocItemLabel.TEXT, text="body", parent=heading)
    result = export_docling(doc, strict=True)
    assert result.value == "== *Rich*\n\nbody\n"
    entry = next(e for e in result.provenance if e["ref"] == heading.self_ref)
    assert entry["path"] == "/children/0" and entry["pages"][0]["page_no"] == 3


def test_line_breaks_in_a_rich_heading_become_spaces():
    doc = DoclingDocument(name="breaks")
    inline(doc, ("a\n", False), ("b", True), parent=doc.add_heading("", level=1))
    result = export_docling(doc)
    assert result.value == "= a *b*\n"
    assert [entry["code"] for entry in result.diagnostics] == ["heading-linebreaks-normalized"]


def test_a_blank_rich_heading_is_omitted_once():
    doc = DoclingDocument(name="blank")
    inline(doc, (" ", True), parent=doc.add_heading("", level=1))
    result = export_docling(doc)
    assert result.ast["children"] == [] and result.provenance == []
    assert [entry["code"] for entry in result.diagnostics] == ["empty-heading-omitted"]
