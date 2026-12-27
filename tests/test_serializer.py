"""Docling's serializer protocol: visited references, spans and rich headings."""

import pytest
from docling_core.types.doc import (
    BoundingBox,
    ContentLayer,
    DocItemLabel,
    DoclingDocument,
    Formatting,
    ProvenanceItem,
    RichTableCell,
    TableCell,
    TableData,
)

from docling_carve import (
    CarveDocSerializer,
    CarveSerializerProvider,
    DoclingExportError,
    export_docling,
    exporter,
)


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


def test_a_pass_checks_the_document_once(monkeypatch):
    calls = []
    check = exporter.validate_document
    monkeypatch.setattr(
        exporter, "validate_document", lambda *args, **kw: calls.append(1) or check(*args, **kw)
    )
    doc = sample()
    serializer, visited = CarveDocSerializer(doc), set()
    assert serializer.serialize(item=doc.groups[1], visited=visited).text == "Hello *world*\n"
    first = serializer.last_export.document
    assert serializer.serialize(item=doc.tables[0], visited=visited).text == "| 42 |\n^ Totals\n"
    assert len(calls) == 1 and serializer.last_export.document == first
    late = doc.add_text(label=DocItemLabel.TEXT, text="late")
    assert serializer.serialize(item=late, visited=set()).text == "late\n"
    assert len(calls) == 2 and len(serializer.last_export.document["texts"]) == len(doc.texts)
    serializer.serialize(item=late)
    assert len(calls) == 3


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


def test_a_rich_cell_and_the_document_root_are_written_once():
    doc = DoclingDocument(name="once")
    table = doc.add_table(data=TableData(num_rows=1, num_cols=1))
    group = inline(doc, ("Rich ", False), ("cell", True), parent=table)
    span = dict(start_row_offset_idx=0, end_row_offset_idx=1)
    span.update(start_col_offset_idx=0, end_col_offset_idx=1)
    table.data.table_cells = [RichTableCell(text="Rich cell", ref=group.get_ref(), **span)]
    serializer, visited = CarveDocSerializer(doc), set()
    assert group.self_ref in serializer.get_excluded_refs()
    assert serializer.serialize(item=group, visited=visited).text == ""
    assert serializer.serialize(item=group.children[0].resolve(doc), visited=visited).text == ""
    assert "Rich" in serializer.serialize(item=table, visited=visited).text
    doc.add_text(label=DocItemLabel.TEXT, text="note", content_layer=ContentLayer.NOTES)
    serializer, visited = CarveDocSerializer(doc, included_content_layers=["notes"]), set()
    assert [serializer.serialize(visited=visited).text for _ in range(2)] == ["note\n", ""]


def test_bare_code_follows_layers_and_inline_scope():
    doc = DoclingDocument(name="bare")
    heading = doc.add_heading("")
    code = doc.add_code("a\r\nb\n", parent=heading)
    bare = {"item": code, "format_code_blocks": False}
    assert CarveDocSerializer(doc).serialize(**bare).text == "a\r\nb\n"
    assert CarveDocSerializer(doc).serialize(**bare, is_inline_scope=True).text == "a b"
    assert CarveDocSerializer(doc, included_content_layers=[]).serialize(**bare).text == ""


def test_a_failed_export_marks_nothing_visited():
    doc = DoclingDocument(name="retry")
    doc.add_picture()
    serializer, visited = CarveDocSerializer(doc, strict=True), set()
    for _ in range(2):
        with pytest.raises(DoclingExportError):
            serializer.serialize(visited=visited)
    assert visited == set()


def test_chunker_options_for_code_and_headings():
    doc = DoclingDocument(name="options")
    code = doc.add_code("x = 1")
    serializer = CarveDocSerializer(doc)
    assert serializer.serialize(item=code, format_code_blocks=False, visited=set()).text == "x = 1"
    assert serializer.serialize(item=code).text == "```\nx = 1\n```\n"
    note = doc.add_code("y", content_layer=ContentLayer.NOTES)
    assert serializer.serialize(item=note, format_code_blocks=False).text == ""
    child = doc.add_text(label=DocItemLabel.TEXT, text="prose", parent=code)
    visited = set()
    result = serializer.serialize(item=code, format_code_blocks=False, visited=visited)
    assert (result.text, refs(result), visited) == ("x = 1", [code.self_ref], {code.self_ref})
    assert serializer.serialize(item=child, visited=visited).text == "prose\n"
    group = inline(doc, ("a\n", False), ("b", True), parent=doc.add_heading("", level=1))
    assert serializer.serialize(item=group, is_inline_scope=True).text == "a *b*"
    assert (
        serializer.serialize(item=inline(doc, ("a\nb", False)), is_inline_scope=True).text == "a\nb"
    )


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
