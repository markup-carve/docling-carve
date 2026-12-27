import asyncio
import json
import subprocess
import sys

import pytest
from docling_core.types.doc import DoclingDocument, DocItemLabel, ImageRef
from PIL import Image
from docling_carve import CarveDocSerializer, CarveSerializerProvider, export_docling, export_json
from docling_carve import _native


def example():
    doc = DoclingDocument(name="interfaces")
    doc.add_heading("Shared input", level=2)
    doc.add_text(label=DocItemLabel.TEXT, text="Plain *literal* content.")
    return doc


def cli(*args, stdin=None, cwd=None):
    return subprocess.run(
        [sys.executable, "-m", "docling_carve", *map(str, args)],
        input=stdin,
        cwd=cwd,
        capture_output=True,
        text=True,
        timeout=30,
    )


def test_installed_cli_stdin_reports_bundles_and_exit_codes(tmp_path):
    doc = example()
    payload = json.dumps(doc.export_to_dict())
    response = cli("convert", "-", "--format", "report-json", stdin=payload)
    assert response.returncode == 0, response.stderr
    assert json.loads(response.stdout)["value"] == export_docling(doc).value
    source = tmp_path / "input.json"
    source.write_text(payload)
    result = cli("convert", source, "--bundle", tmp_path / "bundle")
    assert result.returncode == 0, result.stderr
    assert (tmp_path / "bundle/document.crv").exists()
    assert cli("convert", source, "--bundle", tmp_path / "bundle").returncode == 1
    assert cli("convert", source, "--bundle", tmp_path / "bundle", "--force").returncode == 0
    doc.add_text(label=DocItemLabel.PAGE_HEADER, text="role fallback")
    result = cli("convert", "-", "--strict", stdin=json.dumps(doc.export_to_dict()))
    assert result.returncode == 2 and not result.stdout
    assert json.loads(result.stderr)["report"]["total_diagnostics"] > 0
    assert cli("convert", "-", stdin="not JSON").returncode == 1


def test_batch_nested_paths_and_failed_input_keep_going(tmp_path):
    inputs = tmp_path / "inputs"
    (inputs / "nested").mkdir(parents=True)
    value = json.dumps(example().export_to_dict())
    (inputs / "one.json").write_text(value)
    (inputs / "nested/two.json").write_text(value)
    output = tmp_path / "out"
    result = cli("batch", inputs, "--output-dir", output)
    assert result.returncode == 0, result.stderr
    assert (output / "one/document.crv").exists()
    assert (output / "nested/two/document.crv").exists()
    (inputs / "bad.json").write_text("{}")
    result = cli("batch", inputs, "--output-dir", tmp_path / "out2", "--keep-going")
    assert result.returncode == 1
    assert (tmp_path / "out2/one/document.crv").exists()
    assert cli("batch", inputs, "--output-dir", inputs / "out").returncode == 1


def test_serializer_is_a_real_docling_provider_and_preserves_spans():
    doc = example()
    serializer = CarveSerializerProvider(strict=True).get_serializer(doc)
    assert isinstance(serializer, CarveDocSerializer)
    result = serializer.serialize()
    assert result.text == export_docling(doc).value
    assert {item.self_ref for item in result.get_unique_doc_items()} == {"#/texts/0", "#/texts/1"}
    assert (
        serializer.serialize(item=doc.texts[1]).text == export_docling(doc, root=doc.texts[1]).value
    )
    assert "<strong>literal</strong>" in _native.to_html(serializer.serialize_bold("literal"))


def test_external_images_require_an_explicit_contained_root(tmp_path):
    image = tmp_path / "image.png"
    Image.new("RGB", (2, 2)).save(image)
    doc = DoclingDocument(name="local")
    doc.add_picture(image=ImageRef.from_pil(Image.new("RGB", (2, 2)), dpi=72))
    payload = doc.export_to_dict()
    payload["pictures"][0]["image"]["uri"] = image.as_uri()
    with pytest.raises(ValueError, match="asset_root"):
        export_json(payload)
    assert export_json(payload, asset_root=tmp_path).assets
    sibling = tmp_path / "other"
    sibling.mkdir()
    with pytest.raises(ValueError, match="escapes"):
        export_json(payload, asset_root=sibling)
    payload["pictures"][0]["image"]["uri"] = "https://example.com/image.png"
    with pytest.raises(ValueError, match="remote"):
        export_json(payload, asset_root=tmp_path)


