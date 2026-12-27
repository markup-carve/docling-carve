# Command line

Install the base package to convert Docling JSON. Install the `extract` extra to process PDF and other source documents. The `http` and `mcp` extras provide the other interfaces; extras can be combined, for example `docling-carve[http,extract]`.

```sh
docling-carve convert document.json -o document.crv --report report.json
docling-carve convert document.json --bundle report-bundle
docling-carve batch incoming --output-dir converted --keep-going
docling-carve convert report.pdf --extract --bundle report-bundle
docling-carve convert report.pdf --extract --pdf-pipeline native --bundle native-bundle
```

A bundle contains `document.crv`, `report.json`, `ast.json`, `preview.html`, extracted PNG assets when present, and `docling.json`. Existing outputs are refused. `--force` replaces a managed bundle only when it contains no unrelated files. Use `--no-source-snapshot` to omit the original document.

`--strict` refuses any conversion diagnostic and exits with status 2. Other failures use status 1. `--format` selects `carve`, `report-json`, `ast-json`, or `html`. JSON reports written to stdout include base64 assets. `--assets-dir` writes the images of a single output. With `--output` it must be inside the output document's directory. When the document goes to stdout, image references are relative to the working directory; for a directory outside it, or one whose path needs characters other than letters, digits, `.`, `_`, `/`, and `-`, they keep the default `assets` prefix and need adjusting. `--bundle` carries its own report and assets and ignores `--report`, `--assets-dir`, and `--format`; several inputs refuse the first two.

Use `--layer` to select content beyond the body layer. See [Python API](api.md) for limits and [mapping and compatibility](compatibility.md) for preservation details.
