"""Small-budget checks for bounded manifest YAML loading."""

from __future__ import annotations

from pathlib import Path

import pytest

from kurator.exceptions import ManifestError
from kurator.manifest import io as manifest_io
from kurator.manifest import load_manifest, loads_manifest

MINIMAL_MANIFEST = """\
version: 1
source:
  spec: ./openapi.yaml
  spec_hash: sha256:123
  base_url: https://api.example.com
auth:
  type: none
tools: []
excluded: []
"""


def test_manifest_load_limits_apply_to_text_and_local_files(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setattr(manifest_io, "MAX_MANIFEST_BYTES", 32)
    with pytest.raises(ManifestError, match="maximum input size"):
        loads_manifest(MINIMAL_MANIFEST)

    manifest_path = tmp_path / "tools.yaml"
    manifest_path.write_text(MINIMAL_MANIFEST, encoding="utf-8")
    with pytest.raises(ManifestError, match="maximum input size"):
        load_manifest(manifest_path)


def test_manifest_yaml_aliases_are_bounded(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(manifest_io, "MAX_MANIFEST_ALIASES", 0)
    yaml_text = """\
version: 1
source:
  spec: ./openapi.yaml
  spec_hash: sha256:123
  base_url: https://api.example.com
auth:
  type: none
tools:
  - name: lookup
    description: Lookup an item
    inputs:
      first: &input {type: string}
      second: *input
    steps:
      - call: lookup
excluded: []
"""
    with pytest.raises(ManifestError, match="maximum YAML alias count"):
        loads_manifest(yaml_text)


def test_bundled_manifest_loads_under_default_budgets() -> None:
    manifest = load_manifest(Path("examples/github-dev/tools.yaml"))
    assert manifest.tools
