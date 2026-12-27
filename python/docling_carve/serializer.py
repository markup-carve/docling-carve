"""Docling serializer and provider interfaces for Carve output."""

from __future__ import annotations
from typing import Any
from docling_core.transforms.serializer.base import (
    BaseDocSerializer,
    BaseSerializerProvider,
    SerializationResult,
    Span,
)
from docling_core.types.doc import (
    CodeItem,
    ContentLayer,
    DocItem,
    DoclingDocument,
    FloatingItem,
    NodeItem,
    RichTableCell,
    SectionHeaderItem,
    TableItem,
    TitleItem,
)
from ._native import render_ast_json
from .exporter import export_docling
from .result import DoclingExport
import json


def _in_heading(item: NodeItem, doc: DoclingDocument) -> bool:
    """Whether an item holds the text of a rich heading."""
    parent = item.parent.resolve(doc) if item.parent else None
    return (
        isinstance(parent, (SectionHeaderItem, TitleItem))
        and not parent.text.strip()
        and parent.children[0].cref == item.self_ref
    )


class CarveDocSerializer(BaseDocSerializer):
    def __init__(self, doc: DoclingDocument, **options: Any):
        self.doc = doc
        self.options = options
        self.last_export: DoclingExport | None = None
        self._pass: tuple[set[str], set[str]] | None = None
        self._snapshot: dict[str, Any] | None = None

    def _written_by_owner(self, nodes: list[NodeItem]) -> set[str]:
        """References that a caption's owner or a table writes at its own position."""
        refs = {
            ref.cref for node in nodes if isinstance(node, FloatingItem) for ref in node.captions
        }
        for node in nodes:
            if isinstance(node, TableItem):
                for cell in node.data.table_cells:
                    if isinstance(cell, RichTableCell):
                        refs.update(
                            child.self_ref
                            for child in self._selected_nodes(cell.ref.resolve(self.doc))
                        )
        return refs

    def _selected_nodes(self, root: NodeItem | None = None) -> list[NodeItem]:
        layers = self.options.get("included_content_layers")
        return [
            node
            for node, _ in self.doc.iterate_items(
                root=root,
                with_groups=True,
                traverse_pictures=False,
                included_content_layers=(
                    None if layers is None else {ContentLayer(layer) for layer in layers}
                ),
            )
        ]

    def serialize(
        self,
        *,
        item: NodeItem | None = None,
        visited: set[str] | None = None,
        is_inline_scope: bool = False,
        **kwargs: Any,
    ) -> SerializationResult:
        """Serialize a subtree, adding the references it consumed to visited."""
        fenced = kwargs.pop("format_code_blocks", True)
        if kwargs:
            raise TypeError("Pass exporter options when constructing CarveDocSerializer")
        if visited is not None:
            if item is None or item.self_ref == self.doc.body.self_ref:
                if self.doc.body.self_ref in visited:
                    return SerializationResult()
            else:
                # A chunker passes the same set for every item of a document.
                if self._pass is None or self._pass[0] is not visited:
                    self._pass = (visited, self._written_by_owner(self._selected_nodes()))
                    self._snapshot = None
                if item.self_ref in self._pass[1]:
                    visited.add(item.self_ref)
                    return SerializationResult()
        if isinstance(item, CodeItem) and not fenced:
            # Docling's code chunkers parse the bare code and discard any other output.
            if visited is not None:
                visited.add(item.self_ref)
            layers = self.options.get("included_content_layers")
            layers = [ContentLayer.BODY] if layers is None else layers
            if item.content_layer not in {ContentLayer(layer) for layer in layers}:
                return SerializationResult()
            text = self._inline_text(item.text, item) if is_inline_scope else item.text
            return SerializationResult(text=text, spans=[Span(item=item)])
        if visited is None or self._pass is None or self._pass[0] is not visited:
            self.last_export = export_docling(self.doc, root=item, **self.options)
        else:
            self.last_export = self.export_in_pass(item)
        refs = {entry["ref"] for entry in self.last_export.provenance}
        nodes = self._selected_nodes(item)
        if visited is not None:
            visited.update(node.self_ref for node in nodes)
            visited.update(self._written_by_owner(nodes))
            if item is None or item.self_ref == self.doc.body.self_ref:
                visited.add(self.doc.body.self_ref)
        text = self.last_export.value
        if is_inline_scope:
            text = self._inline_text(text, item)
        return SerializationResult(
            text=text,
            spans=[
                Span(item=node)
                for node in nodes
                if isinstance(node, DocItem) and node.self_ref in refs
            ],
        )

    def export_in_pass(self, item: NodeItem) -> DoclingExport:
        """Export an item, checking and copying an unchanged document only once."""
        export = export_docling(self.doc, root=item, _snapshot=self._snapshot, **self.options)
        self._snapshot = export.document
        return export

    def _inline_text(self, text: str, item: NodeItem | None) -> str:
        text = text.replace("\r\n", "\n").replace("\r", "\n").rstrip("\n")
        if item is not None and _in_heading(item, self.doc):
            text = text.replace("\n", " ")
        return text

    def get_parts(self, item: NodeItem | None = None, **kwargs: Any) -> list[SerializationResult]:
        return [self.serialize(item=item, **kwargs)]

    @staticmethod
    def _inline(kind: str, text: str, **fields: Any) -> str:
        if not text:
            return ""
        node = {"type": kind, "children": [{"type": "text", "value": text}], **fields}
        ast = {
            "type": "document",
            "astVersion": "3.0",
            "children": [{"type": "paragraph", "children": [node]}],
        }
        return render_ast_json(json.dumps(ast)).rstrip("\n")

    def serialize_bold(self, text: str, **kwargs: Any) -> str:
        return self._inline("strong", text)

    def serialize_italic(self, text: str, **kwargs: Any) -> str:
        return self._inline("emphasis", text)

    def serialize_underline(self, text: str, **kwargs: Any) -> str:
        return self._inline("underline", text)

    def serialize_strikethrough(self, text: str, **kwargs: Any) -> str:
        return self._inline("strike", text)

    def serialize_subscript(self, text: str, **kwargs: Any) -> str:
        return self._inline("subscript", text)

    def serialize_superscript(self, text: str, **kwargs: Any) -> str:
        return self._inline("superscript", text)

    def serialize_hyperlink(self, text: str, hyperlink: Any, **kwargs: Any) -> str:
        return self._inline("link", text, href=str(hyperlink))

    def post_process(self, text: str, **kwargs: Any) -> str:
        return text

    def _references(self, refs: list) -> SerializationResult:
        results = [self.serialize(item=ref.resolve(self.doc)) for ref in refs]
        return SerializationResult(
            text="\n\n".join(result.text.rstrip("\n") for result in results),
            spans=[span for result in results for span in result.spans],
        )

    def serialize_captions(self, item: FloatingItem, **kwargs: Any) -> SerializationResult:
        return self._references(item.captions)

    def serialize_footnotes(self, item: FloatingItem, **kwargs: Any) -> SerializationResult:
        return self._references(item.footnotes)

    def serialize_annotations(self, item: DocItem, **kwargs: Any) -> SerializationResult:
        return self.serialize_meta(item, **kwargs)

    def serialize_meta(self, item: NodeItem, **kwargs: Any) -> SerializationResult:
        # The export report and original Docling JSON carry unsupported metadata.
        return SerializationResult()

    def get_excluded_refs(self, **kwargs: Any) -> set[str]:
        included = self.options.get("included_content_layers")
        if included is None:
            included = ["body"]
        return {
            item.self_ref
            for item, _ in self.doc.iterate_items(with_groups=True)
            if item.content_layer.value not in included
        } | self._written_by_owner(self._selected_nodes())

    def requires_page_break(self) -> bool:
        return False


class CarveSerializerProvider(BaseSerializerProvider):
    def __init__(self, **options: Any):
        self.options = options

    def get_serializer(self, doc: DoclingDocument) -> CarveDocSerializer:
        return CarveDocSerializer(doc, **self.options)
