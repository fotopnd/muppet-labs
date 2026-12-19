import re
from pathlib import Path

import muppet_mcp.config as cfg


def get_workspace_manifest() -> str:
    """Return a compressed ICM workspace state. Replaces the 5-file session-start read."""
    parts: list[str] = []

    parts.append("# Muppet-Labs Workspace Manifest\n")

    state_path = cfg.WORKSPACE_ROOT / "_config" / "project-state.md"
    if state_path.exists():
        content = state_path.read_text()
        parts.append(_parse_project_state(content))
        m = re.search(r"^## Active Project: *(\S+)", content, flags=re.MULTILINE)
        if m:
            parts.append(_open_step(m.group(1)))
    else:
        parts.append("**project-state.md not found**\n")

    parts.append(_list_roles())
    parts.append(_workspace_tree())

    return "\n".join(parts)


def _parse_project_state(content: str) -> str:
    lines = content.splitlines()

    in_active = False
    in_parked = False
    name = ""
    active_lines: list[str] = []
    parked_names: list[str] = []

    for line in lines:
        if line.startswith("## Active Project"):
            # `## Active Project: demo` — the name is the one fact the section is for, and
            # skipping the heading wholesale threw it away.
            name = line.removeprefix("## Active Project").lstrip(": ").strip()
            in_active = True
            in_parked = False
            continue
        if in_active and line.startswith("---"):
            in_active = False
            continue
        if line.startswith("## Parked Projects"):
            in_active = False
            in_parked = True
            continue
        if line.startswith("## ") and in_active:
            in_active = False
        if line.startswith("## ") and in_parked:
            in_parked = False

        if in_active and line.strip():
            active_lines.append(line)

        if in_parked:
            # Extract bold project name: **name:** at line start
            m = re.match(r"\*\*([^*]+)\*\*", line)
            if m:
                parked_names.append(m.group(1).rstrip(":"))

    out: list[str] = [f"## Active Project: {name}\n" if name else "## Active Project\n"]
    out.extend(
        active_lines[:12]
    )  # cap to avoid bloat from long sequence position lines
    out.append("")
    if parked_names:
        out.append("## Parked Projects\n")
        for name in parked_names:
            out.append(f"- {name}")
        out.append("")

    return "\n".join(out)


def _step_key(d: Path) -> tuple[int, str]:
    m = re.match(r"(\d+)(.*)", d.name)
    return (int(m.group(1)), m.group(2)) if m else (0, d.name)


def _state_fields(step: Path) -> dict[str, str]:
    """`**Field:** value` lines of a step's STATE.md, keyed by the field's first word, lowercased."""
    state = step / "STATE.md"
    if not state.exists():
        return {}
    fields: dict[str, str] = {}
    for m in re.finditer(
        r"^\*\*([^*:]+)[^*]*:\*\* *(.*)$", state.read_text(), flags=re.MULTILINE
    ):
        key = m.group(1).split()[0].lower()
        if key not in fields:
            fields[key] = m.group(2).strip()
            fields[f"_{key}_label"] = m.group(0).split(":**")[0].lower()
    return fields


def _open_calls(fields: dict[str, str]) -> str:
    # Only "Founder calls waiting" is a gate; "Founder calls:" / "Founder rulings" record answers.
    calls = (
        fields.get("founder", "")
        if fields.get("_founder_label", "").find("waiting") >= 0
        else ""
    )
    return "" if not calls or calls.lower().startswith("none") else calls


def _open_step(project: str) -> str:
    """The next step, derived from the folders: the lowest `steps/NN_*` with no output.md.

    A position written down by hand goes stale.
    Derived, it cannot. Closed steps whose STATE still lists founder calls are named too: a call
    left in a closed step is a gate nobody will ever resolve.
    """
    steps_dir = cfg.WORKSPACE_ROOT / "projects" / project / "steps"
    if not steps_dir.is_dir():
        return ""
    numbered = sorted(
        (d for d in steps_dir.iterdir() if d.is_dir() and d.name[:1].isdigit()),
        key=_step_key,
    )
    open_steps = [d for d in numbered if not (d / "output" / "output.md").exists()]
    out: list[str] = []
    if open_steps:
        step = open_steps[0]
        fields = _state_fields(step)
        out.append(f"## Open Step: {step.name}\n")
        out.append(f"- STATE: `projects/{project}/steps/{step.name}/STATE.md`")
        for key, label in (("rung", "Rung"), ("next", "Next action")):
            if key in fields:
                out.append(f"- {label}: {fields[key]}")
        out.append(f"- Founder calls: {_open_calls(fields) or 'none'}")
    else:
        out.append("## Open Step: none — the next is the next `docs/ROADMAP.md` row\n")
    lingering = [
        d.name.split("_")[0]
        for d in numbered
        if d not in open_steps and _open_calls(_state_fields(d))
    ]
    if lingering:
        out.append(
            f"- Closed steps still listing founder calls ({len(lingering)}): "
            + ", ".join(lingering)
            + ". Triage: rule each into DECISIONS, move it to the open step, or clear it."
        )
    out.append("")
    return "\n".join(out)


def _list_roles() -> str:
    roles_dir = cfg.WORKSPACE_ROOT / "roles"
    if not roles_dir.exists():
        return ""
    roles = sorted(
        p.name for p in roles_dir.iterdir() if p.is_dir() and not p.name.startswith(".")
    )
    return "## Available Roles\n\n" + ", ".join(f"`{r}`" for r in roles) + "\n"


def _workspace_tree() -> str:
    lines: list[str] = ["\n## Workspace Tree (noise-filtered)\n```"]
    _walk(cfg.WORKSPACE_ROOT, lines, prefix="", depth=0, max_depth=2)
    lines.append("```")
    return "\n".join(lines)


def _walk(
    path: Path, lines: list[str], prefix: str, depth: int, max_depth: int
) -> None:
    if depth > max_depth:
        return

    try:
        children = sorted(path.iterdir(), key=lambda p: (p.is_file(), p.name))
    except PermissionError:
        return

    dirs = [c for c in children if c.is_dir() and not _skip_dir(c, path)]
    files = [c for c in children if c.is_file() and not c.name.startswith(".")]

    for d in dirs:
        lines.append(f"{prefix}{d.name}/")
        _walk(d, lines, prefix + "  ", depth + 1, max_depth)

    if depth == max_depth and dirs:
        return

    for f in files[:10]:  # cap files per directory
        lines.append(f"{prefix}{f.name}")
    if len(files) > 10:
        lines.append(f"{prefix}... ({len(files) - 10} more files)")


def _skip_dir(d: Path, parent: Path) -> bool:
    if d.name.startswith("."):
        return True
    if d.name in cfg.NOISE_DIRS:
        return True
    # Skip resources/{models,datasets,evals} subdirs
    if parent.name == "resources" and d.name in cfg.NOISE_RESOURCE_SUBDIRS:
        return True
    return False
