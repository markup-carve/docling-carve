# Python API

`export_docling(document, **options)` returns a `DoclingExport`. `export_json(payload, **options)` validates and loads Docling JSON before calling the same exporter. Neither function runs OCR or downloads extraction models.

`export_json(payload)` accepts a Docling JSON object, string, or bytes. `CarveDocSerializer` and `CarveSerializerProvider` implement Docling's serializer interfaces.

## Export options

| Option | Default | Purpose |
| --- | --- | --- |
| `strict` | `False` | Raise `DoclingExportError` when any diagnostic occurs |
| `included_content_layers` | body | Select body, furniture, background, invisible, or notes; also applies to captions and rich table cells |
| `asset_prefix` | `assets` | Relative URL directory used in source and report |
| `asset_dir` | `None` | Write PNG assets after successful export |
| `max_items` | 100000 | Bound document ownership nodes |
| `max_table_cells` | 100000 | Bound each table's rectangular grid |
| `max_total_table_cells` | 1000000 | Bound all selected table grids before allocation |
| `max_diagnostics` | 1000 | Bound retained entries; total count remains available |
| `max_image_pixels` | 40000000 | Bound image dimensions |
| `max_asset_bytes` | 16000000 | Bound each generated PNG |
| `max_total_asset_bytes` | 64000000 | Bound all generated assets |

JSON loading also accepts `asset_root`, `max_input_bytes` (64000000). A local image reference can be a `file://` URI or a plain path and must resolve inside `asset_root`; relative paths start at `asset_root`. Remote images are rejected. Embedded images are checked before Docling decodes them. Document ownership depth is limited to 128 levels.

`result.value` contains source, `result.ast` the converted AST, `result.provenance` references to Docling items and available page geometry, and `result.assets` PNG bytes indexed by content hash. Provenance paths address the converted AST; they are not byte offsets in the emitted source. `result.document` is a Docling snapshot. Object input omits computed fields such as regenerated table grids; stored fields remain available. JSON input preserves its original fields before validated local images are hydrated.

`result.to_dict(include_assets=True)` embeds asset bytes as base64. `include_document=True` includes the source snapshot. The default report includes asset metadata and the converted AST. Reports follow [schema version 1](../python/docling_carve/schemas/report-v1.json).

Reports always set `complete: false`. Conversion checks reading order, nested lists, formatting, table geometry, captions, assets, and available provenance. It cannot establish extraction accuracy, preserve visual layout, or verify downstream rendering. Unsupported roles and normalizations produce diagnostics. The original Docling snapshot retains information outside the Carve mapping.

`result.write_bundle(directory)` stages the artifacts and renames the directory into place. `overwrite=True` only replaces a managed bundle with no unrelated files. `include_document=False` omits the snapshot. `DoclingExportError.result` retains the refused report; strict mode writes no assets.

## Serializer integration

```python
from docling_carve import CarveSerializerProvider

serializer = CarveSerializerProvider(strict=True).get_serializer(document)
serialized = serializer.serialize()
print(serialized.text)
report = serializer.last_export
```

`CarveDocSerializer(doc=document, **options)` also supports `serialize(item=node)` for a subtree. Serialization spans identify exported Docling items, including the text runs of inline groups. Docling's `HierarchicalChunker` can use the provider: `serialize()` accepts their `visited` set and `is_inline_scope` flag, and adds every consumed reference to `visited`. A caption passed with `visited` returns no text because its table, picture, or code block writes it, and so does the content of a rich table cell. `format_code_blocks=False`, which Docling's code chunking passes, returns the bare code without its caption. Calls that share a `visited` set check and copy the document once, so do not change the document during such a pass. `get_parts()` returns one result for the requested subtree; it does not create chunk boundaries. Metadata serialization returns no source text, while the export report and snapshot retain the unsupported metadata context.

### Token-aware chunks

```python
from docling_carve.chunking import CarveHybridChunker

chunker = CarveHybridChunker(tokenizer=tokenizer)
for chunk in chunker.chunk(document):
    print(chunker.contextualize(chunk))
```

`CarveHybridChunker` needs Docling's chunking dependencies: `pip install 'docling-core[chunking]'`. It takes the options of Docling's `HybridChunker` and uses `CarveSerializerProvider()` unless `serializer_provider` is set. Do not pass the provider to `HybridChunker` itself: it writes the items of a chunk one by one, so it turns the runs of an inline group into paragraphs and repeats nested lists.

A chunk above the token limit splits between the top-level items of a list, which keep their numbers, or between its blocks. A single item, paragraph, table, or code block that is still too long is split as plain text, which can cut through markup.

`CarveHybridChunker` writes chunks for every layer in the provider's `included_content_layers`. Docling's own chunkers visit only the body layer for serializers of other packages, so with them the option does not add chunks from other layers.

## Extraction

```python
from docling_carve.extraction import convert_document

result = convert_document("report.pdf", pdf_pipeline="native", ocr=False)
```

Install the `extract` extra. The standard PDF pipeline runs Docling's OCR/layout pipeline and may download models on first use. The native PDF pipeline uses the document's text layer and does not OCR scanned text. Office and HTML inputs use Docling's corresponding backends. Conversion is serialized within a process because converters cache pipeline state.

`allow_url=True` permits explicit HTTP(S) downloads in the Python API and CLI. HTTP uploads and MCP extraction do not accept remote URLs. `max_pages` defaults to 1000; `max_input_bytes` defaults to 64000000. A custom `converter` may be passed for configured Docling pipelines.

## CLI limits

`convert` and `batch` expose `--max-input-bytes`, `--max-items`, `--max-table-cells`, `--max-total-table-cells`, `--max-image-pixels`, `--max-asset-bytes`, `--max-total-asset-bytes`, and `--max-diagnostics`. Defaults match the API table above. Extraction also accepts `--max-pages`. `serve --max-input-bytes` sets the streamed request ceiling; other server ceilings can be configured through the Python app factory.
