"""Token-aware chunks keep inline groups and list items whole."""

import pytest
from docling_core.types.doc import (
    ContentLayer,
    DocItemLabel,
    DoclingDocument,
    Formatting,
    TableCell,
    TableData,
)

from docling_carve import export_docling


@pytest.fixture
def chunk():
    pytest.importorskip("tree_sitter")
    pytest.importorskip("semchunk")
    from docling_core.transforms.chunker.tokenizer.base import BaseTokenizer
    from docling_carve.chunking import CarveHybridChunker

    class Words(BaseTokenizer):
        limit: int

        def count_tokens(self, text):
            return len(text.split())

        def get_max_tokens(self):
            return self.limit

        def get_tokenizer(self):
            return self.count_tokens

    def run(doc, limit, **options):
        return list(CarveHybridChunker(tokenizer=Words(limit=limit), **options).chunk(doc))

    return run


def sample():
    doc = DoclingDocument(name="hybrid")
    doc.add_heading("Title", level=1)
    group = doc.add_inline_group()
    doc.add_text(label=DocItemLabel.TEXT, text="Hello", parent=group)
    bold = Formatting(bold=True)
    doc.add_text(label=DocItemLabel.TEXT, text="world", parent=group, formatting=bold)
    outer = doc.add_list_item("a", parent=doc.add_list_group())
    doc.add_list_item("b", parent=doc.add_list_group(parent=outer))
    doc.add_code("x=1")
    return doc


def texts(chunks):
    return [chunk.text for chunk in chunks]


def refs(chunks):
    return [[item.self_ref for item in chunk.meta.doc_items] for chunk in chunks]


def test_a_chunk_keeps_inline_groups_and_nested_lists(chunk):
    doc = sample()
    chunks = chunk(doc, 100)
    assert texts(chunks) == ["Hello{*world*}\n\n- a\n  - b\n\n```\nx=1\n```\n"]
    assert refs(chunks) == [[item.self_ref for item in doc.texts[1:]]]
    assert chunks[0].meta.headings == ["Title"]
    assert texts(chunk(doc, 100, merge_peers=False)) == [
        "Hello{*world*}\n",
        "- a\n  - b\n",
        "```\nx=1\n```\n",
    ]


def test_a_long_list_splits_between_its_top_level_items(chunk):
    doc = DoclingDocument(name="list")
    group = doc.add_list_group()
    for number in range(4, 9):
        item = doc.add_list_item("one two", parent=group, enumerated=True, marker=f"{number}.")
        if number == 5:
            doc.add_list_item("nested", parent=doc.add_list_group(parent=item))
    chunks = chunk(doc, 9)
    assert texts(chunks) == [
        "{start=4}\n. one two\n. one two\n  - nested\n",
        "{start=6}\n. one two\n. one two\n",
        "{start=8}\n. one two\n",
    ]
    assert refs(chunks) == [
        ["#/texts/0", "#/texts/1", "#/texts/2"],
        ["#/texts/3", "#/texts/4"],
        ["#/texts/5"],
    ]


def test_a_long_list_that_starts_at_one_splits(chunk):
    doc = DoclingDocument(name="list")
    group = doc.add_list_group()
    for number in range(1, 4):
        doc.add_list_item("one two", parent=group, enumerated=True, marker=f"{number}.")
    assert texts(chunk(doc, 6)) == [". one two\n. one two\n", "{start=3}\n. one two\n"]


def test_an_oversized_item_with_children_splits_between_its_blocks(chunk):
    doc = DoclingDocument(name="blocks")
    parent = doc.add_text(label=DocItemLabel.TEXT, text="one two")
    for text in ("three four", "five six"):
        doc.add_text(label=DocItemLabel.TEXT, text=text, parent=parent)
    chunks = chunk(doc, 4)
    assert texts(chunks) == ["one two\n\nthree four\n", "five six\n"]
    assert refs(chunks) == [["#/texts/0", "#/texts/1"], ["#/texts/2"]]


def test_an_oversized_paragraph_keeps_its_markup(chunk):
    doc = DoclingDocument(name="long")
    group = doc.add_inline_group()
    doc.add_text(label=DocItemLabel.TEXT, text="one two ", parent=group)
    bold = Formatting(bold=True)
    doc.add_text(label=DocItemLabel.TEXT, text="three", parent=group, formatting=bold)
    doc.add_text(label=DocItemLabel.TEXT, text=" four", parent=group)
    assert " ".join(texts(chunk(doc, 2))).split() == ["one", "two", "*three*", "four"]


def test_adjacent_lists_stay_separate(chunk):
    doc = DoclingDocument(name="lists")
    for text in "ab":
        doc.add_list_item(text, parent=doc.add_list_group())
    assert texts(chunk(doc, 100)) == [export_docling(doc).value]
    assert texts(chunk(doc, 2)) == ["- a\n", "- b\n"]


