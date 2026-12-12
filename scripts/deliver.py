"""Verify local release evidence and optionally publish to GitHub without Actions."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import sys
import tarfile
import tomllib
import zipfile
from dataclasses import dataclass
from email.parser import BytesParser
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
STAGES = {
    "web",
    "lint",
    "types",
    "tests",
    "validate",
    "eval",
    "build",
    "audit",
    "e2e",
    "smoke",
    "docker",
}


class DeliveryError(Exception):
    """Stop before a conflicting publication."""


def require(condition: object, message: str) -> None:
    if not condition:
        raise DeliveryError(message)


def run(*args: str) -> str:
    result = subprocess.run(
        args, cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace"
    )
    if result.returncode:
        raise DeliveryError(f"{args[0]} {args[1]} failed: {result.stderr.strip()}")
    return result.stdout.strip()


def digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def check_metadata(path: Path, version: str) -> None:
    prefix = f"kurator_mcp-{version}"
    if path.suffix == ".whl":
        with zipfile.ZipFile(path) as wheel:
            raw = wheel.read(f"{prefix}.dist-info/METADATA")
    else:
        with tarfile.open(path, "r:gz") as source:
            stream = source.extractfile(f"{prefix}/PKG-INFO")
            if stream is None:
                raise DeliveryError("Missing sdist metadata.")
            raw = stream.read()
    metadata = BytesParser().parsebytes(raw, headersonly=True)
    require(
        metadata.get("Name") == "kurator-mcp" and metadata.get("Version") == version,
        f"Package name or version mismatch: {path.name}",
    )


def verify_files(root: Path, version: str, commit: str) -> dict[str, str]:
    """Require the exact artifacts emitted by the Kurator release pipeline."""
    require(re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", version), "Expected MAJOR.MINOR.PATCH.")
    require(
        tomllib.loads((root / "pyproject.toml").read_text("utf-8"))["project"]["version"]
        == version,
        "Project version mismatch.",
    )
    folder = root / ".ci" / "release" / version
    packages = {f"kurator_mcp-{version}-py3-none-any.whl", f"kurator_mcp-{version}.tar.gz"}
    expected = packages | {"SHA256SUMS", "release.json"}
    require(
        folder.resolve() == folder and {p.name for p in folder.iterdir()} == expected,
        "Unexpected release directory contents.",
    )
    require(
        all(not path.is_symlink() and path.is_file() for path in folder.iterdir()),
        "Unsafe release file.",
    )
    info = json.loads((folder / "release.json").read_text("utf-8"))
    require(
        isinstance(info, dict)
        and info.get("version") == version
        and info.get("git_commit") == commit,
        "Release evidence must match the requested version and HEAD.",
    )
    files = info.get("files")
    require(
        isinstance(files, list) and len(files) == 2 and set(files) == packages,
        "Invalid release file list.",
    )
    stages = info.get("stages")
    require(isinstance(stages, dict) and set(stages) == STAGES, "Incorrect release gate list.")
    for stage, status in stages.items():
        require(
            status == "PASS" or (stage == "docker" and status == "SKIPPED"), f"Gate failed: {stage}"
        )
    hashes = {name: digest(folder / name) for name in sorted(expected)}
    lines = (folder / "SHA256SUMS").read_text("utf-8").splitlines()
    require(
        sorted(lines) == sorted(f"{hashes[name]}  {name}" for name in packages),
        "SHA256SUMS mismatch.",
    )
    for name in packages:
        check_metadata(folder / name, version)
    return hashes


def repository(url: str) -> str:
    match = re.fullmatch(
        r"(?:https://github\.com/|git@github\.com:|ssh://git@github\.com/)([\w.-]+/[\w.-]+?)(?:\.git)?",
        url,
    )
    if not match:
        raise DeliveryError("Expected a single GitHub origin.")
    return match.group(1)


@dataclass(frozen=True)
class Target:
    repo: str
    commit: str
    tag: str
    create_tag: bool
    push: bool


def check_git(version: str) -> Target:
    require(
        run("git", "branch", "--show-current") in {"master", "main"}, "Check out master or main."
    )
    require(
        not run("git", "status", "--porcelain", "--untracked-files=all"),
        "Working tree must be clean.",
    )
    require(
        not run("git", "ls-files", ".github/workflows"),
        "Remove GitHub Actions workflows before delivery.",
    )
    repo = repository(run("git", "remote", "get-url", "origin"))
    require(
        repository(run("git", "remote", "get-url", "--push", "--all", "origin")) == repo,
        "Origin fetch and push repositories differ.",
    )
    commit = run("git", "rev-parse", "HEAD")
    tag = f"v{version}"
    ref = f"refs/tags/{tag}"
    listing = run("git", "ls-remote", "origin", "refs/heads/main", ref, ref + "^{}")
    remote = {name: sha for sha, name in (line.split() for line in listing.splitlines())}
    main = remote.get("refs/heads/main")
    require(
        main and main == run("git", "rev-parse", "refs/remotes/origin/main"),
        "Fetch origin/main first.",
    )
    run("git", "merge-base", "--is-ancestor", "refs/remotes/origin/main", commit)
    local = run("git", "tag", "--list", tag)
    if local:
        require(
            run("git", "cat-file", "-t", ref) == "tag"
            and run("git", "rev-parse", ref + "^{}") == commit,
            "Conflicting or lightweight local tag.",
        )
    if ref in remote:
        require(remote.get(ref + "^{}") == commit, "Conflicting or lightweight remote tag.")
        if local:
            require(run("git", "rev-parse", ref) == remote[ref], "Tag objects differ.")
        require(main == commit, "Remote tag exists but main does not match.")
    return Target(repo, commit, tag, not local and ref not in remote, ref not in remote)


def find_release(target: Target) -> dict[str, Any] | None:
    pages = json.loads(
        run("gh", "api", "--paginate", "--slurp", f"repos/{target.repo}/releases?per_page=100")
    )
    found = [release for page in pages for release in page if release["tag_name"] == target.tag]
    require(len(found) <= 1, "Ambiguous GitHub release.")
    return found[0] if found else None


def missing_assets(release: dict[str, Any] | None, hashes: dict[str, str]) -> list[str]:
    missing = dict(hashes)
    if release is not None:
        for asset in release["assets"]:
            name = asset["name"]
            require(
                name in missing
                and asset["state"] == "uploaded"
                and asset.get("digest") == f"sha256:{missing[name]}",
                f"Unverified or conflicting release asset: {name}",
            )
            del missing[name]
    return sorted(missing)


def deliver(version: str, *, publish: bool = False) -> None:
    require(re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", version), "Expected MAJOR.MINOR.PATCH.")
    target = check_git(version)
    hashes = verify_files(ROOT, version, target.commit)
    folder = ROOT / ".ci" / "release" / version
    # Extract the guide from the verified wheel. Never publish an independently edited page.
    guide = ROOT / ".ci" / f"kurator-guide-{version}.html"
    with zipfile.ZipFile(folder / f"kurator_mcp-{version}-py3-none-any.whl") as wheel:
        member = "kurator/web/static/guide.html"
        if member in wheel.namelist():
            content = wheel.read(member)
            hashes[guide.name] = hashlib.sha256(content).hexdigest()
            if publish:
                guide.write_bytes(content)
    require(
        run("gh", "api", f"repos/{target.repo}", "--jq", ".permissions.push") == "true",
        "GitHub CLI must have push access to the origin repository.",
    )
    release = find_release(target)
    require(
        release is None or not target.push, "Existing GitHub release has no matching remote tag."
    )
    missing = missing_assets(release, hashes)
    print(
        f"{target.repo} main {target.commit} {target.tag} | create tag={target.create_tag}, push={target.push}, upload={missing}"
    )
    if not publish:
        print("Dry run. Pass --publish to deliver.")
        return
    if target.create_tag:
        run("git", "tag", "-a", target.tag, target.commit, "-m", f"kurator-mcp {version}")
    if target.push:
        ref = f"refs/tags/{target.tag}"
        run("git", "push", "--atomic", "origin", f"{target.commit}:refs/heads/main", f"{ref}:{ref}")
    gh = ("--repo", target.repo)
    if release is None:
        run(
            "gh",
            "release",
            "create",
            target.tag,
            *gh,
            "--verify-tag",
            "--draft",
            "--title",
            f"Kurator {version}",
            "--generate-notes",
        )
    for name in missing:
        path = guide if name == guide.name else folder / name
        require(digest(path) == hashes[name], "Artifact changed after verification.")
        run("gh", "release", "upload", target.tag, *gh, str(path))
    uploaded = find_release(target)
    require(
        uploaded is not None and not missing_assets(uploaded, hashes), "Incomplete GitHub release."
    )
    if uploaded and uploaded["draft"]:
        run("gh", "release", "edit", target.tag, *gh, "--draft=false")
    print(f"https://github.com/{target.repo}/releases/tag/{target.tag}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", required=True)
    parser.add_argument("--publish", action="store_true")
    args = parser.parse_args()
    try:
        deliver(args.version, publish=args.publish)
    except (
        DeliveryError,
        OSError,
        KeyError,
        ValueError,
        TypeError,
        tarfile.TarError,
        zipfile.BadZipFile,
    ) as exc:
        print(f"Delivery stopped: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
