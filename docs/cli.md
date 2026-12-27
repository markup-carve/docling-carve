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

`--strict` refuses any conversion diagnostic and exits with status 2. Other failures use status 1. `--format` selects `carve`, `report-json`, `ast-json`, or `html`. JSON reports written to stdout include base64 assets. `--assets-dir` writes the images of a single output. It must be inside the output document's directory, or inside the working directory when the document goes to stdout, so the image references match the files. On stdout, a directory whose path needs characters other than letters, digits, `.`, `_`, `/`, and `-` keeps the default `assets` prefix, and the references need adjusting. `--bundle` carries its own report and assets and cannot be combined with `--report`, `--assets-dir`, or `--format`.

Use `--layer` to select content beyond the body layer. See [Python API](api.md) for limits and [mapping and compatibility](compatibility.md) for preservation details.
