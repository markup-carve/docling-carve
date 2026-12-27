"""Exercise the installed adapter against Docling's actual document model."""

import json

from docling_carve import _native as carve
import pytest

from docling_core.types.doc import (
    DoclingDocument,
    DocItemLabel,
    ImageRef,
    TableData,
    TableCell,
    ProvenanceItem,
    BoundingBox,
)
from PIL import Image
from docling_carve import export_docling, DoclingExportError


carve.parse = lambda value: json.loads(carve.parse_json(value))


def cell(text, r0, r1, c0, c1, header=False):
    return TableCell(
        text=text,
        start_row_offset_idx=r0,
        end_row_offset_idx=r1,
        start_col_offset_idx=c0,
        end_col_offset_idx=c1,
        row_span=r1 - r0,
        col_span=c1 - c0,
        column_header=header,
    )


def table_document():
    doc = DoclingDocument(name="limits")
    doc.add_heading("Limits", level=2)
    caption = doc.add_text(label=DocItemLabel.CAPTION, text="Operating limits")
    doc.add_table(
        data=TableData(
            num_rows=3,
            num_cols=3,
            table_cells=[
                cell("System", 0, 1, 0, 1, True),
                cell("Limit", 0, 1, 1, 3, True),
                cell("A", 1, 3, 0, 1),
                cell("Cold", 1, 2, 1, 2),
                cell("20", 1, 2, 2, 3),
                cell("Hot", 2, 3, 1, 2),
                cell("10", 2, 3, 2, 3),
            ],
        ),
        caption=caption,
        prov=ProvenanceItem(page_no=4, bbox=BoundingBox(l=0, t=100, r=100, b=0), charspan=(0, 1)),
    )
    return doc


def test_table_geometry_caption_and_provenance_survive():
    result = export_docling(table_document(), strict=True)
    assert result.diagnostics == []
    html = carve.to_html(result.value)
    assert 'colspan="2"' in html
    assert 'rowspan="2"' in html
    assert "<caption>Operating limits</caption>" in html
    assert html.count("Operating limits") == 1
    assert ">Cold<" in html and ">Hot<" in html
    assert result.provenance[-1]["pages"][0]["page_no"] == 4
    assert result.provenance[-1]["ref"] == "#/tables/0"
    assert carve.to_carve(result.value) == result.value
    assert result.complete is False


def test_literal_text_does_not_become_carve_markup():
    doc = DoclingDocument(name="literal")
    doc.add_text(label=DocItemLabel.TEXT, text="*literal* /plain/ | =literal= </#other>")
    output = carve.to_html(export_docling(doc).value)
    assert "<strong>" not in output
    assert "<em>" not in output
    assert "*literal*" in output
    assert "&lt;/#other&gt;" in output


def test_published_engine_renders_public_export_shapes():
    from docling_core.types.doc import CodeLanguageLabel

    doc = DoclingDocument(name="release sample")
    doc.add_heading("Release Checks", level=2)
    doc.add_text(label=DocItemLabel.PARAGRAPH, text="--> <==> <=> literal")
    doc.add_table(data=TableData(num_rows=1, num_cols=1, table_cells=[cell("A", 0, 1, 0, 1, True)]))
    doc.add_code('print("ready")', code_language=CodeLanguageLabel.PYTHON)

    result = export_docling(doc, strict=True)
    html = carve.to_html(result.value)
    assert result.ast["astVersion"] == "3.0"
    assert '<section id="Release-Checks">' in html
    assert "--&gt; &lt;==&gt; &lt;=&gt; literal" in html
    assert '<th scope="col">A</th>' in html
    assert '<code class="language-python">print("ready")' in html


def test_figures_assets_and_captions(tmp_path):
    doc = DoclingDocument(name="figure")
    caption = doc.add_text(label=DocItemLabel.CAPTION, text="A sample figure")
    doc.add_picture(
        image=ImageRef.from_pil(Image.new("RGB", (3, 2), color="red"), dpi=72), caption=caption
    )
    result = export_docling(doc, asset_dir=tmp_path, strict=True)
    assert len(result.assets) == 1
    name, payload = next(iter(result.assets.items()))
    assert (tmp_path / name).read_bytes() == payload
    assert payload.startswith(b"\x89PNG")
    html = carve.to_html(result.value)
    assert "<figure>" in html and "<figcaption>A sample figure</figcaption>" in html
    assert 'src="assets/%s"' % name in html
    assert export_docling(doc).value == result.value


