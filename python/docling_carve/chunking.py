"""Token-aware chunking of Docling documents to Carve source."""

from __future__ import annotations

from collections.abc import Callable, Iterable, Iterator
import json
from typing import Any

from docling_core.transforms.chunker import BaseChunk, DocChunk, DocMeta
from docling_core.transforms.chunker.hybrid_chunker import HybridChunker
from docling_core.transforms.serializer.base import BaseDocSerializer, BaseSerializerProvider
from docling_core.types.doc import (
    ContentLayer,
    DocItem,
    DocItemLabel,
    DoclingDocument,
    InlineGroup,
    ListGroup,
    NodeItem,
    SectionHeaderItem,
    TitleItem,
)
from pydantic import Field, PrivateAttr

from ._native import render_ast_json
from .exporter import _MAX_LIST_START
from .serializer import CarveDocSerializer, CarveSerializerProvider


class _LayeredDocument(DoclingDocument):
    """A view of a document whose walk covers the selected content layers by default."""

    _layers: set[ContentLayer] = PrivateAttr(default_factory=set)

    @classmethod
    def of(cls, document: DoclingDocument, layers: Iterable[str]) -> _LayeredDocument:
        view = cls.model_construct()
        view.__dict__.update(vars(document))
        view._layers = {ContentLayer(layer) for layer in layers}
        return view

    def iterate_items(
        self,
        root: NodeItem | None = None,
        with_groups: bool = False,
        traverse_pictures: bool = False,
        page_no: int | None = None,
        included_content_layers: set[ContentLayer] | None = None,
        **kwargs: Any,
    ) -> Iterable[tuple[NodeItem, int]]:
        if included_content_layers is None:
            included_content_layers = self._layers
        return super().iterate_items(
            root=root,
            with_groups=with_groups,
            traverse_pictures=traverse_pictures,
            page_no=page_no,
            included_content_layers=included_content_layers,
            **kwargs,
        )


def _chunk_root(chunk: DocChunk, serializer: CarveDocSerializer) -> NodeItem | None:
    """The outermost node around a chunk's items that Docling serializes as a unit."""
    root = None
    layers = serializer.options.get("included_content_layers") or [ContentLayer.BODY]
    included = {ContentLayer(layer) for layer in layers}
    node: NodeItem = chunk.meta.doc_items[0]
    # Parent references are not validated, so a cycle must end the walk.
    seen: set[str] = set()
    while node.self_ref not in seen:
        seen.add(node.self_ref)
        if (
            isinstance(node, (ListGroup, InlineGroup, DocItem))
            and not isinstance(node, (SectionHeaderItem, TitleItem))
            and node.content_layer in included
        ):
            root = node
        if node.parent is None:
            break
        node = node.parent.resolve(serializer.doc)
    return root


def _render(blocks: list[dict[str, Any]], start: int, end: int) -> str:
    """Render some of the blocks, or some of the items when the only block is a list."""
    if len(blocks) == 1 and blocks[0]["type"] == "list":
        marker = blocks[0]["marker"]
        if marker["kind"] == "ordered":
            number = marker.get("start", 1) + start
            # The AST leaves out a start of 1, the exporter's fallback for a number out of range.
            marker = {key: value for key, value in marker.items() if key != "start"}
            if number != 1 and number <= _MAX_LIST_START:
                marker["start"] = number
        items = blocks[0]["children"][start:end]
        blocks = [{**blocks[0], "marker": marker, "children": items}]
    else:
        blocks = blocks[start:end]
    ast = {"type": "document", "astVersion": "3.0", "children": blocks}
    return render_ast_json(json.dumps(ast, ensure_ascii=False))


