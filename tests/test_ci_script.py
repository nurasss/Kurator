"""Unit tests for the local CI runner (scripts/ci.py): pure logic only, no heavy tools."""

from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from types import ModuleType

import pytest

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "ci.py"


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("kurator_ci_script", SCRIPT)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


ci = _load()


# -- planning ---------------------------------------------------------------------------------


def test_default_plan_is_all_stages_in_order() -> None:
    assert ci.select_stages(None, fast=False) == list(ci.STAGES)


def test_fast_profile_contents_reuses_built_bundle() -> None:
    assert ci.select_stages(None, fast=True, web_built=True) == [
        "lint",
        "types",
        "tests",
        "validate",
    ]


def test_fast_profile_adds_web_when_bundle_missing() -> None:
    plan = ci.select_stages(None, fast=True, web_built=False)
    assert plan[0] == "web"
    assert plan[1:] == ["lint", "types", "tests", "validate"]


def test_smoke_pulls_in_build_and_web() -> None:
    assert ci.select_stages("smoke", fast=False, web_built=True) == ["web", "build", "smoke"]


def test_e2e_requires_web_even_when_built() -> None:
    assert ci.select_stages("e2e", fast=False, web_built=True) == ["web", "e2e"]


def test_audit_has_no_dependencies() -> None:
    assert ci.select_stages("audit", fast=False) == ["audit"]


def test_unknown_stage_rejected() -> None:
    with pytest.raises(ValueError, match="unknown stage"):
        ci.select_stages("lint,bogus", fast=False)
    with pytest.raises(ValueError):
        ci.select_stages(" , ", fast=False)


def test_python_versions_resolution() -> None:
    assert ci.resolve_python_versions(None, fast=False) == ["3.11", "3.12"]
    assert ci.resolve_python_versions(None, fast=True) == [ci.current_minor()]
    assert ci.resolve_python_versions("3.12", fast=False) == ["3.12"]
    assert ci.resolve_python_versions("3.11, 3.12", fast=True) == ["3.11", "3.12"]
    with pytest.raises(ValueError):
        ci.resolve_python_versions("three", fast=False)
    assert ci.primary_python(["3.11", "3.12"]) == "3.12"
    assert ci.primary_python(["3.9", "3.11"]) == "3.11"


# -- execution: dependencies, exit code, summaries ---------------------------------------------


def _ctx(tmp_path: Path) -> object:
    return ci.Context(tmp_path, tmp_path / "run", ["3.12"])


def test_failed_dependency_marks_dependents_skipped(tmp_path: Path) -> None:
    calls: list[str] = []

    def ok(ctx: object) -> None:
        calls.append("ok")

    def boom(ctx: object) -> None:
        raise ci.StageError("npm exploded")

    funcs = {name: ok for name in ci.STAGES}
    funcs["web"] = boom
    plan = ["web", "build", "smoke", "audit"]
    results = ci.run_stages(plan, _ctx(tmp_path), funcs)
    by_name = {r.name: r for r in results}
    assert by_name["web"].status == ci.FAIL
    assert by_name["build"].status == ci.SKIPPED
    assert "dependency failed" in by_name["build"].note
    assert by_name["smoke"].status == ci.SKIPPED
    assert by_name["audit"].status == ci.PASS
    assert calls == ["ok"]  # only audit actually ran
    assert ci.exit_code(results) == 1


def test_skipped_stage_does_not_fail_run(tmp_path: Path) -> None:
    def skip(ctx: object) -> None:
        raise ci.SkipStage("docker daemon not running")

    def ok(ctx: object) -> str:
        return "fine"

    funcs = {"lint": ok, "docker": skip}
    results = ci.run_stages(["lint", "docker"], _ctx(tmp_path), funcs)
    assert [r.status for r in results] == [ci.PASS, ci.SKIPPED]
    assert results[1].note == "docker daemon not running"
    assert ci.exit_code(results) == 0


def test_crashing_stage_is_failure_with_traceback_in_log(tmp_path: Path) -> None:
    def crash(ctx: object) -> None:
        raise RuntimeError("kaboom")

    results = ci.run_stages(["lint"], _ctx(tmp_path), {"lint": crash})
    assert results[0].status == ci.FAIL
    assert "kaboom" in (tmp_path / "run" / "lint.log").read_text(encoding="utf-8")