def test_strict_review_happens_before_asset_writes(tmp_path):
    doc = DoclingDocument(name="review")
    doc.add_picture(image=ImageRef.from_pil(Image.new("RGB", (2, 2)), dpi=72))
    doc.add_text(label=DocItemLabel.PAGE_HEADER, text="Furniture in body")
    with pytest.raises(DoclingExportError) as error:
        export_docling(doc, asset_dir=tmp_path / "assets", strict=True)
    assert any(d["code"] == "item-role-flattened" for d in error.value.result.diagnostics)
    assert not (tmp_path / "assets").exists()


def test_missing_image_retains_caption_and_reports_degradation():
    doc = DoclingDocument(name="missing")
    caption = doc.add_text(label=DocItemLabel.CAPTION, text="Visible caption")
    doc.add_picture(caption=caption)
    result = export_docling(doc)
    assert "Visible caption" in result.value
    assert result.diagnostics[0]["code"] == "image-unavailable"


def test_overlap_and_resource_limits_are_refused():
    doc = table_document()
    with pytest.raises(ValueError, match="max_table_cells"):
        export_docling(doc, max_table_cells=8)
    doc.tables[0].data.table_cells.append(cell("overlap", 1, 2, 0, 1))
    with pytest.raises(ValueError, match="overlapping"):
        export_docling(doc)


def test_native_ast_writer_refuses_invalid_or_unspellable_trees():
    # The root carries the version required by the published engine.
    with pytest.raises(ValueError):
        carve.render_ast_json(
            '{"type":"document","astVersion":"3.0","children":[{"type":"bogus"}]}'
        )
    with pytest.raises(ValueError):
        carve.render_ast_json('{"type":"document","children":[]}')
    assert carve.render_ast_json(
        json.dumps(
            {
                "type": "document",
                "astVersion": "3.0",
                "children": [
                    {"type": "paragraph", "children": [{"type": "text", "value": "*text*"}]}
                ],
            }
        )
    ).startswith("\\*")


def test_formatting_and_links_use_the_native_ast_writer():
    from docling_core.types.doc import Formatting, Script

    doc = DoclingDocument(name="formatting")
    doc.add_text(
        label=DocItemLabel.TEXT,
        text="marked",
        formatting=Formatting(
            bold=True, italic=True, underline=True, strikethrough=True, script=Script.SUPER
        ),
        hyperlink="https://example.com/",
    )
    html = carve.to_html(export_docling(doc, strict=True).value)
    for tag in ("strong", "em", "u", "s", "sup"):
        assert "<%s>" % tag in html
    assert 'href="https://example.com/"' in html


def test_a_cell_spanning_both_axes_keeps_its_column_span():
    # C2-B-172: Carve 0.2 joins no row below a cell that spans columns, so the row span is reported and dropped.
    doc = DoclingDocument(name="rectangle")
    doc.add_table(
        data=TableData(
            num_rows=2,
            num_cols=3,
            table_cells=[
                cell("merged", 0, 2, 0, 2),
                cell("right top", 0, 1, 2, 3),
                cell("right bottom", 1, 2, 2, 3),
            ],
        )
    )
    result = export_docling(doc)
    html = carve.to_html(result.value)
    assert 'colspan="2"' in html and 'rowspan="2"' not in html
    assert [d["code"] for d in result.diagnostics] == ["cell-rowspan-dropped"]
    assert result.diagnostics[0]["path"] == "/children/0/children/0/children/0/children/0"
    assert html.count("merged") == 1
    assert "right top" in html and "right bottom" in html


def test_rich_cell_text_is_kept_once_with_a_review_diagnostic():
    from docling_core.types.doc import RichTableCell

    doc = DoclingDocument(name="rich")
    group = doc.add_group()
    doc.add_text(label=DocItemLabel.TEXT, text="Rich cell text", parent=group)
    doc.add_table(
        data=TableData(
            num_rows=1,
            num_cols=1,
            table_cells=[
                RichTableCell(
                    ref=group.get_ref(),
                    text="",
                    start_row_offset_idx=0,
                    end_row_offset_idx=1,
                    start_col_offset_idx=0,
                    end_col_offset_idx=1,
                )
            ],
        )
    )
    result = export_docling(doc)
    assert result.value.count("Rich cell text") == 1
    assert any(d["code"] == "block-cell-flattened" for d in result.diagnostics)


