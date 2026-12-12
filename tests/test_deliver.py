"""Delivery tests never invoke real Git/GitHub or modify repository refs."""

from __future__ import annotations

import io
import json
import tarfile
import zipfile
from pathlib import Path
from typing import Any

import pytest

from scripts import deliver as d

VERSION = "0.5.0"
HEAD = "a" * 40
TAG = "b" * 40
PREVIOUS = "c" * 40
REPO = "owner/kurator"
REF = f"refs/tags/v{VERSION}"
PREFIX = f"kurator_mcp-{VERSION}"
SDIST = f"{PREFIX}.tar.gz"
WHEEL = f"{PREFIX}-py3-none-any.whl"


def archives(folder: Path, wheel_version: str = VERSION, sdist_version: str = VERSION) -> None:
    with zipfile.ZipFile(folder / WHEEL, "w") as package:
        package.writestr(
            f"{PREFIX}.dist-info/METADATA", f"Name: kurator-mcp\nVersion: {wheel_version}\n"
        )
    with tarfile.open(folder / SDIST, "w:gz") as source:
        content = f"Name: kurator-mcp\nVersion: {sdist_version}\n".encode()
        member = tarfile.TarInfo(f"{PREFIX}/PKG-INFO")
        member.size = len(content)
        source.addfile(member, io.BytesIO(content))
    (folder / "SHA256SUMS").write_text(
        "".join(f"{d.digest(folder / name)}  {name}\n" for name in (WHEEL, SDIST))
    )


@pytest.fixture
def folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    root = tmp_path.resolve()
    monkeypatch.setattr(d, "ROOT", root)
    (root / "pyproject.toml").write_text(f'[project]\nversion = "{VERSION}"\n')
    out = root / ".ci" / "release" / VERSION
    out.mkdir(parents=True)
    archives(out)
    stages = dict.fromkeys(d.STAGES, "PASS")
    stages["docker"] = "SKIPPED"
    info = {"git_commit": HEAD, "version": VERSION, "files": [WHEEL, SDIST], "stages": stages}
    (out / "release.json").write_text(json.dumps(info))
    return out


@pytest.mark.parametrize(
    "fault",
    [
        "version",
        "commit",
        "missing",
        "extra",
        "checksum",
        "wheel",
        "sdist",
        "skip",
        "fail",
        "stage",
        "files",
    ],
)
def test_invalid_evidence(folder: Path, fault: str) -> None:
    path = folder / "release.json"
    info = json.loads(path.read_text())
    if fault == "version":
        info["version"] = "1.2.3"
    if fault == "commit":
        info["git_commit"] = PREVIOUS
    if fault == "files":
        info["files"] = [WHEEL, WHEEL]
    if fault == "missing":
        (folder / WHEEL).unlink()
    if fault == "extra":
        (folder / "extra.txt").touch()
    if fault == "checksum":
        (folder / "SHA256SUMS").write_text(f"{d.digest(folder / WHEEL)}  {WHEEL}\n")
    if fault == "wheel":
        archives(folder, wheel_version="0.0.0")
    if fault == "sdist":
        archives(folder, sdist_version="0.0.0")
    if fault == "skip":
        info["stages"]["audit"] = "SKIPPED"
    if fault == "fail":
        info["stages"]["docker"] = "FAIL"
    if fault == "stage":
        del info["stages"]["tests"]
    path.write_text(json.dumps(info))
    with pytest.raises(d.DeliveryError):
        d.verify_files(d.ROOT, VERSION, HEAD)


