# Changelog

## [Unreleased]

## [0.2.2] - 2026-12-19

Docling exports are written by the Carve 0.2.3 native writer, and the native module picks up fixes for two dependency security advisories.

### Fixes

- Patch serde_json advisories RUSTSEC-2026-0649, RUSTSEC-2026-0650 and RUSTSEC-2026-0659. `render_ast_json` decodes caller-supplied JSON with the patched version ([#43](https://github.com/markup-carve/docling-carve/pull/43)).
- Patch pyo3 advisories RUSTSEC-2026-0176 and RUSTSEC-2026-0177 by building on pyo3 0.29 ([#43](https://github.com/markup-carve/docling-carve/pull/43)).
- Exports keep underlines that end in a tag or mention, literal hyphens between dashes, literal carets before hard breaks, and strong spans that only look like abbreviations. Brackets that could start an unintended footnote are escaped ([#43](https://github.com/markup-carve/docling-carve/pull/43)).

### Improvements

- Docling exports are built on [Carve 0.2.3](https://github.com/markup-carve/carve-rs/releases/tag/0.2.3). Formatter and render diagnostics point at the exact place in the source ([#43](https://github.com/markup-carve/docling-carve/pull/43)).

**Full Changelog**: https://github.com/markup-carve/docling-carve/compare/0.2.1...0.2.2

## [0.2.1] - 2026-12-15

Docling exports now return AST 3.0 when you request a document tree.

### Breaking

- Update consumers of `result.ast` and `--format ast-json` to accept `astVersion` `"3.0"` ([#37](https://github.com/markup-carve/docling-carve/pull/37)).

### Fixes

- The Python APIs and CLI now export ordered lists starting at 1 without a validation error ([#41](https://github.com/markup-carve/docling-carve/pull/41)).
- The native adapter uses the published Carve APIs for parsing, rendering, formatting, and reading trees. The container installs the matching package version ([#37](https://github.com/markup-carve/docling-carve/pull/37), [#38](https://github.com/markup-carve/docling-carve/pull/38)).

### Improvements

- Docling exports are built on [Carve 0.2.2](https://github.com/markup-carve/carve-rs/releases/tag/0.2.2) ([#39](https://github.com/markup-carve/docling-carve/pull/39)).
- The README links to the online documentation and shows build, package, and license badges. The interface guides include usage details ([#34](https://github.com/markup-carve/docling-carve/pull/34), [#35](https://github.com/markup-carve/docling-carve/pull/35), [#36](https://github.com/markup-carve/docling-carve/pull/36)).

**Full Changelog**: https://github.com/markup-carve/docling-carve/compare/0.2.0...0.2.1

## [0.2.0] - 2026-12-04

### Breaking

- Port to Carve 0.2: the native writer is the carve-rs 0.2 engine, `ENGINE_VERSION` is `0.2`, and `result.ast` and `--format ast-json` are AST 2.0 trees. Provenance and diagnostic paths follow the 2.0 tree: list items are `/children/N`, table cells `/children/G/children/R/children/C` (#24).
- Code, table and image captions are captions of the code block, table or image paragraph instead of a 0.1 `figure` node; the rendered HTML keeps its `<figure>` and `<figcaption>` (#24).

## [0.1.2] - 2026-11-12

Docling exports are written by the Carve 0.1.14 native writer, and whitespace Carve cannot spell no longer breaks the output.

### Fixes

- CRLF line breaks, spaces around breaks, leading paragraph whitespace and whitespace-only paragraphs are normalized before writing, so the output matches `ast.json` and the provenance paths (#18).

### Improvements

- The native writer uses the published carve-lang 0.1.14. A fence run after a soft break is now escaped, and an empty list item is written as `- {empty}` (#19, #20, #22).

**Full Changelog**: https://github.com/markup-carve/docling-carve/compare/0.1.1...0.1.2

## [0.1.1] - 2026-10-25

Docling exports now preserve more table and text detail with the Carve 0.1.13 native writer.

### Improvements

- Empty aligned table headers keep their delimiter row, and literal backslashes retain their intended spelling (#16).

**Full Changelog**: https://github.com/markup-carve/docling-carve/compare/0.1.0...0.1.1

## [0.1.0] - 2026-10-24

Docling documents can be exported to Carve through a native writer, CLI, HTTP endpoint, or MCP interface. Conversion reports losses and can produce review bundles.

### Fixes

- Native Carve parsing follows the 0.1.12 table span, wrapped attribute, and continuation marker rulings.

### Improvements

- Convert Docling documents and JSON to Carve while preserving nested lists, table spans, captions, formatting, image assets, and available provenance (#1).
- Report omitted or normalized content and provide strict refusal for conversions that cannot meet the requested fidelity (#1).
- Use CLI conversion and batching, optional extraction, HTTP and MCP interfaces, or a review bundle with source, AST, report, preview, assets, and original JSON (#1).

**Full Changelog**: https://github.com/markup-carve/docling-carve/compare/ecb7a8fed70cd909026b6890f2c0793aa58a8497...0.1.0
