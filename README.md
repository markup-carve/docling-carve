# docling-carve

[![CI](https://img.shields.io/github/actions/workflow/status/markup-carve/docling-carve/ci.yml?branch=main&label=CI)](https://github.com/markup-carve/docling-carve/actions/workflows/ci.yml)
[![PyPI](https://img.shields.io/pypi/v/docling-carve)](https://pypi.org/project/docling-carve/)
[![License](https://img.shields.io/github/license/markup-carve/docling-carve)](LICENSE)

docling-carve converts Docling documents to Carve source and reports with provenance, image assets, and diagnostics for reviewers. Its Python, command-line, HTTP, and MCP interfaces share an exporter and report contract; see the [Carve documentation](https://markup-carve.github.io/carve/) for the language.

## Install

Python 3.10 or newer is required. The core dependency is `docling-core`; install the optional `extract`, `http`, or `mcp` extras for those interfaces.

```sh
pip install "docling-carve>=0.2,<0.3"
```

## Usage

```python
from docling_core.types.doc import DoclingDocument, DocItemLabel
from docling_carve import export_docling

doc = DoclingDocument(name="report")
doc.add_heading("Report", level=1)
doc.add_text(label=DocItemLabel.PARAGRAPH, text="Reviewed content.")
result = export_docling(doc)
print(result.value)
result.write_bundle("report-bundle")
```

## Documentation

- [Carve documentation](https://markup-carve.github.io/carve/)
- [Python API](docs/api.md)
- [Command line](docs/cli.md)
- [HTTP and MCP](docs/services.md)
- [Mapping and compatibility](docs/compatibility.md)
- [Development and release](docs/development.md)
- [Report schema](python/docling_carve/schemas/report-v1.json)
