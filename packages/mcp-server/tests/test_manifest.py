from pathlib import Path
from unittest.mock import patch

import muppet_mcp.config as cfg
from muppet_mcp.tools.manifest import get_workspace_manifest


def test_manifest_renders_state_roles_and_tree(tmp_path: Path):
    """The whole tool was dead for weeks on a `cfg.cfg.` typo that only the state branch hit.

    Nothing else here exercised `manifest.py`, so calling it once — with a project-state.md
    present, which is the branch that crashed — is the check that matters.
    """
    (tmp_path / "_config").mkdir()
    (tmp_path / "_config" / "project-state.md").write_text(
        "# project-state.md\n\n"
        "## Active Project: demo\n\n"
        "**Status:** steps 0-22 closed\n\n"
        "---\n\n"
        "## Parked Projects\n\n"
        "**parked-demo:** on ice\n"
    )
    (tmp_path / "roles" / "engineer").mkdir(parents=True)
    (tmp_path / "resources").mkdir()
    (tmp_path / "resources" / "routing.md").write_text("x")

    with patch.object(cfg, "WORKSPACE_ROOT", tmp_path):
        out = get_workspace_manifest()

    assert (
        "## Active Project: demo" in out
    )  # the name lives in the heading, not the body
    assert (
        "---" not in out.split("## Available Roles")[0]
    )  # the separator is not a content line
    assert "parked-demo" in out
    assert "`engineer`" in out
    assert "routing.md" in out


def test_open_step_is_derived_from_the_folders(tmp_path: Path):
    """The next step is the lowest-numbered one with no output.md, numerically (9 before 10)."""
    (tmp_path / "_config").mkdir()
    (tmp_path / "_config" / "project-state.md").write_text(
        "## Active Project: demo\n\n**Status:** stale on purpose: step 1\n\n---\n"
    )
    steps = tmp_path / "projects" / "demo" / "steps"
    for name, closed, calls in (
        ("01_a", True, "pick a colour"),
        ("02_b", True, "none"),
        ("03_r", True, None),
        ("10_d", False, "none"),
        ("9_c", False, "Q1 (blocking)"),
    ):
        (steps / name / "output").mkdir(parents=True)
        if closed:
            (steps / name / "output" / "output.md").write_text("done")
        calls_line = (
            f"**Founder calls waiting:** {calls}"
            if calls
            else "**Founder rulings 11-22:** all taken"  # an answer, not a gate
        )
        (steps / name / "STATE.md").write_text(
            f"**Rung:** 2\n**Next action:** build slice 3\n{calls_line}\n"
        )
    (steps / "_templates").mkdir()

    with patch.object(cfg, "WORKSPACE_ROOT", tmp_path):
        out = get_workspace_manifest()

    assert "## Open Step: 9_c" in out
    assert "- Next action: build slice 3" in out
    assert "- Founder calls: Q1 (blocking)" in out
    assert (
        "Closed steps still listing founder calls (1): 01." in out
    )  # 02 none, 03 rulings