def test_fail_fast_skips_remaining_stages(tmp_path: Path) -> None:
    def boom(ctx: object) -> None:
        raise ci.StageError("x")

    def ok(ctx: object) -> None:
        return None

    funcs = {"lint": boom, "types": ok}
    keep = ci.run_stages(["lint", "types"], _ctx(tmp_path), funcs, fail_fast=False)
    assert [r.status for r in keep] == [ci.FAIL, ci.PASS]
    fast = ci.run_stages(["lint", "types"], _ctx(tmp_path), funcs, fail_fast=True)
    assert [r.status for r in fast] == [ci.FAIL, ci.SKIPPED]


def test_exit_code_only_fail_counts() -> None:
    r = ci.StageResult
    assert ci.exit_code([r("a", ci.PASS), r("b", ci.SKIPPED)]) == 0
    assert ci.exit_code([r("a", ci.PASS), r("b", ci.FAIL)]) == 1
    assert ci.exit_code([]) == 0


def test_summary_rendering() -> None:
    results = [
        ci.StageResult("lint", ci.PASS, 1.25, "x/lint.log", ""),
        ci.StageResult("docker", ci.SKIPPED, 0.0, "x/docker.log", "no | daemon"),
    ]
    md = ci.render_markdown(results, {"commit": "abc", "profile": "fast"}, {"uv": "uv 0.13"})
    assert "| lint | PASS | 1.2s" in md or "| lint | PASS | 1.3s" in md
    assert "| docker | SKIPPED |" in md and "no / daemon" in md
    assert "- uv: uv 0.13" in md and "Result: OK" in md
    table = ci.render_table(results)
    assert "lint" in table and "SKIPPED" in table
    assert table.isascii()


def test_tree_changes_detects_new_files_and_content_change() -> None:
    before = ci.TreeSnapshot(frozenset({" M a.py"}), "h1")
    same = ci.TreeSnapshot(frozenset({" M a.py"}), "h1")
    assert ci.tree_changes(before, same) == []
    added = ci.TreeSnapshot(frozenset({" M a.py", "?? new.txt"}), "h1")
    assert ci.tree_changes(before, added) == ["?? new.txt"]
    edited = ci.TreeSnapshot(frozenset({" M a.py"}), "h2")
    assert "contents of tracked files changed" in ci.tree_changes(before, edited)[0]


def test_pipeline_writes_summary_files_and_tree_clean_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    snaps = iter(
        [
            ci.TreeSnapshot(frozenset(), "h"),
            ci.TreeSnapshot(frozenset({"?? stray.txt"}), "h"),
        ]
    )
    monkeypatch.setattr(ci, "tree_snapshot", lambda root: next(snaps))
    monkeypatch.setattr(ci, "collect_tool_versions", lambda ctx: ctx.tool_versions.update(uv="x"))
    monkeypatch.setattr(ci, "git", lambda root, *a: (0, "deadbeef"))
    outcome = ci.execute_pipeline(
        tmp_path, ["lint"], ["3.12"], False, False, "test", funcs={"lint": lambda ctx: None}
    )
    assert outcome.code == 1
    assert [r.name for r in outcome.results] == ["lint", "tree-clean"]
    summary = json.loads((outcome.run_dir / "summary.json").read_text(encoding="utf-8"))
    assert summary["exit_code"] == 1 and summary["commit"] == "deadbeef"
    assert summary["tool_versions"]["uv"] == "x"
    assert (outcome.run_dir / "summary.md").read_text(encoding="utf-8").startswith("# Kurator")


