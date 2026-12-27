"""Export Docling's document model directly to Carve source and provenance."""

from __future__ import annotations

from hashlib import sha256
from importlib.metadata import version
from io import BytesIO
import json
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from PIL import Image
from ._native import render_ast_json, ENGINE_VERSION, __version__


from .result import DoclingExport, DoclingExportError
from .validation import validate_document


_ROMAN = re.compile(r"(?=.)m{0,3}(cm|cd|d?c{0,3})(xc|xl|l?x{0,3})(ix|iv|v?i{0,3})")
_ROMAN_DIGITS = {"i": 1, "v": 5, "x": 10, "l": 50, "c": 100, "d": 500, "m": 1000}
# Carve list starts have at most nine digits.
_MAX_LIST_START = 999_999_999


def _decimal(marker: Optional[str]) -> Optional[int]:
    """The number of a plain decimal marker, unless it has more digits than any list needs."""
    if re.match(r"^\d+[.)]?$", marker or "") is None:
        return None
    number = 0
    for digit in marker.rstrip(".)\n"):
        number = number * 10 + int(digit)
        if number >= 10**18:
            return None
    return number


def _list_number(marker: Optional[str], style: str) -> Optional[int]:
    """The number a list marker stands for in a Carve ordered list style."""
    match = re.fullmatch(r"(\()?(\d+|[a-z]+|[A-Z]+)(?(1)\)|[.)]?)", marker or "")
    if match is None:
        return None
    text = match[2]
    if style == "1" or text.isdigit():
        return _decimal(text) if style == "1" else None
    if text.isupper() != style.isupper():
        return None
    text = text.lower()
    if style.lower() == "a":
        return ord(text) - ord("a") + 1 if len(text) == 1 else None
    if _ROMAN.fullmatch(text) is None:
        return None
    digits = [_ROMAN_DIGITS[letter] for letter in text]
    return sum(
        -digit if digit < following else digit for digit, following in zip(digits, [*digits[1:], 0])
    )


def _list_numbering(markers: List[Optional[str]]) -> Tuple[str, int]:
    """The style and start that the whole list follows, or decimal numbering."""
    # A lone letter other than i is alphabetic, as in Carve source.
    letters = "iaIA" if re.fullmatch(r"\(?[iI][.)]?", markers[0] or "") else "aiAI"
    for style in "1" + letters:
        start = _list_number(markers[0], style)
        if (
            start is not None
            and start <= _MAX_LIST_START
            and all(
                _list_number(marker, style) == number or not any(c.isalnum() for c in marker or "")
                for number, marker in enumerate(markers, start)
            )
        ):
            return style, start
    start = _decimal(markers[0])
    return "1", 1 if start is None or start > _MAX_LIST_START else start