def test_code_captions_and_empty_formatted_text():
    from docling_core.types.doc import CodeLanguageLabel, Formatting

    doc = DoclingDocument(name="code")
    caption = doc.add_text(label=DocItemLabel.CAPTION, text="Example code")
    doc.add_code('print("hi")', code_language=CodeLanguageLabel.PYTHON, caption=caption)
    doc.add_text(label=DocItemLabel.TEXT, text="", formatting=Formatting(bold=True))
    result = export_docling(doc, strict=True)
    assert "```python" in result.value
    assert result.value.count("Example code") == 1
    assert "print" in carve.to_html(result.value)


def test_blank_rows_and_blank_tables_are_kept():
    doc = DoclingDocument(name="blanks")
    doc.add_table(
        data=TableData(
            num_rows=3,
            num_cols=1,
            table_cells=[cell("first", 0, 1, 0, 1), cell("last", 2, 3, 0, 1)],
        )
    )
    doc.add_table(data=TableData(num_rows=1, num_cols=1, table_cells=[cell("", 0, 1, 0, 1)]))
    result = export_docling(doc, strict=True)
    assert result.value == "| first |\n| |\n| last |\n\n| |\n"
    assert carve.to_carve(result.value) == result.value


def test_body_layers_and_inline_groups_preserve_reading_flow():
    from docling_core.types.doc import ContentLayer, Formatting

    doc = DoclingDocument(name="flow")
    doc.add_text(
        label=DocItemLabel.PAGE_HEADER, text="Page furniture", content_layer=ContentLayer.FURNITURE
    )
    group = doc.add_inline_group()
    doc.add_text(label=DocItemLabel.TEXT, text="Hello ", parent=group)
    doc.add_text(
        label=DocItemLabel.TEXT, text="bold", parent=group, formatting=Formatting(bold=True)
    )
    doc.add_text(label=DocItemLabel.TEXT, text=" world.", parent=group)
    result = export_docling(doc, strict=True)
    assert "Page furniture" not in result.value
    assert carve.to_html(result.value) == "<p>Hello <strong>bold</strong> world.</p>"


def test_blank_lines_in_a_text_item_require_review_and_do_not_split_its_ast():
    doc = DoclingDocument(name="newlines")
    doc.add_text(label=DocItemLabel.TEXT, text="first\n\nsecond")
    result = export_docling(doc)
    assert result.diagnostics[0]["code"] == "text-linebreaks-normalized"
    assert len(carve.parse(result.value)["children"]) == 1


@pytest.mark.parametrize(
    "text, expected",
    [
        ("first\r\nsecond", "first\nsecond\n"),
        ("first\rsecond", "first\nsecond\n"),
        ("first \nsecond", "first\nsecond\n"),
        ("first\t\r\n\tsecond", "first\nsecond\n"),
        ("first\n   *second*", "first\n\\*second*\n"),
        (" ::: note", "\\::: note\n"),
        ("\t:: term", "\\:: term\n"),
        ("\u00a0", "\u00a0\n"),
    ],
)
def test_single_line_breaks_stay_soft_breaks_in_canonical_source(text, expected):
    doc = DoclingDocument(name="breaks")
    doc.add_text(label=DocItemLabel.TEXT, text=text)
    result = export_docling(doc, strict=True)
    assert result.value == expected
    assert carve.to_carve(result.value) == result.value


def test_whitespace_only_text_leaves_no_block_or_provenance_behind():
    from docling_core.types.doc import Formatting

    doc = DoclingDocument(name="blank")
    doc.add_text(label=DocItemLabel.TEXT, text=" \r\n\t")
    doc.add_text(label=DocItemLabel.TEXT, text=" ", formatting=Formatting(bold=True))
    doc.add_text(label=DocItemLabel.TEXT, text="Kept")
    group = doc.add_inline_group()
    doc.add_text(label=DocItemLabel.TEXT, text="a", parent=group)
    doc.add_text(label=DocItemLabel.TEXT, text=" ", parent=group)
    doc.add_text(label=DocItemLabel.TEXT, text="b", parent=group)
    result = export_docling(doc, strict=True)
    assert result.value == "Kept\n\na b\n"
    assert len(result.ast["children"]) == len(carve.parse(result.value)["children"]) == 2
    paths = {entry["ref"]: entry["path"] for entry in result.provenance}
    assert paths["#/texts/2"] == "/children/0"
    assert "#/texts/0" not in paths and "#/texts/1" not in paths