def test_http_parity_auth_limits_validation_and_strict_failure():
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient
    from docling_carve.http import create_app

    client = TestClient(create_app(token="secret"))
    assert client.get("/v1/schema").status_code == 401
    assert (
        client.get("/v1/schema", headers={"Authorization": "Bearer secret"}).json()["title"]
        == "Docling Carve export report"
    )
    doc = example()
    envelope = {"document": doc.export_to_dict()}
    assert client.post("/v1/convert", json=envelope).status_code == 401
    headers = {"Authorization": "Bearer secret"}
    response = client.post("/v1/convert", json=envelope, headers=headers)
    assert response.status_code == 200, response.text
    assert response.json() == export_json(doc.export_to_dict()).to_dict(include_assets=True)
    assert client.post("/v1/convert", json={"document": True}, headers=headers).status_code == 400
    assert (
        client.post(
            "/v1/convert", json={**envelope, "options": {"asset_dir": "/tmp"}}, headers=headers
        ).status_code
        == 400
    )
    doc.add_text(label=DocItemLabel.PAGE_HEADER, text="fallback")
    response = client.post(
        "/v1/convert",
        json={"document": doc.export_to_dict(), "options": {"strict": True}},
        headers=headers,
    )
    assert (
        response.status_code == 422
        and response.json()["detail"]["report"]["total_diagnostics"] == 1
    )
    small = TestClient(create_app(max_input_bytes=10, token="secret"))
    assert small.post("/v1/convert", json=envelope, headers=headers).status_code == 413


def test_mcp_protocol_round_trip_uses_the_same_report():
    pytest.importorskip("mcp")
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    async def run():
        params = StdioServerParameters(command=sys.executable, args=["-m", "docling_carve", "mcp"])
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                resources = await session.list_resources()
                assert any(
                    str(resource.uri) == "docling-carve://schema/report-v1"
                    for resource in resources.resources
                )
                schema = await session.read_resource("docling-carve://schema/report-v1")
                assert json.loads(schema.contents[0].text)["title"] == "Docling Carve export report"
                tools = await session.list_tools()
                assert {"docling_to_carve", "docling_extract", "docling_carve_capabilities"} <= {
                    tool.name for tool in tools.tools
                }
                result = await session.call_tool(
                    "docling_to_carve", {"document": example().export_to_dict()}
                )
                assert not result.is_error
                assert result.structured_content == export_json(example().export_to_dict()).to_dict(
                    include_assets=True
                )
                diagnostic_doc = example()
                diagnostic_doc.add_text(label=DocItemLabel.PAGE_HEADER, text="review")
                strict = await session.call_tool(
                    "docling_to_carve",
                    {"document": diagnostic_doc.export_to_dict(), "strict": True},
                )
                assert strict.is_error and strict.structured_content["total_diagnostics"] == 1
                refused = await session.call_tool("docling_extract", {"path": "/etc/passwd"})
                assert refused.is_error

    asyncio.run(run())


def test_bundle_overwrite_does_not_delete_unmanaged_files(tmp_path):
    result = export_docling(example())
    target = result.write_bundle(tmp_path / "bundle")
    (target / "personal.txt").write_text("preserve")
    with pytest.raises(ValueError, match="outside"):
        result.write_bundle(target, overwrite=True)
    assert (target / "personal.txt").read_text() == "preserve"


def test_http_client_limits_cannot_raise_server_ceilings():
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient
    from docling_carve.http import create_app
    from docling_core.types.doc import TableData

    doc = example()
    doc.add_table(data=TableData(num_rows=1, num_cols=1, table_cells=[]))
    payload = doc.export_to_dict()
    payload["tables"][0]["data"].update(num_rows=1000, num_cols=101)
    response = TestClient(create_app()).post(
        "/v1/convert",
        json={
            "document": payload,
            "options": {"max_table_cells": 10**12, "max_total_table_cells": 10**12},
        },
    )
    assert response.status_code == 400
    assert "max_table_cells" in response.text
    bounded = TestClient(create_app(limits={"max_items": 1}))
    assert (
        bounded.post(
            "/v1/convert",
            json={"document": example().export_to_dict(), "options": {"max_items": 1000000}},
        ).status_code
        == 400
    )


def test_json_decompression_bomb_is_a_validation_error(monkeypatch):
    doc = example()
    doc.add_picture(image=ImageRef.from_pil(Image.new("RGB", (3, 2)), dpi=72))
    payload = doc.export_to_dict()
    monkeypatch.setattr(Image, "MAX_IMAGE_PIXELS", 1)
    with pytest.raises(ValueError, match="safe decoding"):
        export_json(payload)


def test_cli_report_collision_preserves_input_and_output(tmp_path):
    source = tmp_path / "input.json"
    source.write_text(json.dumps(example().export_to_dict()))
    original = source.read_bytes()
    assert cli("convert", source, "--report", source, "--force").returncode == 1
    assert source.read_bytes() == original
    output = tmp_path / "output.crv"
    result = cli("convert", source, "--output", output, "--report", output, "--force")
    assert result.returncode == 1 and "different files" in result.stderr
    assert not output.exists()


def test_mcp_configured_root_refuses_escape_symlinks_and_missing_files(tmp_path):
    pytest.importorskip("mcp")
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    root = tmp_path / "root"
    root.mkdir()
    outside = tmp_path / "outside.txt"
    outside.write_text("private")
    (root / "escape.txt").symlink_to(outside)
    (root / "loop.txt").symlink_to("loop.txt")

    async def run():
        params = StdioServerParameters(
            command=sys.executable, args=["-m", "docling_carve", "mcp", "--root", str(root)]
        )
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                for path in ("../outside.txt", "escape.txt", "missing.txt", "loop.txt"):
                    result = await session.call_tool("docling_extract", {"path": path})
                    assert result.is_error
                    assert "escapes the configured root" in result.content[0].text
                tools = await session.list_tools()
                assert next(
                    tool for tool in tools.tools if tool.name == "docling_to_carve"
                ).output_schema

    asyncio.run(run())