def _last_fit(start: int, count: int, fits: Callable[[int], bool]) -> int:
    """The end of the longest window from start that fits, or of a single unit."""
    step = 1
    while start + step <= count and fits(start + step):
        step *= 2
    low, high = start + max(1, step // 2), min(count, start + step - 1)
    while low < high:
        middle = (low + high + 1) // 2
        if fits(middle):
            low = middle
        else:
            high = middle - 1
    return low


class CarveHybridChunker(HybridChunker):
    """Docling's HybridChunker with inline groups and list items kept whole."""

    serializer_provider: BaseSerializerProvider = Field(default_factory=CarveSerializerProvider)

    def chunk(self, dl_doc: DoclingDocument, **kwargs: Any) -> Iterator[BaseChunk]:
        serializer = self.serializer_provider.get_serializer(doc=dl_doc)
        if isinstance(serializer, CarveDocSerializer):
            layers = serializer.options.get("included_content_layers")
            if layers is not None:
                # Docling walks the body layer unless the serializer is one of its own.
                dl_doc = _LayeredDocument.of(dl_doc, layers)
        return super().chunk(dl_doc, **kwargs)

    def _split_by_doc_items(
        self, doc_chunk: DocChunk, doc_serializer: BaseDocSerializer
    ) -> list[DocChunk]:
        if not isinstance(doc_serializer, CarveDocSerializer):
            return super()._split_by_doc_items(doc_chunk, doc_serializer)
        if (
            len(doc_chunk.meta.doc_items) == 1
            or self._count_chunk_tokens(doc_chunk) <= self.max_tokens
        ):
            return [doc_chunk]
        return self._split_by_blocks(doc_chunk, doc_serializer)

    def _split_by_blocks(
        self, doc_chunk: DocChunk, serializer: CarveDocSerializer
    ) -> list[DocChunk]:
        """Split a chunk between its list items or blocks, or return it whole."""
        root = _chunk_root(doc_chunk, serializer)
        export = serializer.export_in_pass(root) if root is not None else None
        if export is None or export.value != doc_chunk.text:
            return [doc_chunk]
        paths = {entry["ref"]: entry["path"].split("/") for entry in export.provenance}
        items = [(item, paths[item.self_ref]) for item in doc_chunk.meta.doc_items]
        return self._windows(doc_chunk.meta, export.ast["children"], items)

    def _windows(
        self, meta: DocMeta, blocks: list[dict[str, Any]], items: list[tuple[DocItem, list[str]]]
    ) -> list[DocChunk]:
        """The longest runs of blocks, or of items when the only block is a list, that fit."""
        is_list = len(blocks) == 1 and blocks[0]["type"] == "list"
        count = len(blocks[0]["children"]) if is_list else len(blocks)
        units: list[list[tuple[DocItem, list[str]]]] = [[] for _ in range(count)]
        # A path is /children/<block>/children/<list item>/...
        position = 4 if is_list else 2
        for item, path in items:
            units[int(path[position])].append((item, path))

        def window(start: int, end: int) -> DocChunk:
            return DocChunk(
                text=_render(blocks, start, end),
                meta=DocMeta(
                    doc_items=[item for unit in units[start:end] for item, _ in unit],
                    headings=meta.headings,
                    origin=meta.origin,
                ),
            )

        def fits(chunk: DocChunk) -> bool:
            return self._count_chunk_tokens(chunk) <= self.max_tokens

        chunks = []
        start = 0
        while start < count:
            end = _last_fit(start, count, lambda end: fits(window(start, end)))
            chunk = window(start, end)
            if not is_list and blocks[start]["type"] == "list" and not fits(chunk):
                chunks.extend(self._windows(meta, blocks[start:end], units[start]))
            else:
                chunks.append(chunk)
            start = end
        return chunks

    def _merge_chunks_with_matching_metadata(self, chunks: list[DocChunk]) -> list[DocChunk]:
        if not isinstance(self.serializer_provider, CarveSerializerProvider):
            return super()._merge_chunks_with_matching_metadata(chunks)
        merged: list[DocChunk] = []
        run: list[DocChunk] = []
        refs = [[item.self_ref for item in chunk.meta.doc_items] for chunk in chunks]
        for index, chunk in enumerate(chunks):
            if refs[index] in (refs[index - 1 : index] + refs[index + 1 : index + 2]):
                # A part of a block that was split as plain text can end inside its markup.
                merged += [*self._merge_run(run), chunk]
                run = []
            else:
                run.append(chunk)
        return merged + self._merge_run(run)

    def _merge_run(self, chunks: list[DocChunk]) -> list[DocChunk]:
        spaced = chunks[:1]
        for previous, chunk in zip(chunks, chunks[1:]):
            if chunk.meta.doc_items[0].label == DocItemLabel.LIST_ITEM and any(
                item.label == DocItemLabel.LIST_ITEM for item in previous.meta.doc_items
            ):
                # One blank line would join two lists into one.
                chunk = chunk.model_copy(update={"text": "\n\n" + chunk.text})
            spaced.append(chunk)
        return [
            chunk.model_copy(update={"text": chunk.text.lstrip("\n")})
            for chunk in super()._merge_chunks_with_matching_metadata(spaced)
        ]