@pytest.mark.parametrize(
    "rows, cols, source, attribute",
    [(1, 2, "| | < |\n", 'colspan="2"'), (2, 1, "| |\n| ^ |\n", 'rowspan="2"')],
)
def test_empty_merged_cell_stays_empty(rows, cols, source, attribute):
    doc = DoclingDocument(name="empty merge")
    doc.add_table(
        data=TableData(num_rows=rows, num_cols=cols, table_cells=[cell("", 0, rows, 0, cols)])
    )
    result = export_docling(doc, strict=True)
    assert result.value == source
    assert "<td %s></td>" % attribute in carve.to_html(result.value)


def test_inline_provenance_and_dropped_item_diagnostic_paths():
    doc = DoclingDocument(name="provenance")
    doc.add_picture()
    doc.add_text(label=DocItemLabel.PAGE_HEADER, text="")
    group = doc.add_inline_group()
    doc.add_text(
        label=DocItemLabel.TEXT,
        text="visible",
        parent=group,
        prov=ProvenanceItem(page_no=2, bbox=BoundingBox(l=0, t=10, r=10, b=0), charspan=(0, 7)),
    )
    result = export_docling(doc)
    assert result.provenance[-1]["pages"][0]["page_no"] == 2
    assert all(d["path"] is None for d in result.diagnostics)


def test_cell_bbox_has_a_page_or_an_ambiguity_diagnostic():
    doc = table_document()
    doc.tables[0].data.table_cells[0].bbox = BoundingBox(l=0, t=10, r=10, b=0)
    result = export_docling(doc, strict=True)
    assert next(p for p in result.provenance if "bbox" in p)["page_no"] == 4
    doc.tables[0].prov = []
    result = export_docling(doc)
    assert any(d["code"] == "cell-page-ambiguous" for d in result.diagnostics)


def test_unknown_code_language_empty_formula_and_cell_linebreaks():
    doc = DoclingDocument(name="remaining fallbacks")
    doc.add_code("x")
    doc.add_text(label=DocItemLabel.FORMULA, text="   ")
    doc.add_table(data=TableData(num_rows=1, num_cols=1, table_cells=[cell("x\ny", 0, 1, 0, 1)]))
    result = export_docling(doc)
    assert "language-unknown" not in carve.to_html(result.value)
    assert {d["code"] for d in result.diagnostics} == {
        "empty-formula-omitted",
        "cell-linebreaks-normalized",
    }
    assert ">x y<" in carve.to_html(result.value)


def test_caption_alt_and_carriage_return_blank_lines_are_reported():
    doc = DoclingDocument(name="line endings")
    caption = doc.add_text(label=DocItemLabel.CAPTION, text="first\n\nsecond")
    doc.add_picture(image=ImageRef.from_pil(Image.new("RGB", (1, 1)), dpi=72), caption=caption)
    doc.add_text(label=DocItemLabel.TEXT, text="a\r\rb")
    result = export_docling(doc)
    html = carve.to_html(result.value)
    assert "<figure>" in html and "<figcaption>" in html and "<img " in html
    assert {d["code"] for d in result.diagnostics} == {
        "caption-linebreaks-normalized",
        "text-linebreaks-normalized",
    }
    assert len(carve.parse(result.value)["children"]) == 2
    with pytest.raises(DoclingExportError):
        export_docling(doc, strict=True)


def test_native_calls_use_the_carve_0_2_engine():
    assert carve.ENGINE_VERSION == "0.2"
    tree = carve.parse("= Title\n\n-   a\n")
    assert tree["astVersion"] == "3.0"
    assert [node["type"] for node in tree["children"]] == ["heading", "list"]
    assert carve.to_carve("-   a\n") == "- a\n"
    assert carve.to_html("Hi *there*") == "<p>Hi <strong>there</strong></p>"
    assert carve.render_ast_json(json.dumps(tree)) == "= Title\n\n- a\n"


@pytest.mark.parametrize("text", ["\nhello", "hello\n", "\n\nhello\n"])
def test_edge_line_breaks_do_not_become_edge_soft_breaks(text):
    doc = DoclingDocument(name="edges")
    doc.add_text(label=DocItemLabel.TEXT, text=text)
    assert export_docling(doc).value == "hello\n"


def test_code_line_endings_become_line_feeds():
    doc = DoclingDocument(name="code endings")
    doc.add_code("x\r\ny\r")
    assert export_docling(doc).value == "```\nx\ny\n```\n"