def export_docling(
    document: Any,
    *,
    asset_dir: Optional[Path] = None,
    asset_prefix: str = "assets",
    strict: bool = False,
    max_table_cells: int = 100000,
    max_total_table_cells: int = 1000000,
    included_content_layers: Optional[Any] = None,
    max_items: int = 100000,
    max_diagnostics: int = 1000,
    max_asset_bytes: int = 16000000,
    max_image_pixels: int = 40000000,
    max_total_asset_bytes: int = 64000000,
    root: Optional[Any] = None,
    _snapshot: Optional[Dict[str, Any]] = None,
) -> DoclingExport:
    """Export headings, text, links, tables, and figures without Markdown.

    Images are returned as PNG bytes. Pass asset_dir to write them after strict
    checks pass; asset_prefix is their URL directory relative to the document.
    Requires docling-core on Python 3.10+.
    """
    try:
        from docling_core.types.doc import (
            PictureItem,
            TableItem,
            TextItem,
            GroupItem,
            InlineGroup,
            CodeItem,
            FloatingItem,
            RichTableCell,
            ContentLayer,
            ListGroup,
            ListItem,
        )
    except ImportError as exc:
        raise ImportError(
            "Install docling-carve on Python 3.10+ to export Docling documents"
        ) from exc
    if (
        isinstance(max_table_cells, bool)
        or not isinstance(max_table_cells, int)
        or max_table_cells < 1
    ):
        raise ValueError("max_table_cells must be a positive integer")
    if not isinstance(strict, bool):
        raise ValueError("strict must be boolean")
    if not isinstance(asset_prefix, str):
        raise ValueError("asset_prefix must be a string")
    if included_content_layers is not None and not isinstance(
        included_content_layers, (list, tuple, set)
    ):
        raise ValueError("included_content_layers must be a collection of layer names")
    if not re.fullmatch(r"[A-Za-z0-9._/-]*", asset_prefix):
        raise ValueError("asset_prefix must contain URL path characters only")
    if (
        asset_prefix.startswith(("/", "\\"))
        or ":" in asset_prefix
        or any(p == ".." for p in asset_prefix.replace("\\", "/").split("/"))
    ):
        raise ValueError("asset_prefix must be a relative URL directory")
    asset_prefix = Path(asset_prefix).as_posix() if asset_prefix else ""
    if asset_prefix == ".":
        asset_prefix = ""
    # A snapshot from an earlier export shows that the document passed this check.
    if _snapshot is None:
        validate_document(document, max_items=max_items)
    for label, limit in (
        ("max_total_table_cells", max_total_table_cells),
        ("max_diagnostics", max_diagnostics),
        ("max_asset_bytes", max_asset_bytes),
        ("max_image_pixels", max_image_pixels),
        ("max_total_asset_bytes", max_total_asset_bytes),
    ):
        if (
            isinstance(limit, bool)
            or not isinstance(limit, int)
            or limit < (0 if label == "max_diagnostics" else 1)
        ):
            raise ValueError(label + " has an invalid limit")
    total_diagnostics = 0
    diagnostics: List[Dict[str, Any]] = []
    provenance: List[Dict[str, Any]] = []
    assets: Dict[str, bytes] = {}
    total_asset_bytes = 0
    blocks: List[Dict[str, Any]] = []
    layers = (
        {ContentLayer.BODY}
        if included_content_layers is None
        else {ContentLayer(layer) for layer in included_content_layers}
    )
    items = list(
        document.iterate_items(
            root=root, with_groups=True, traverse_pictures=False, included_content_layers=layers
        )
    )
    for item, _ in items:
        if isinstance(item, TableItem):
            rows, cols = item.data.num_rows, item.data.num_cols
            if rows < 1 or cols < 1 or rows * cols > max_table_cells:
                raise ValueError(
                    item.self_ref + ": table dimensions must be positive and within max_table_cells"
                )
    total_table_cells = sum(
        max(0, item.data.num_rows) * max(0, item.data.num_cols)
        for item, _ in items
        if isinstance(item, TableItem)
    )
    if total_table_cells > max_total_table_cells:
        raise ValueError("Document exceeds max_total_table_cells")
    captions = {
        ref.cref for item, _ in items if isinstance(item, FloatingItem) for ref in item.captions
    }
    consumed = set(captions)
    if root is not None:
        consumed.discard(root.self_ref)
    for candidate, _ in items:
        if isinstance(candidate, TableItem):
            for cell in candidate.data.table_cells:
                if isinstance(cell, RichTableCell):
                    consumed.update(
                        node.self_ref
                        for node, _ in document.iterate_items(
                            root=cell.ref.resolve(document),
                            with_groups=True,
                            traverse_pictures=False,
                            included_content_layers=layers,
                        )
                    )

    def diagnostic(item: Any, code: str, message: str, path: Optional[str] = None) -> None:
        nonlocal total_diagnostics
        total_diagnostics += 1
        if len(diagnostics) < max_diagnostics:
            diagnostics.append(
                {"code": code, "ref": item.self_ref, "path": path, "message": message}
            )

    def text_nodes(item: Any, text: Optional[str] = None) -> List[Dict[str, Any]]:
        value = item.text if text is None else text
        # Carve cannot spell whitespace that touches a soft break; the writer would emit
        # it and fmt would drop it.
        lines = re.sub(r"\r\n?", "\n", value).split("\n")
        lines[1:] = [line.lstrip(" \t") for line in lines[1:]]
        lines[:-1] = [line.rstrip(" \t") for line in lines[:-1]]
        value = "\n".join(lines)
        normalized = re.sub(r"\n{2,}", " ", value)
        if normalized != value:
            diagnostic(
                item,
                "text-linebreaks-normalized",
                "Blank lines inside one text item became spaces.",
            )
        if not normalized:
            return []
        # Text holds no line break; a break between lines is a soft_break node.
        nodes: List[Dict[str, Any]] = []
        for index, line in enumerate(normalized.split("\n")):
            if index:
                nodes.append({"type": "soft_break"})
            if line:
                nodes.append({"type": "text", "value": line})
        formatting = getattr(item, "formatting", None)
        if formatting:
            mapping = [
                ("bold", "strong"),
                ("italic", "emphasis"),
                ("underline", "underline"),
                ("strikethrough", "strike"),
            ]
            for key, kind in mapping:
                if getattr(formatting, key, False):
                    nodes = [{"type": kind, "children": nodes}]
            script = getattr(getattr(formatting, "script", None), "value", None)
            if script in ("sub", "super"):
                nodes = [
                    {"type": "subscript" if script == "sub" else "superscript", "children": nodes}
                ]
        link = getattr(item, "hyperlink", None)
        if link is not None:
            nodes = [{"type": "link", "href": str(link), "children": nodes}]
        return nodes

    def trim_edge(nodes: List[Dict[str, Any]], end: int) -> None:
        while nodes:
            node = nodes[end]
            if node["type"] == "text":
                node["value"] = (
                    node["value"].lstrip(" \t\n") if end == 0 else node["value"].rstrip("\n")
                )
                if node["value"]:
                    return
            elif node["type"] == "soft_break":
                pass
            elif "children" in node:
                trim_edge(node["children"], end)
                if node["children"]:
                    return
            else:
                return
            nodes.pop(end)

    def inline_runs(
        group: Any, path: str, sources: List[Any], heading: Any = None
    ) -> List[Dict[str, Any]]:
        """Consume an inline group, adding each contributing text item to sources."""
        nodes: List[Dict[str, Any]] = []
        joined = False
        for child, _ in document.iterate_items(
            root=group,
            with_groups=True,
            traverse_pictures=False,
            included_content_layers=layers,
        ):
            consumed.add(child.self_ref)
            if isinstance(child, TextItem):
                text = child.text
                if heading is not None:
                    text = re.sub(r"\r\n|[\r\n]", " ", text)
                    joined = joined or text != child.text
                run = text_nodes(child, text)
                if run:
                    sources.append(child)
                nodes.extend(run)
                if child.label.value not in ("text", "paragraph", "caption"):
                    diagnostic(
                        child,
                        "inline-role-flattened",
                        "Inline text role became a formatted text run.",
                        path,
                    )
            elif not isinstance(child, GroupItem):
                diagnostic(
                    child,
                    "inline-item-dropped",
                    "Non-text inline item is not represented in the paragraph.",
                    path,
                )
        if joined:
            diagnostic(
                heading,
                "heading-linebreaks-normalized",
                "Heading line breaks became spaces in native source.",
                path,
            )
        return nodes

    def heading_group(item: Any) -> Any:
        """The leading inline group that holds the text of a rich heading."""
        if item.text.strip() or not item.children:
            return None
        child = item.children[0].resolve(document)
        return child if isinstance(child, InlineGroup) and child.content_layer in layers else None

    def normalize_breaks(item: Any, nodes: List[Dict[str, Any]]) -> None:
        """Apply the text_nodes line break rules across a sequence of runs."""
        leaves: List[Dict[str, Any]] = []

        def collect(children: List[Dict[str, Any]]) -> None:
            for node in children:
                if "children" in node:
                    collect(node["children"])
                else:
                    leaves.append(node)

        def prune(children: List[Dict[str, Any]]) -> None:
            for node in children:
                if "children" in node:
                    prune(node["children"])
            children[:] = [
                node
                for node in children
                if node["type"] == "soft_break" or node.get("children") or node.get("value")
            ]

        collect(nodes)
        breaks: List[Dict[str, Any]] = []
        merged = False
        for index, leaf in enumerate(leaves):
            if leaf["type"] == "soft_break":
                if not breaks:
                    for position in range(index - 1, -1, -1):
                        previous = leaves[position]
                        if previous["type"] != "text":
                            break
                        previous["value"] = previous["value"].rstrip(" \t")
                        if previous["value"]:
                            break
                breaks.append(leaf)
            elif breaks:
                leaf["value"] = leaf["value"].lstrip(" \t")
                if leaf["value"]:
                    breaks = []
            if len(breaks) > 1:
                breaks[0].update(type="text", value=" ")
                leaf.update(type="text", value="")
                merged = True
        prune(nodes)
        if merged:
            diagnostic(
                item,
                "text-linebreaks-normalized",
                "Blank lines across inline text runs became spaces.",
            )

    def formula_block(item: Any, path: str, nested: bool) -> Optional[Dict[str, Any]]:
        def paragraph(value: str) -> Dict[str, Any]:
            block: Dict[str, Any] = {
                "type": "paragraph",
                "children": [{"type": "math", "display": True, "value": value}],
            }
            # C2-B-198: the math role needs a display span that closes on its line.
            if "\n" not in value:
                block["role"] = "math"
            return block

        def trim(line: str) -> str:
            trimmed = line.strip(" \t\n")
            # A backslash before the removed space is a TeX control space.
            slashes = len(trimmed) - len(trimmed.rstrip("\\"))
            following = line.lstrip(" \t\n")[len(trimmed) :][:1]
            return trimmed + " " if slashes % 2 and following in (" ", "\t") else trimmed

        source = re.sub(r"\r\n?", "\n", item.text)
        if "\n" not in source:
            return paragraph(source)
        lines = [trim(line) for line in source.split("\n")]
        value = "\n".join(line for line in lines if line)
        block = paragraph(value)
        probe: Dict[str, Any] = block
        if nested:
            # A line can open a block inside a list item that it cannot open in a paragraph.
            probe = {
                "type": "list",
                "marker": {"kind": "bullet", "char": "-"},
                "spacing": "tight",
                "children": [{"type": "list_item", "children": [block]}],
            }
        try:
            render_ast_json(
                json.dumps({"type": "document", "astVersion": "3.0", "children": [probe]})
            )
        except ValueError:
            # A TeX comment would swallow the lines joined after it.
            uncommented = (re.sub(r"(?<!\\)((?:\\\\)*)%.*", r"\1", line) for line in lines)
            value = " ".join(trim(line) for line in uncommented if trim(line))
            if not value:
                diagnostic(
                    item,
                    "empty-formula-omitted",
                    "Empty formula has no native math spelling and was omitted.",
                )
                return None
            block = paragraph(value)
        if value != trim(source):
            diagnostic(
                item,
                "formula-linebreaks-normalized",
                "Formula lines were trimmed or joined for native source.",
                path,
            )
        return block

    def visible(nodes: List[Dict[str, Any]]) -> bool:
        return any(
            visible(node["children"])
            if "children" in node
            else node["type"] not in ("text", "soft_break")
            or bool(node.get("value", "").strip(" \t\n"))
            for node in nodes
        )

    def selected_captions(item: Any) -> List[Any]:
        resolved = [ref.resolve(document) for ref in item.captions]
        return [caption for caption in resolved if caption.content_layer in layers]

    def caption_nodes(item: Any) -> List[Dict[str, Any]]:
        nodes: List[Dict[str, Any]] = []
        for caption in selected_captions(item):
            if nodes:
                nodes.append({"type": "text", "value": " "})
            value = re.sub(r"\r\n|[\r\n]", " ", caption.text)
            if value != caption.text:
                diagnostic(
                    caption,
                    "caption-linebreaks-normalized",
                    "Caption line breaks became spaces in native source.",
                )
            nodes.extend(text_nodes(caption, value))
        trim_edge(nodes, 0)
        return nodes if visible(nodes) else []

    def has_excluded_content(root: Any, seen: set[str]) -> bool:
        for node, _ in document.iterate_items(
            root=root,
            with_groups=True,
            traverse_pictures=True,
            included_content_layers=set(ContentLayer),
        ):
            if node.self_ref in seen:
                continue
            seen.add(node.self_ref)
            if node.content_layer not in layers:
                return True
            linked = list(node.captions) if isinstance(node, FloatingItem) else []
            if isinstance(node, TableItem):
                linked += [c.ref for c in node.data.table_cells if isinstance(c, RichTableCell)]
            if any(has_excluded_content(ref.resolve(document), seen) for ref in linked):
                return True
        return False

    def inline_owner(node: Any) -> Optional[str]:
        """The outermost inline group that directly holds a text run."""
        owner = None
        # Parent references are not validated, so a cycle must end the walk.
        visited: set[str] = set()
        while node.parent is not None and node.parent.cref not in visited:
            visited.add(node.parent.cref)
            node = node.parent.resolve(document)
            if not isinstance(node, InlineGroup):
                break
            owner = node.self_ref
        return owner

    def cell_text(cell: Any, sources: List[Any], seen: set[str]) -> str:
        """Flatten a cell to text, adding each contributing item to sources."""
        if not isinstance(cell, RichTableCell):
            return cell.text
        root = cell.ref.resolve(document)
        parts: List[str] = []
        previous_owner: Optional[str] = None
        for node, _ in document.iterate_items(
            root=root,
            with_groups=True,
            traverse_pictures=False,
            included_content_layers=layers,
        ):
            if node.self_ref in seen:
                continue
            seen.add(node.self_ref)
            if isinstance(node, TextItem):
                sources.append(node)
                owner = inline_owner(node)
                if owner is not None and owner == previous_owner:
                    parts[-1] += node.text
                else:
                    parts.append(node.text)
                previous_owner = owner
            if isinstance(node, FloatingItem):
                if isinstance(node, TableItem):
                    previous_owner = None
                    sources.append(node)
                for caption in selected_captions(node):
                    if caption.self_ref not in seen:
                        seen.add(caption.self_ref)
                        sources.append(caption)
                        parts.append(caption.text)
                        previous_owner = None
                if not isinstance(node, TableItem):
                    continue
                parts.extend(
                    cell_text(nested, sources, seen)
                    for nested in sorted(
                        node.data.table_cells,
                        key=lambda c: (c.start_row_offset_idx, c.start_col_offset_idx),
                    )
                )
        value = " ".join(part for part in parts if part)
        if value.strip():
            return value
        # The supplied text covers every layer, so it may only stand in when nothing is excluded.
        return "" if has_excluded_content(root, set()) else cell.text

    def cell_content(value: str) -> List[Dict[str, Any]]:
        text = [{"type": "text", "value": value}] if value else []
        return [{"type": "cell_paragraph", "children": text}]

    def caption_block(nodes: List[Dict[str, Any]]) -> Dict[str, Any]:
        return {"type": "caption", "children": [{"type": "paragraph", "children": nodes}]}

    def table(item: Any, path: str) -> Dict[str, Any]:
        provenance_start = len(provenance)
        table_diagnostic_start = len(diagnostics)
        data = item.data
        nr, nc = data.num_rows, data.num_cols
        if nr < 1 or nc < 1 or nr * nc > max_table_cells:
            raise ValueError(
                "%s: table dimensions must be positive and within max_table_cells" % item.self_ref
            )
        grid: List[List[Optional[Dict[str, Any]]]] = [[None for _ in range(nc)] for _ in range(nr)]
        for cell in data.table_cells:
            r0, r1 = cell.start_row_offset_idx, cell.end_row_offset_idx
            c0, c1 = cell.start_col_offset_idx, cell.end_col_offset_idx
            if not (0 <= r0 < r1 <= nr and 0 <= c0 < c1 <= nc):
                raise ValueError("%s: cell is outside the table" % item.self_ref)
            if r1 - r0 != cell.row_span or c1 - c0 != cell.col_span:
                raise ValueError("%s: inconsistent cell span and offsets" % item.self_ref)
            sources: List[Any] = []
            value = cell_text(cell, sources, set())
            cell_path = "%s/rows/%d/cells/%d" % (path, r0, c0)
            if isinstance(cell, RichTableCell):
                for node in sources:
                    provenance.append(
                        {
                            "path": cell_path,
                            "ref": node.self_ref,
                            "role": "rich-cell-text",
                            "pages": [prov.model_dump(mode="json") for prov in node.prov],
                        }
                    )
                diagnostic(
                    item, "block-cell-flattened", "Rich cell blocks became inline text.", cell_path
                )
            if "\n" in value or "\r" in value:
                value = re.sub(r"\r\n|[\r\n]", " ", value)
                diagnostic(
                    item,
                    "cell-linebreaks-normalized",
                    "Cell line breaks became spaces in native source.",
                    cell_path,
                )
            value = value.strip(" \t")
            origin: Dict[str, Any] = {
                "type": "table_cell",
                "header": cell.column_header or cell.row_header,
                "children": cell_content(value),
            }
            # C2-B-172: no row joins below a cell that spans columns, so such a cell keeps its column span.
            both_axes = cell.row_span > 1 and cell.col_span > 1
            if cell.row_span > 1 and not both_axes:
                origin["rowspan"] = cell.row_span
            if cell.col_span > 1:
                origin["colspan"] = cell.col_span
            if both_axes:
                diagnostic(
                    item,
                    "cell-rowspan-dropped",
                    "A cell spanning rows and columns keeps only its column span in native source.",
                    cell_path,
                )
            if cell.row_section:
                diagnostic(
                    item,
                    "row-section-flattened",
                    "Row-section role is not represented in source.",
                    cell_path,
                )
            if cell.fillable:
                diagnostic(
                    item,
                    "fillable-cell-flattened",
                    "Fillable-cell behavior is not represented in source.",
                    cell_path,
                )
            for r in range(r0, r1):
                for c in range(c0, c1):
                    if grid[r][c] is not None:
                        raise ValueError("%s: overlapping table cells" % item.self_ref)
                    grid[r][c] = (
                        origin
                        if (r, c) == (r0, c0)
                        else {"type": "table_cell", "header": False, "children": cell_content("")}
                        if both_axes and r > r0
                        else {
                            "type": "table_cell",
                            "header": False,
                            "span": "colspan" if r == r0 else "rowspan",
                            "children": [],
                        }
                    )
            if cell.bbox is not None:
                entry = {
                    "path": cell_path,
                    "ref": item.self_ref,
                    "bbox": cell.bbox.model_dump(mode="json"),
                    "pages": [],
                }
                if len(item.prov) == 1:
                    entry["page_no"] = item.prov[0].page_no
                    entry["pages"] = [{"page_no": item.prov[0].page_no, "bbox": entry["bbox"]}]
                else:
                    diagnostic(
                        item,
                        "cell-page-ambiguous",
                        "Cell bounding box has no unique page association.",
                        cell_path,
                    )
                provenance.append(entry)
        caption = caption_nodes(item)
        rows = [
            {
                "type": "table_row",
                "children": [
                    cell
                    if cell is not None
                    else {"type": "table_cell", "header": False, "children": cell_content("")}
                    for cell in row
                ],
            }
            for row in grid
        ]
        # The leading all-header rows form a table_head; other rows form a table_body.
        head = 0
        while head < len(rows) and all(
            cell["header"] or cell.get("span") for cell in rows[head]["children"]
        ):
            head += 1
        # C2-B-174: no span crosses from the head into the body.
        while head and any(
            index + cell.get("rowspan", 1) > head
            for index in range(head)
            for cell in rows[index]["children"]
        ):
            head -= 1
        groups = []
        if head:
            groups.append({"type": "table_head", "children": rows[:head]})
        if head < len(rows):
            groups.append({"type": "table_body", "children": rows[head:]})
        for entry in provenance[provenance_start:] + diagnostics[table_diagnostic_start:]:
            entry_path = entry.get("path")
            if entry_path and entry_path.startswith(path + "/rows/"):
                row, _, column = entry_path[len(path + "/rows/") :].partition("/cells/")
                group, index = (
                    (0, int(row)) if int(row) < head else (int(bool(head)), int(row) - head)
                )
                entry["path"] = path + "/children/%d/children/%d/children/%s" % (
                    group,
                    index,
                    column,
                )
        result: Dict[str, Any] = {
            "type": "table",
            "columns": [{"type": "table_column"} for _ in range(nc)],
            "children": groups,
        }
        if caption:
            result["caption"] = caption_block(caption)
        return result

    contexts: List[Dict[str, Any]] = []
    list_items: List[Dict[str, Any]] = []
    for item, depth in items:
        while contexts and depth <= contexts[-1]["depth"]:
            contexts.pop()
        if item.self_ref in consumed:
            continue
        destination = (
            contexts[-1]["children"] if contexts and contexts[-1]["kind"] == "item" else blocks
        )
        destination_path = (
            contexts[-1]["path"] + "/children"
            if contexts and contexts[-1]["kind"] == "item"
            else "/children"
        )
        managed_list_item = (
            isinstance(item, ListItem) and contexts and contexts[-1]["kind"] == "list"
        )
        if managed_list_item:
            owner = contexts[-1]
            item_path = owner["path"] + "/children/%d" % len(owner["node"]["children"])
            list_item: Dict[str, Any] = {"type": "list_item", "children": []}
            list_items.append(list_item)
            owner["node"]["children"].append(list_item)
            contexts.append(
                {
                    "kind": "item",
                    "depth": depth,
                    "path": item_path,
                    "children": list_item["children"],
                }
            )
            destination = list_item["children"]
            destination_path = item_path + "/children"
            marker = re.match(r"^(\d+)[.)]?$", item.marker or "")
            expected = owner["start"] + len(owner["node"]["children"]) - 1
            numbered = item.enumerated and any(c.isalnum() for c in item.marker or "")
            if (
                item.enumerated != owner["ordered"]
                or marker
                and _decimal(marker[0]) != expected
                or numbered
                and not marker
                and _list_number(item.marker, owner["style"]) != expected
            ):
                diagnostic(
                    item,
                    "list-numbering-normalized",
                    "List numbering uses one consecutive marker sequence.",
                    item_path,
                )
            provenance.append(
                {
                    "path": item_path,
                    "ref": item.self_ref,
                    "pages": [v.model_dump(mode="json") for v in item.prov],
                    "depth": depth,
                }
            )
        if isinstance(item, ListGroup):
            resolved = [ref.resolve(document) for ref in item.children]
            children = [
                child
                for child in resolved
                if child.content_layer in layers and child.self_ref not in consumed
            ]
            if resolved and not children:
                continue
            if children and all(isinstance(child, ListItem) for child in children):
                ordered = children[0].enumerated
                style, start = (
                    _list_numbering([child.marker for child in children]) if ordered else ("1", 1)
                )
                list_path = destination_path + "/%d" % len(destination)
                marker_field: Dict[str, str | int] = (
                    {"kind": "ordered", "style": style, "delimiter": "."}
                    if ordered
                    else {"kind": "bullet", "char": "-"}
                )
                if ordered and start != 1:
                    marker_field["start"] = start
                node = {"type": "list", "marker": marker_field, "spacing": "tight", "children": []}
                destination.append(node)
                contexts.append(
                    {
                        "kind": "list",
                        "depth": depth,
                        "path": list_path,
                        "node": node,
                        "start": start,
                        "ordered": ordered,
                        "style": style,
                    }
                )
                provenance.append(
                    {"path": list_path, "ref": item.self_ref, "pages": [], "depth": depth}
                )
                if getattr(item, "meta", None):
                    diagnostic(
                        item,
                        "metadata-not-exported",
                        "List metadata is retained in the input sidecar.",
                        list_path,
                    )
                continue
            if not children:
                diagnostic(
                    item, "empty-list-omitted", "Empty list has no source items and was omitted."
                )
                continue
        if isinstance(item, GroupItem) and not isinstance(item, InlineGroup):
            if getattr(item, "meta", None):
                diagnostic(
                    item, "metadata-not-exported", "Group metadata is not represented in source."
                )
            if item.self_ref != document.body.self_ref:
                diagnostic(
                    item,
                    "group-flattened",
                    "Group nesting is flattened; children remain in reading order.",
                )
            continue
        path = destination_path + "/%d" % len(destination)
        diagnostic_start = len(diagnostics)
        pages = [prov.model_dump(mode="json") for prov in getattr(item, "prov", [])]
        block: Optional[Dict[str, Any]] = None
        inline_sources: List[Any] = []
        if isinstance(item, InlineGroup):
            inline = inline_runs(item, path, inline_sources)
            normalize_breaks(item, inline)
            block = {"type": "paragraph", "children": inline} if inline else None
        elif isinstance(item, TableItem):
            block = table(item, path)
        elif isinstance(item, PictureItem):
            try:
                image = item.get_image(document)
            except Image.DecompressionBombError as error:
                raise ValueError("Image exceeds safe decoding dimensions") from error
            except (OSError, ValueError, KeyError, IndexError):
                image = None
            if image is None:
                diagnostic(
                    item,
                    "image-unavailable",
                    "Figure image is unavailable; caption text remains.",
                    path,
                )
                block = {"type": "paragraph", "children": caption_nodes(item)}
            else:
                if image.width * image.height > max_image_pixels:
                    raise ValueError("Image exceeds max_image_pixels")
                buffer = BytesIO()
                if image.mode not in ("1", "L", "LA", "P", "RGB", "RGBA", "I", "I;16"):
                    image = image.convert("RGB")
                    diagnostic(
                        item,
                        "image-mode-converted",
                        "Image color mode was converted to RGB for PNG output.",
                        path,
                    )
                image.save(buffer, format="PNG")
                payload = buffer.getvalue()
                if len(payload) > max_asset_bytes:
                    raise ValueError("Figure exceeds max_asset_bytes")
                name = "figure-%s.png" % sha256(payload).hexdigest()
                if name not in assets:
                    assets[name] = payload
                    total_asset_bytes += len(payload)
                if total_asset_bytes > max_total_asset_bytes:
                    raise ValueError("Images exceed max_total_asset_bytes")
                caption_children = caption_nodes(item)
                alt = " ".join(
                    re.sub(r"\r\n|[\r\n]", " ", caption.text) for caption in selected_captions(item)
                )
                target = {
                    "type": "image",
                    "src": asset_prefix.rstrip("/") + "/" + name if asset_prefix else name,
                    "alt": alt,
                }
                block = {"type": "paragraph", "role": "image", "children": [target]}
                if caption_children:
                    block["caption"] = caption_block(caption_children)
        elif isinstance(item, TextItem):
            label = item.label.value
            if label in ("title", "section_header"):
                level = getattr(item, "level", 1)
                if level > 6:
                    diagnostic(
                        item,
                        "heading-level-clamped",
                        "Heading levels above six become level six.",
                        path,
                    )
                heading_text = item.text
                if "\n" in heading_text or "\r" in heading_text:
                    heading_text = re.sub(r"\r\n|[\r\n]", " ", heading_text)
                    diagnostic(
                        item,
                        "heading-linebreaks-normalized",
                        "Heading line breaks became spaces in native source.",
                        path,
                    )
                group = heading_group(item)
                if group is not None:
                    heading_nodes = inline_runs(group, path, inline_sources, item)
                else:
                    heading_nodes = text_nodes(item, heading_text) if heading_text.strip() else []
                if not visible(heading_nodes):
                    diagnostic(
                        item,
                        "empty-heading-omitted",
                        "An empty heading has no source content.",
                        path,
                    )
                block = {
                    "type": "heading",
                    "level": min(level, 6),
                    "children": heading_nodes,
                }
            elif label == "code":
                # C2-A-045: the value holds the final line break.
                value = re.sub(r"\r\n?", "\n", item.text)
                value = value if not value or value.endswith("\n") else value + "\n"
                block = {"type": "code_block", "value": value}
                syntax = str(
                    getattr(getattr(item, "code_language", None), "value", "") or ""
                ).lower()
                if syntax and syntax != "unknown":
                    block["syntax"] = syntax
                if isinstance(item, CodeItem) and item.captions:
                    caption = caption_nodes(item)
                    if caption:
                        block["caption"] = caption_block(caption)
            elif label == "formula" and not item.text.strip():
                diagnostic(
                    item,
                    "empty-formula-omitted",
                    "Empty formula has no native math spelling and was omitted.",
                )
            elif label == "formula":
                block = formula_block(item, path, destination is not blocks)
            else:
                block = {"type": "paragraph", "children": text_nodes(item)}
                if label not in ("text", "paragraph", "caption") and not managed_list_item:
                    diagnostic(
                        item, "item-role-flattened", "%s role became a paragraph." % label, path
                    )
        else:
            diagnostic(
                item,
                "unsupported-item",
                "Unsupported item %s; inspect its source reference." % type(item).__name__,
            )
        if block is not None and block.get("type") in ("paragraph", "heading"):
            # A line cannot start with whitespace, and a paragraph cannot start or end with a soft break.
            trim_edge(block["children"], 0)
            trim_edge(block["children"], -1)
        if (
            block is not None
            and block.get("type") in ("paragraph", "heading")
            and not visible(block.get("children", []))
        ):
            block = None
        if block is None:
            for entry in diagnostics[diagnostic_start:]:
                if entry.get("path") == path:
                    entry["path"] = None
        if block is not None:
            destination.append(block)
            if isinstance(item, FloatingItem):
                for caption_item in selected_captions(item):
                    provenance.append(
                        {
                            "path": path,
                            "ref": caption_item.self_ref,
                            "role": "caption",
                            "pages": [prov.model_dump(mode="json") for prov in caption_item.prov],
                        }
                    )
            for source in inline_sources:
                source_pages = [prov.model_dump(mode="json") for prov in source.prov]
                pages.extend(source_pages)
                provenance.append(
                    {
                        "path": path,
                        "ref": source.self_ref,
                        "role": "inline-text",
                        "pages": source_pages,
                    }
                )
            provenance.append({"path": path, "ref": item.self_ref, "pages": pages, "depth": depth})
        if isinstance(item, FloatingItem):
            for key in ("footnotes", "references"):
                if getattr(item, key, None):
                    diagnostic(
                        item,
                        "floating-association-not-exported",
                        "%s associations are not represented in source." % key,
                        path if block else None,
                    )
        for key in ("meta", "comments"):
            if getattr(item, key, None):
                diagnostic(
                    item,
                    "metadata-not-exported",
                    "%s metadata is not represented in source." % key,
                    path if block else None,
                )

    for list_item in list_items:
        if not list_item["children"]:
            # C2-B-145: an empty list item is spelled with an empty comment.
            list_item["children"].append({"type": "comment", "form": "line", "value": ""})

    ast = {"type": "document", "astVersion": "3.0", "children": blocks}
    value = render_ast_json(json.dumps(ast, ensure_ascii=False))
    result = DoclingExport(
        value=value,
        ast=ast,
        diagnostics=diagnostics,
        provenance=provenance,
        assets=assets,
        source={
            "name": document.name,
            "origin": document.origin.model_dump(mode="json") if document.origin else None,
        },
        asset_prefix=asset_prefix,
        total_diagnostics=total_diagnostics,
        max_diagnostics=max_diagnostics,
        document=document.model_dump(mode="json", by_alias=True, exclude_none=True, round_trip=True)
        if _snapshot is None
        else _snapshot,
        versions={
            "carve": ENGINE_VERSION,
            "docling-carve": __version__,
            "docling-core": version("docling-core"),
        },
    )
    if strict and total_diagnostics:
        raise DoclingExportError(result)
    if asset_dir is not None and assets:
        destination = Path(asset_dir)
        destination.mkdir(parents=True, exist_ok=True)
        for name, payload in assets.items():
            target = destination / name
            if target.is_symlink():
                raise ValueError("Asset output must not replace a symlink")
            target.write_bytes(payload)
    return result