class Commands:
    def __init__(self) -> None:
        self.calls: list[tuple[str, ...]] = []
        self.branch = "master"
        self.main = PREVIOUS
        self.remote = ""
        self.local = ""
        self.releases: list[dict[str, Any]] = []
        self.fail_upload = False
        self.responses = {"status": "", "ls-files": "", "merge-base": ""}

    def __call__(self, *args: str) -> str:
        self.calls.append(args)
        command = args[1]
        if command in self.responses:
            return self.responses[command]
        if command == "branch":
            return self.branch
        if command == "remote":
            return f"https://github.com/{REPO}.git"
        if command == "rev-parse":
            return {
                REF: self.local,
                REF + "^{}": HEAD,
                "HEAD": HEAD,
                "refs/remotes/origin/main": self.main,
            }[args[-1]]
        if command == "ls-remote":
            return f"{self.main} refs/heads/main\n" + self.remote
        if command == "tag" and args[2] == "--list":
            return f"v{VERSION}" if self.local else ""
        if command == "cat-file":
            return "tag"
        if command == "tag" and args[2] == "-a":
            self.local = TAG
            return ""
        if command == "push":
            assert args == (
                "git",
                "push",
                "--atomic",
                "origin",
                f"{HEAD}:refs/heads/main",
                f"{REF}:{REF}",
            )
            self.main = HEAD
            self.remote = f"{TAG} {REF}\n{HEAD} {REF}^{{}}"
            return ""
        if command == "api":
            return "true" if "--jq" in args else json.dumps([self.releases])
        if command == "release":
            if args[2] == "create":
                assert "--draft" in args and "--verify-tag" in args
                self.releases.append({"draft": True, "tag_name": f"v{VERSION}", "assets": []})
            elif args[2] == "upload":
                assets = self.releases[0]["assets"]
                if self.fail_upload and len(assets) == 1:
                    raise d.DeliveryError("network")
                path = Path(args[-1])
                assert "--clobber" not in args
                assets.append(
                    {"name": path.name, "state": "uploaded", "digest": f"sha256:{d.digest(path)}"}
                )
            elif args[2] == "edit":
                self.releases[0]["draft"] = False
            else:
                pytest.fail(str(args))
            return ""
        pytest.fail(str(args))


@pytest.fixture
def commands(monkeypatch: pytest.MonkeyPatch, folder: Path) -> Commands:
    fake = Commands()
    monkeypatch.setattr(d, "run", fake)
    return fake


def test_dry_run(commands: Commands) -> None:
    commands.branch = "main"
    d.deliver(VERSION)
    assert not commands.local and not commands.remote and not commands.releases
    assert (
        "git",
        "merge-base",
        "--is-ancestor",
        "refs/remotes/origin/main",
        HEAD,
    ) in commands.calls


@pytest.mark.parametrize(
    "fault",
    ["workflows", "dirty", "branch", "tag", "lightweight", "conflict", "permission", "stale"],
)
def test_preflight_rejects_conflicts(commands: Commands, fault: str) -> None:
    if fault == "workflows":
        commands.responses["ls-files"] = ".github/workflows/ci.yml"
    if fault == "dirty":
        commands.responses["status"] = " M README.md"
    if fault == "branch":
        commands.branch = "feature"
    if fault == "tag":
        commands.remote = f"{TAG} {REF}\n{PREVIOUS} {REF}^{{}}"
    if fault == "lightweight":
        commands.local = TAG
        commands.responses["cat-file"] = "commit"
    if fault == "conflict":
        commands.main = HEAD
        commands.local = TAG
        commands.remote = f"{PREVIOUS} {REF}\n{HEAD} {REF}^{{}}"
    if fault == "permission":
        commands.responses["api"] = "false"
    if fault == "stale":
        commands.responses["ls-remote"] = f"{HEAD} refs/heads/main"
    with pytest.raises(d.DeliveryError):
        d.deliver(VERSION, publish=True)
    assert not any(args[1] in {"push", "release"} for args in commands.calls)


def test_retry_and_conflicting_asset(commands: Commands) -> None:
    commands.fail_upload = True
    with pytest.raises(d.DeliveryError, match="network"):
        d.deliver(VERSION, publish=True)
    assert commands.releases[0]["draft"]
    commands.fail_upload = False
    d.deliver(VERSION, publish=True)
    d.deliver(VERSION, publish=True)
    assert len(commands.releases) == 1
    assert not commands.releases[0]["draft"]
    assert len(commands.releases[0]["assets"]) == 4
    assert sum(args[1] == "push" for args in commands.calls) == 1
    commands.releases[0]["assets"][0]["digest"] = "sha256:wrong"
    with pytest.raises(d.DeliveryError, match="conflicting release asset"):
        d.deliver(VERSION, publish=True)
