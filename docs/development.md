# Development and release

Build the installed package before running tests. A source build requires Python and Rust 1.89 or newer:

```sh
python -m venv .venv
. .venv/bin/activate
pip install maturin
maturin develop --release
pip install -e '.[dev,http,mcp]'
pytest -q
ruff check python tests scripts examples
cargo fmt --check
```

Extraction tests skip when Docling is absent. Install `.[extract]` to run the HTML, Office, and native PDF tests. These fixtures do not require OCR model downloads. Standard PDF OCR remains dependent on Docling's model downloads and platform support.

CI runs Python 3.10, 3.12, and 3.14, checks the report schema and installed-wheel contract, and exercises the optional HTTP and MCP interfaces. A separate job installs CPU Torch and Docling for real extraction tests. Release builds cover Linux glibc and musl on x86_64 and aarch64, macOS x86_64 and arm64, and Windows x86_64. Every platform installs its produced wheel and runs the same contract gate before publishing.

The release workflow builds and validates an sdist too. Cargo dependency resolution is locked. Distribution and native versions must match. The wheel contains the Python type marker, native stubs, and report schema, while source distributions exclude private scratch files and repository test infrastructure.

To release, update `pyproject.toml`, `Cargo.toml`, the container's package version, and `CHANGELOG.md`. Mark the matching changelog section as released before dispatch. After the release commit has merged, create a draft GitHub release for the bare version, for example `0.2.0`, with reviewed notes. Then dispatch `release.yml` from that commit with the same version. The workflow checks the version and artifacts, waits for approval in the `pypi` environment, then creates the tag and publishes to PyPI. It verifies the draft before tagging and publishes its reviewed notes unchanged. A dispatch with no version only rehearses the artifact builds. Do not push the release tag by hand. Publication requires a matching PyPI trusted publisher configured for `release.yml`. Published versions are available on PyPI.

The initial implementation came from the Docling pilot in `carve-py`. The standalone package owns the adapter, interfaces, schemas, fixtures, and native wrapper. `carve-py` retains only its general AST-writing API. The native engine is the `carve-lang` Rust crate. Release builds use the version recorded in `Cargo.toml` and `Cargo.lock`.