def test_a_captioned_table_writes_its_caption_once(chunk):
    doc = DoclingDocument(name="table")
    caption = doc.add_text(label=DocItemLabel.CAPTION, text="Totals")
    span = dict(start_row_offset_idx=0, end_row_offset_idx=1)
    span.update(start_col_offset_idx=0, end_col_offset_idx=1)
    data = TableData(num_rows=1, num_cols=1, table_cells=[TableCell(text="42", **span)])
    doc.add_table(data=data, caption=caption)
    assert texts(chunk(doc, 100)) == ["| 42 |\n^ Totals\n"]


def test_a_long_list_below_a_paragraph_splits_between_its_items(chunk):
    doc = DoclingDocument(name="owned")
    parent = doc.add_text(label=DocItemLabel.TEXT, text="intro")
    group = doc.add_list_group(parent=parent)
    for number in range(1, 5):
        doc.add_list_item("one two", parent=group, enumerated=True, marker=f"{number}.")
    chunks = chunk(doc, 7, merge_peers=False)
    assert texts(chunks) == [
        "intro\n",
        ". one two\n. one two\n",
        "{start=3}\n. one two\n. one two\n",
    ]
    assert refs(chunks) == [["#/texts/0"], ["#/texts/1", "#/texts/2"], ["#/texts/3", "#/texts/4"]]


def test_a_list_number_past_the_limit_of_carve_does_not_stop_a_split(chunk):
    doc = DoclingDocument(name="limit")
    group = doc.add_list_group()
    for number in (999999999, 1000000000):
        doc.add_list_item("one two", parent=group, enumerated=True, marker=f"{number}.")
    assert texts(chunk(doc, 4)) == ["{start=999999999}\n. one two\n", ". one two\n"]


def test_a_part_of_a_split_paragraph_is_not_joined_to_the_next_block(chunk):
    doc = DoclingDocument(name="part")
    doc.add_text(label=DocItemLabel.TEXT, text="one two three four five")
    doc.add_list_item("after", parent=doc.add_list_group())
    chunks = texts(chunk(doc, 4))
    assert " ".join(chunks[:-1]).split() == "one two three four five".split()
    assert chunks[-1] == "- after\n"


def test_a_list_below_a_paragraph_stays_apart_from_the_next_list(chunk):
    doc = DoclingDocument(name="apart")
    parent = doc.add_text(label=DocItemLabel.TEXT, text="intro")
    doc.add_list_item("a", parent=doc.add_list_group(parent=parent))
    doc.add_list_item("b", parent=doc.add_list_group())
    assert texts(chunk(doc, 100)) == [export_docling(doc).value]


def test_a_long_list_that_starts_at_zero_keeps_its_start(chunk):
    doc = DoclingDocument(name="zero")
    group = doc.add_list_group()
    for number in range(3):
        doc.add_list_item("one two", parent=group, enumerated=True, marker=f"{number}.")
    assert texts(chunk(doc, 4, merge_peers=False)) == [
        "{start=0}\n. one two\n",
        ". one two\n",
        "{start=2}\n. one two\n",
    ]


def test_a_list_below_an_excluded_item_splits_between_its_items(chunk):
    doc = DoclingDocument(name="layers")
    header = ContentLayer.FURNITURE
    owner = doc.add_text(label=DocItemLabel.PAGE_HEADER, text="header", content_layer=header)
    for name in "ab":
        group = doc.add_list_group(parent=owner)
        for number in range(2):
            doc.add_list_item(f"{name}{number} two three", parent=group)
    chunks = chunk(doc, 5)
    assert texts(chunks) == [f"- {name}{n} two three\n" for name in "ab" for n in range(2)]
    assert refs(chunks) == [[f"#/texts/{number}"] for number in range(1, 5)]


def layered():
    doc = DoclingDocument(name="layered")
    layers = {"head": ContentLayer.FURNITURE, "note": ContentLayer.NOTES, "body": ContentLayer.BODY}
    for text, layer in layers.items():
        doc.add_text(label=DocItemLabel.TEXT, text=text, content_layer=layer)
        group = doc.add_list_group(content_layer=layer)
        doc.add_list_item(f"{text} item", parent=group, content_layer=layer)
    return doc


@pytest.mark.parametrize(
    "layers", [None, ["body"], ["furniture"], ["body", "furniture"], ["notes", "body"]]
)
def test_chunks_cover_the_selected_content_layers(chunk, layers):
    from docling_carve import CarveSerializerProvider

    doc = layered()
    before = doc.export_to_dict()
    provider = CarveSerializerProvider(included_content_layers=layers)
    exported = export_docling(doc, included_content_layers=layers)
    whole = chunk(doc, 100, serializer_provider=provider)
    assert "".join(texts(whole)) == exported.value
    pieces = chunk(doc, 3, serializer_provider=provider, merge_peers=False)
    assert "\n".join(texts(pieces)) == exported.value
    consumed = {ref for piece in refs(pieces) for ref in piece}
    assert consumed == {entry["ref"] for entry in exported.provenance if "texts" in entry["ref"]}
    assert doc.export_to_dict() == before


def test_no_selected_content_layer_gives_no_chunks(chunk):
    from docling_carve import CarveSerializerProvider

    provider = CarveSerializerProvider(included_content_layers=[])
    assert chunk(layered(), 100, serializer_provider=provider) == []