def test_context_check_goes_through_runner(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[list[str]] = []

    def fake(cmd, cwd=None, env=None, sink=None):  # type: ignore[no-untyped-def]
        seen.append(list(cmd))
        if sink:
            sink.write("hello\n")
        return (3 if cmd[0] == "bad" else 0), "hello\n"

    monkeypatch.setattr(ci, "run_subprocess", fake)
    ctx = _ctx(tmp_path)
    ctx.begin_stage("demo")
    assert ctx.check(["good", "x"]) == "hello\n"
    with pytest.raises(ci.StageError, match="exit 3"):
        ctx.check(["bad"])
    ctx.end_stage()
    log = (tmp_path / "run" / "demo.log").read_text(encoding="utf-8")
    assert "$ good x" in log and "[exit 3]" in log
    assert seen == [["good", "x"], ["bad"]]


def test_docker_stage_skipped_unless_required(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(ci, "docker_available", lambda: (False, "daemon not running"))
    ctx = _ctx(tmp_path)
    with pytest.raises(ci.SkipStage, match="daemon not running"):
        ci.stage_docker(ctx)
    ctx.require_docker = True
    with pytest.raises(ci.StageError, match="daemon not running"):
        ci.stage_docker(ctx)


# -- dist verification ------------------------------------------------------------------------


def test_verify_dist(tmp_path: Path) -> None:
    import tarfile
    import zipfile

    assert ci.verify_dist(tmp_path)  # nothing built
    with zipfile.ZipFile(tmp_path / "k-1-py3-none-any.whl", "w") as z:
        z.writestr("kurator/web/static/index.html", "x")
    src = tmp_path / "src"
    (src / "k-1" / "web" / "dist").mkdir(parents=True)
    (src / "k-1" / "web" / "dist" / "index.html").write_text("x")
    with tarfile.open(tmp_path / "k-1.tar.gz", "w:gz") as t:
        t.add(src / "k-1", arcname="k-1")
    assert ci.verify_dist(tmp_path) == []
    with zipfile.ZipFile(tmp_path / "k-1-py3-none-any.whl", "w") as z:
        z.writestr("kurator/__init__.py", "")
    assert ci.verify_dist(tmp_path) == ["Wheel is missing kurator/web/static/index.html"]
    for unwanted in ["editors/vscode/node_modules/yaml/index.js", "editors/vscode/kurator.vsix"]:
        with tarfile.open(tmp_path / "k-1.tar.gz", "w:gz") as t:
            t.add(src / "k-1", arcname="k-1")
            t.addfile(tarfile.TarInfo(f"k-1/{unwanted}"))
        assert any(unwanted in error for error in ci.verify_dist(tmp_path))


# -- release preconditions (temporary git repo) -----------------------------------------------


def _git(repo: Path, *args: str) -> None:
    env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t",
               GIT_COMMITTER_EMAIL="t@t")
    subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, env=env)


@pytest.fixture(scope="module")
def repo_template(tmp_path_factory: pytest.TempPathFactory) -> Path:
    root = tmp_path_factory.mktemp("repo_template")
    (root / "src" / "kurator").mkdir(parents=True)
    (root / "pyproject.toml").write_text('[project]\nname = "k"\nversion = "1.2.3"\n')
    (root / "src" / "kurator" / "__init__.py").write_text('__version__ = "1.2.3"\n')
    (root / "CHANGELOG.md").write_text("# Changelog\n\n## [1.2.3] - 2026-01-02\n\n- x\n")
    _git(root, "init", "-q", "-b", "master")
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", "init")
    return root


@pytest.fixture
def repo(repo_template: Path, tmp_path: Path) -> Path:
    target = tmp_path / "repo"
    shutil.copytree(repo_template, target)  # cheap copy instead of re-running git setup
    return target


def test_release_preconditions_ok(repo: Path) -> None:
    assert ci.release_preconditions(repo, "1.2.3") == []


def test_release_rejects_bad_format(repo: Path) -> None:
    assert "MAJOR.MINOR.PATCH" in ci.release_preconditions(repo, "1.2")[0]


def test_release_version_mismatch(repo: Path) -> None:
    errors = ci.release_preconditions(repo, "9.9.9")
    joined = "\n".join(errors)
    assert "pyproject.toml version is 1.2.3, not 9.9.9" in joined
    assert "__version__ is 1.2.3, not 9.9.9" in joined
    assert "CHANGELOG.md has no heading" in joined


def test_release_missing_changelog_heading(repo: Path) -> None:
    (repo / "CHANGELOG.md").write_text("# Changelog\n\n## [1.2.3]\n")
    _git(repo, "commit", "-q", "-am", "x")
    errors = ci.release_preconditions(repo, "1.2.3")
    assert len(errors) == 1 and "CHANGELOG.md" in errors[0]