@pytest.mark.parametrize("absolute", [False, True])
def test_plain_image_paths_resolve_inside_the_asset_root(tmp_path, absolute):
    root = tmp_path / "root"
    (root / "images").mkdir(parents=True)
    for target in (root / "images/dia gram#1.png", tmp_path / "outside.png"):
        Image.new("RGB", (2, 2)).save(target)
    doc = DoclingDocument(name="paths")
    doc.add_picture(image=ImageRef.from_pil(Image.new("RGB", (2, 2)), dpi=72))
    payload = doc.export_to_dict()

    def load(uri, asset_root=root):
        payload["pictures"][0]["image"]["uri"] = uri
        return export_json(payload, asset_root=asset_root)

    base = f"{root}/" if absolute else ""
    assert load(base + "images/dia gram#1.png").assets
    with pytest.raises(ValueError, match="asset_root"):
        load(base + "images/dia gram#1.png", asset_root=None)
    with pytest.raises(ValueError, match="escapes"):
        load(base + "../outside.png")
    with pytest.raises(ValueError, match="remote"):
        load("//example.com/image.png")


def picture_payload():
    doc = example()
    doc.add_picture(image=ImageRef.from_pil(Image.new("RGB", (2, 2)), dpi=72))
    return json.dumps(doc.export_to_dict())


def test_stdout_image_references_match_the_assets_directory(tmp_path):
    result = cli("convert", "-", "--assets-dir", "out/img", stdin=picture_payload(), cwd=tmp_path)
    assert result.returncode == 0, result.stderr
    (asset,) = (tmp_path / "out/img").iterdir()
    assert f"](out/img/{asset.name})" in result.stdout
    result = cli("convert", "-", "--assets-dir", "my images", stdin=picture_payload(), cwd=tmp_path)
    assert result.returncode == 0, result.stderr
    assert f"](assets/{asset.name})" in result.stdout
    assert (tmp_path / "my images" / asset.name).is_file()
    result = cli("convert", "-", "--assets-dir", "..", stdin=picture_payload(), cwd=tmp_path)
    assert result.returncode == 1 and "working directory" in result.stderr


@pytest.mark.parametrize(
    "extra", [["--report", "r.json"], ["--assets-dir", "img"], ["--format", "carve"]]
)
def test_bundle_refuses_options_it_would_ignore(tmp_path, extra):
    result = cli("convert", "-", "--bundle", "out", *extra, stdin=picture_payload(), cwd=tmp_path)
    assert result.returncode == 1 and "--bundle cannot be combined" in result.stderr
    assert not list(tmp_path.iterdir())


def test_bundle_destinations_must_not_contain_one_another(tmp_path):
    inputs = tmp_path / "in"
    (inputs / "a").mkdir(parents=True)
    for name in ("a.json", "a/b.json"):
        (inputs / name).write_text("{}")
    result = cli("batch", inputs, "--output-dir", tmp_path / "out")
    assert result.returncode == 1 and "must not contain one another" in result.stderr


def test_bundle_destination_check_does_not_compare_every_pair(tmp_path, monkeypatch, capsys):
    from pathlib import Path

    from docling_carve.cli import main

    calls = []
    compare = Path.is_relative_to
    monkeypatch.setattr(
        Path, "is_relative_to", lambda self, *other: calls.append(1) or compare(self, *other)
    )
    inputs = [str(tmp_path / f"missing{index}.json") for index in range(50)]
    assert main(["convert", *inputs, "--bundle", str(tmp_path / "out")]) == 1
    assert "missing0.json" in capsys.readouterr().err
    assert len(calls) < 50


def test_total_asset_limit_counts_each_distinct_image_once():
    doc = DoclingDocument(name="limits")
    for color in ("red", "red", "blue"):
        doc.add_picture(image=ImageRef.from_pil(Image.new("RGB", (2, 2), color), dpi=72))
    total = sum(map(len, export_docling(doc).assets.values()))
    assert len(export_docling(doc, max_total_asset_bytes=total).assets) == 2
    with pytest.raises(ValueError, match="max_total_asset_bytes"):
        export_docling(doc, max_total_asset_bytes=total - 1)


def test_long_whitespace_runs_are_scanned_once():
    from time import perf_counter

    doc = DoclingDocument(name="spaces")
    doc.add_text(label=DocItemLabel.TEXT, text="a" + " " * 200_000 + "b \t\n\t c")
    start = perf_counter()
    result = export_docling(doc)
    assert perf_counter() - start < 10
    assert result.value == "a" + " " * 200_000 + "b\nc\n"
