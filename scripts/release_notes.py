#!/usr/bin/env python3
"""Release notes by script, no model (REQ-SCR-006, REQ-REL-003).

  release_notes.py --version 1.4.0 --since v1.3.0 [--out .factory/out/notes/notes.md]

One section per feature whose specs changed since the tag (title, REQ count),
then the `feat` and `fix` Conventional Commits. Other commit types are left out.
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import factory_lib as fl  # noqa: E402
import factory_state as fs  # noqa: E402

CC_RE = re.compile(r"^(feat|fix|perf)(\([^)]*\))?(!)?:\s*(.+)$")


def feature_line(d: Path) -> str | None:
    req = d / "requirements.md"
    if not req.exists():
        return None
    fm, _ = fl.parse_front_matter(req.read_text())
    title = re.sub(r":\s*Requirements$", "", (fm or {}).get("title") or d.name)
    reqs = [r for r in fl.parse_requirements(req.read_text()) if not r.placeholder]
    func = sum(r.functional for r in reqs)
    return f"- **{title}** (`{d.name}`): {func} functional requirement{'s' if func != 1 else ''}"


def commit_sections(subjects: list[str]) -> dict[str, list[str]]:
    out = {"Breaking changes": [], "Features": [], "Fixes": [], "Performance": []}
    for s in subjects:
        m = CC_RE.match(s.strip())
        if not m or "[skip ci]" in s:
            continue
        kind, scope, bang, text = m.groups()
        text = text.strip()
        scope = scope.strip("()") if scope else ""
        line = f"- {text}" + (f" ({scope})" if scope else "")
        if bang:
            out["Breaking changes"].append(line)
        out[{"feat": "Features", "fix": "Fixes", "perf": "Performance"}[kind]].append(line)
    return out


def build(root: Path, version: str, since: str | None) -> str:
    rng = f"{since}..HEAD" if since else "HEAD"
    subjects = [s for s in fl.git(root, "log", "--no-merges", "--format=%s", rng).splitlines() if s.strip()]
    feats = [ln for d in fs.features_since(root, since or None) if (ln := feature_line(d))]
    parts = [f"## v{version}", ""]
    if feats:
        parts += ["### Features delivered", *feats, ""]
    for head, lines in commit_sections(subjects).items():
        if lines:
            parts += [f"### {head}", *sorted(set(lines), key=lines.index), ""]
    if len(parts) == 2:
        parts += ["Maintenance release: no feature or fix commits since the previous version.", ""]
    return "\n".join(parts)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--root")
    ap.add_argument("--version", required=True)
    ap.add_argument("--since", default="")
    ap.add_argument("--out", default=".factory/out/notes/notes.md")
    a = ap.parse_args(argv)
    root = Path(a.root).resolve() if a.root else fl.repo_root()
    text = build(root, a.version, a.since or None)
    out = root / a.out
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(text)
    print(out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