def test_release_dirty_tree(repo: Path) -> None:
    (repo / "stray.txt").write_text("x")
    errors = ci.release_preconditions(repo, "1.2.3")
    assert len(errors) == 1 and "not clean" in errors[0]


def test_release_wrong_branch(repo: Path) -> None:
    _git(repo, "checkout", "-q", "-b", "feature")
    errors = ci.release_preconditions(repo, "1.2.3")
    assert len(errors) == 1 and "'feature'" in errors[0]


def test_release_existing_tag(repo: Path) -> None:
    _git(repo, "tag", "-a", "v1.2.3", "-m", "x")
    errors = ci.release_preconditions(repo, "1.2.3")
    assert errors == ["tag v1.2.3 already exists"]


def test_write_release_artifacts(repo: Path, tmp_path_factory: pytest.TempPathFactory) -> None:
    dist = tmp_path_factory.mktemp("dist")
    (dist / "k-1.2.3-py3-none-any.whl").write_bytes(b"wheel")
    (dist / "k-1.2.3.tar.gz").write_bytes(b"sdist")
    results = [ci.StageResult("lint", ci.PASS)]
    out = ci.write_release_artifacts(repo, "1.2.3", dist, results, "abc123")
    sums = (out / "SHA256SUMS").read_text().splitlines()
    assert len(sums) == 2 and all("  k-1.2.3" in line for line in sums)
    # sha256sum -c rejects CRLF entries; the file must use LF on every OS.
    assert b"\r" not in (out / "SHA256SUMS").read_bytes()
    meta = json.loads((out / "release.json").read_text())
    assert meta["version"] == "1.2.3" and meta["git_commit"] == "abc123"
    assert meta["stages"] == {"lint": "PASS"}


def test_release_cli_refuses_before_running_stages(
    repo: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(ci, "ROOT", repo)

    def forbidden(*a: object, **k: object) -> None:
        raise AssertionError("pipeline must not start")

    monkeypatch.setattr(ci, "execute_pipeline", forbidden)
    assert ci.main(["release", "--version", "9.9.9"]) == 1
    assert "preconditions failed" in capsys.readouterr().out
    monkeypatch.delenv("UV_PUBLISH_TOKEN", raising=False)
    assert ci.main(["release", "--version", "1.2.3", "--publish-pypi"]) == 1
    assert "UV_PUBLISH_TOKEN" in capsys.readouterr().out


# -- git hook ---------------------------------------------------------------------------------


def test_hook_install_uninstall_roundtrip(repo: Path) -> None:
    ok, _ = ci.install_hook(repo)
    path = ci.hook_path(repo)
    assert ok and path.is_file() and ci.HOOK_MARKER in path.read_text()
    assert "ci --fast" in path.read_text()
    assert ci.install_hook(repo)[0]  # re-install of our own hook is fine
    ok, _ = ci.uninstall_hook(repo)
    assert ok and not path.exists()


def test_hook_refuses_to_overwrite_foreign_hook(repo: Path) -> None:
    path = ci.hook_path(repo)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("#!/bin/sh\necho mine\n")
    ok, msg = ci.install_hook(repo)
    assert not ok and "--force" in msg
    assert path.read_text() == "#!/bin/sh\necho mine\n"
    ok, msg = ci.uninstall_hook(repo)
    assert not ok and path.exists()
    ok, _ = ci.install_hook(repo, force=True)
    assert ok and ci.HOOK_MARKER in path.read_text()


def test_uninstall_without_hook_is_noop(repo: Path) -> None:
    ok, msg = ci.uninstall_hook(repo)
    assert ok and "no pre-push hook" in msg


def test_parser_defaults() -> None:
    args = ci.build_parser().parse_args(["ci", "--fast", "--python", "3.12"])
    assert args.fast and args.fail_fast is False and args.python == "3.12"
    assert ci.build_parser().parse_args(["ci", "--fail-fast"]).fail_fast is True
    rel = ci.build_parser().parse_args(["release", "--version", "1.0.0", "--tag"])
    assert rel.tag and not rel.publish_pypi and rel.publish_docker is None
