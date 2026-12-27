"""Token-aware chunking of Docling documents to Carve source."""

from __future__ import annotations

from collections.abc import Callable
import json
from typing import Any

from docling_core.transforms.chunker import DocChunk, DocMeta
from docling_core.transforms.chunker.hybrid_chunker import HybridChunker
from docling_core.transforms.serializer.base import BaseDocSerializer, BaseSerializerProvider
from docling_core.types.doc import (
    DocItem,
    DocItemLabel,
    InlineGroup,
    ListGroup,
    NodeItem,
    SectionHeaderItem,
    TitleItem,
)
from pydantic import Field

from ._native import render_ast_json
from .serializer import CarveDocSerializer, CarveSerializerProvider


def _chunk_root(chunk: DocChunk, serializer: CarveDocSerializer) -> NodeItem | None:
    """The outermost node around a chunk's items that Docling serializes as a unit."""
    root = None
    node: NodeItem = chunk.meta.doc_items[0]
    # Parent references are not validated, so a cycle must end the walk.
    seen: set[str] = set()
    while node.self_ref not in seen:
        seen.add(node.self_ref)
        if isinstance(node, (ListGroup, InlineGroup, DocItem)) and not isinstance(
            node, (SectionHeaderItem, TitleItem)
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
            # The AST leaves out a start of 1.
            marker = {key: value for key, value in marker.items() if key != "start"}
            if number != 1:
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
        blocks = export.ast["children"]
        is_list = len(blocks) == 1 and blocks[0]["type"] == "list"
        units: list[list[DocItem]] = [
            [] for _ in range(len(blocks[0]["children"]) if is_list else len(blocks))
        ]
        # A path is /children/<block>/children/<list item>/...
        position = 4 if is_list else 2
        paths = {entry["ref"]: entry["path"].split("/") for entry in export.provenance}
        for item in doc_chunk.meta.doc_items:
            units[int(paths[item.self_ref][position])].append(item)

        def window(start: int, end: int) -> DocChunk:
            return DocChunk(
                text=_render(blocks, start, end),
                meta=DocMeta(
                    doc_items=[item for unit in units[start:end] for item in unit],
                    headings=doc_chunk.meta.headings,
                    origin=doc_chunk.meta.origin,
                ),
            )

        chunks = []
        start = 0
        while start < len(units):
            end = _last_fit(
                start,
                len(units),
                lambda end: self._count_chunk_tokens(window(start, end)) <= self.max_tokens,
            )
            chunks.append(window(start, end))
            start = end
        return chunks

    def _merge_chunks_with_matching_metadata(self, chunks: list[DocChunk]) -> list[DocChunk]:
        if not isinstance(self.serializer_provider, CarveSerializerProvider):
            return super()._merge_chunks_with_matching_metadata(chunks)
        spaced = chunks[:1]
        for previous, chunk in zip(chunks, chunks[1:]):
            first, second = previous.meta.doc_items[0], chunk.meta.doc_items[0]
            if (
                first.label == second.label == DocItemLabel.LIST_ITEM
                and first.parent != second.parent
            ):
                # One blank line would join two lists into one.
                chunk = chunk.model_copy(update={"text": "\n\n" + chunk.text})
            spaced.append(chunk)
        return [
            chunk.model_copy(update={"text": chunk.text.lstrip("\n")})
            for chunk in super()._merge_chunks_with_matching_metadata(spaced)
        ]
