import re
import shutil
from datetime import date
from pathlib import Path

import muppet_mcp.config as cfg
from muppet_mcp.telemetry import log_event


def _project_role_dir(role_name: str, project_name: str) -> Path | None:
    """The project-scoped role dir (projects/<project_name>/roles/<role_name>/),
    if the project actually has one. Returns None for root-level work or a
    project that hasn't scoped this role."""
    if not project_name:
        return None
    candidate = cfg.WORKSPACE_ROOT / "projects" / project_name / "roles" / role_name
    return candidate if candidate.exists() else None


def _resolve_context_path(role_dir: Path, global_role_dir: Path) -> Path:
    """A project-scoped CONTEXT.md override wins if present (e.g. demo's
    architect/implementer roles extend the global contract); otherwise fall
    back to the global one even when role_dir itself is project-scoped."""
    local = role_dir / "CONTEXT.md"
    return local if local.exists() else global_role_dir / "CONTEXT.md"


def load_role_context(role_name: str, project_name: str = "") -> str:
    """Return a role's CONTEXT.md plus the resource files listed in its Inputs table.

    Pass project_name for a project that keeps its own roles/<role_name>/ tree
    (e.g. demo) — its output/archive dirs are used instead of the workspace
    root's, and its own CONTEXT.md override is preferred if one exists.
    """
    global_role_dir = cfg.WORKSPACE_ROOT / "roles" / role_name
    project_dir = _project_role_dir(role_name, project_name)
    role_dir = project_dir or global_role_dir
    context_path = _resolve_context_path(role_dir, global_role_dir)

    if not context_path.exists():
        available = [
            p.name for p in (cfg.WORKSPACE_ROOT / "roles").iterdir() if p.is_dir()
        ]
        return f"ERROR: Role '{role_name}' not found. Available: {', '.join(sorted(available))}"

    context = context_path.read_text()
    parts: list[str] = [f"=== roles/{role_name}/CONTEXT.md ===\n{context}"]

    for resource_path in _parse_resource_inputs(context):
        full_path = cfg.WORKSPACE_ROOT / resource_path
        if full_path.exists():
            parts.append(f"\n=== {resource_path} ===\n{full_path.read_text()}")
        else:
            parts.append(
                f"\n=== {resource_path} ===\n[NOTE: file contains a pattern placeholder — specify language before loading, e.g. resources/python-conventions.md]"
            )

    output_path = role_dir / "output" / "output.md"
    if output_path.exists():
        output_label = output_path.relative_to(cfg.WORKSPACE_ROOT)
        parts.append(
            f"\n=== {output_label} (existing — resuming?) ===\n{output_path.read_text()}"
        )

    return "\n".join(parts)


def transition_role(from_role: str, to_role: str, project_name: str) -> str:
    """
    Archive the current role's output, then return the next role's full context.
    Enforces the archiving rule and the one-role-at-a-time gate from routing.md.
    """
    from_dir = _project_role_dir(from_role, project_name) or (
        cfg.WORKSPACE_ROOT / "roles" / from_role
    )
    output_path = from_dir / "output" / "output.md"

    if not output_path.exists():
        rel = output_path.relative_to(cfg.WORKSPACE_ROOT)
        return (
            f"ERROR: {rel} does not exist. "
            f"The {from_role} role must write its output before transitioning to {to_role}."
        )

    archive_dir = from_dir / "archive"
    archive_dir.mkdir(exist_ok=True)
    archive_name = f"{date.today().isoformat()}-{project_name}-output.md"
    archive_path = archive_dir / archive_name
    shutil.copy2(output_path, archive_path)

    log_event(
        tool="transition_role",
        action="archive",
        files_affected=[str(archive_path.relative_to(cfg.WORKSPACE_ROOT))],
        from_role=from_role,
        to_role=to_role,
        project=project_name,
    )

    result = load_role_context(to_role, project_name)
    archived_rel = archive_path.relative_to(cfg.WORKSPACE_ROOT)
    output_rel = output_path.relative_to(cfg.WORKSPACE_ROOT)
    return f"✓ Archived {output_rel} → {archived_rel}\n\n{result}"


def _parse_resource_inputs(context: str) -> list[str]:
    """Extract resource file paths from the Inputs table in a role CONTEXT.md."""
    paths: list[str] = []
    for line in context.splitlines():
        # Match table rows where first column is Resources or Skills
        if not re.match(r"\|\s*(Resources|Skills)\s*\|", line):
            continue
        # Extract backtick-quoted path from second column
        m = re.search(r"`(resources/[^`]+|skills/[^`]+)`", line)
        if m:
            paths.append(m.group(1))
    return paths
