import pytest
from pathlib import Path
from unittest.mock import patch

import muppet_mcp.config as cfg


@pytest.fixture()
def workspace(tmp_path: Path):
    with patch.object(cfg, "WORKSPACE_ROOT", tmp_path):
        with patch.object(cfg, "TELEMETRY_PATH", tmp_path / ".mcp" / "telemetry.json"):
            yield tmp_path


def _make_role(
    workspace: Path, role_name: str, context: str, output: str | None = None
) -> None:
    role_dir = workspace / "roles" / role_name
    (role_dir / "output").mkdir(parents=True)
    (role_dir / "CONTEXT.md").write_text(context)
    if output is not None:
        (role_dir / "output" / "output.md").write_text(output)


_BRIEF_CONTEXT = """\
## Identity
Brief role.

## Inputs

| Source | File | Notes |
|--------|------|-------|
| Resources | `resources/vibecoding-style.md` | Style guide |
"""


def test_load_role_context_returns_context_and_resources(workspace: Path) -> None:
    from muppet_mcp.tools.role import load_role_context

    _make_role(workspace, "brief", _BRIEF_CONTEXT)
    (workspace / "resources").mkdir()
    (workspace / "resources" / "vibecoding-style.md").write_text("vibe content")

    result = load_role_context("brief")
    assert "=== roles/brief/CONTEXT.md ===" in result
    assert "Brief role." in result
    assert "=== resources/vibecoding-style.md ===" in result
    assert "vibe content" in result


def test_load_role_context_unknown_role_returns_error(workspace: Path) -> None:
    from muppet_mcp.tools.role import load_role_context

    (workspace / "roles").mkdir()
    result = load_role_context("nonexistent")
    assert result.startswith("ERROR:")


def test_load_role_context_includes_existing_output(workspace: Path) -> None:
    from muppet_mcp.tools.role import load_role_context

    _make_role(workspace, "brief", _BRIEF_CONTEXT, output="prior output content")
    (workspace / "resources").mkdir()
    result = load_role_context("brief")
    assert "prior output content" in result
    assert "resuming" in result


def test_transition_role_archives_and_returns_next_context(workspace: Path) -> None:
    from muppet_mcp.tools.role import transition_role

    _make_role(workspace, "brief", "brief context", output="brief output")
    _make_role(workspace, "planner", "planner context")

    result = transition_role("brief", "planner", "my-project")
    assert "✓ Archived" in result
    archive_dir = workspace / "roles" / "brief" / "archive"
    archived = list(archive_dir.glob("*my-project-output.md"))
    assert len(archived) == 1
    assert archived[0].read_text() == "brief output"
    assert "planner context" in result


def test_transition_role_no_output_returns_error(workspace: Path) -> None:
    from muppet_mcp.tools.role import transition_role

    _make_role(workspace, "brief", "brief context")  # no output.md
    _make_role(workspace, "planner", "planner context")

    result = transition_role("brief", "planner", "my-project")
    assert result.startswith("ERROR:")
    assert "output" in result.lower()


def _make_project_role(
    workspace: Path,
    project: str,
    role_name: str,
    output: str | None = None,
    context: str | None = None,
) -> None:
    role_dir = workspace / "projects" / project / "roles" / role_name
    (role_dir / "output").mkdir(parents=True)
    if context is not None:
        (role_dir / "CONTEXT.md").write_text(context)
    if output is not None:
        (role_dir / "output" / "output.md").write_text(output)


def test_load_role_context_prefers_project_scoped_output(workspace: Path) -> None:
    """Reproduces the real bug hit in the demo session: a project-scoped
    role's output.md must win over an unrelated root-level output.md for the
    same role name."""
    from muppet_mcp.tools.role import load_role_context

    _make_role(workspace, "planner", _BRIEF_CONTEXT, output="unrelated root-level plan")
    (workspace / "resources").mkdir()
    (workspace / "resources" / "vibecoding-style.md").write_text("vibe content")
    _make_project_role(workspace, "demo", "planner", output="demo project plan")

    result = load_role_context("planner", project_name="demo")
    assert "demo project plan" in result
    assert "unrelated root-level plan" not in result
    assert "projects/demo/roles/planner/output/output.md" in result


def test_load_role_context_falls_back_to_global_context_for_project_override(
    workspace: Path,
) -> None:
    """A project role dir without its own CONTEXT.md (e.g. demo's reviewer/
    retro) should still read the global contract, not error."""
    from muppet_mcp.tools.role import load_role_context

    _make_role(workspace, "reviewer", _BRIEF_CONTEXT)
    (workspace / "resources").mkdir()
    (workspace / "resources" / "vibecoding-style.md").write_text("vibe content")
    _make_project_role(workspace, "demo", "reviewer", output="demo review")

    result = load_role_context("reviewer", project_name="demo")
    assert "Brief role." in result  # global CONTEXT.md content
    assert "demo review" in result  # project-scoped output


def test_load_role_context_project_override_context_wins(workspace: Path) -> None:
    """A project role dir WITH its own CONTEXT.md (e.g. demo's architect)
    should use that override, not the global contract."""
    from muppet_mcp.tools.role import load_role_context

    _make_role(workspace, "architect", _BRIEF_CONTEXT)
    _make_project_role(
        workspace, "demo", "architect", context="demo architect override"
    )

    result = load_role_context("architect", project_name="demo")
    assert "demo architect override" in result
    assert "Brief role." not in result


def test_load_role_context_no_project_name_uses_root_role(workspace: Path) -> None:
    """Backward compatibility: omitting project_name behaves exactly as before."""
    from muppet_mcp.tools.role import load_role_context

    _make_role(workspace, "brief", _BRIEF_CONTEXT, output="root output")
    (workspace / "resources").mkdir()
    (workspace / "resources" / "vibecoding-style.md").write_text("vibe content")

    result = load_role_context("brief")
    assert "root output" in result


def test_transition_role_archives_to_project_scoped_archive_dir(
    workspace: Path,
) -> None:
    """The bug that motivated this fix: transition_role must archive into the
    project's own archive/ dir, not the workspace-root role's."""
    from muppet_mcp.tools.role import transition_role

    _make_role(workspace, "planner", "root planner context", output="root plan")
    _make_project_role(workspace, "demo", "planner", output="demo plan")
    _make_project_role(workspace, "demo", "architect", context="architect override")

    result = transition_role("planner", "architect", "demo")

    assert "✓ Archived" in result
    root_archive = workspace / "roles" / "planner" / "archive"
    project_archive = workspace / "projects" / "demo" / "roles" / "planner" / "archive"
    assert not root_archive.exists() or not list(root_archive.glob("*demo*"))
    archived = list(project_archive.glob("*demo-output.md"))
    assert len(archived) == 1
    assert archived[0].read_text() == "demo plan"
    # root-level output.md must be untouched
    assert (
        workspace / "roles" / "planner" / "output" / "output.md"
    ).read_text() == "root plan"
