"""One-off: quantify what is still worth slimming, with evidence.

Measurements:
1. **Reachability** -- start from the real entry points (FastAPI app, Celery
   tasks, the beat schedule, the CLI scripts) and follow imports inside
   backend/app. Modules no entry point can reach are dead weight in the
   production import graph.
2. **Dead vs frozen** -- an unreachable module that is still imported by the
   test suite is *frozen* (a deliberate capability reserve, e.g. S1 froze the
   rss_directory strategy). An unreachable module nothing imports at all is
   *truly dead*.
3. **Code mass** -- where the lines actually are, so targets rank by size.
"""
import ast
import sys
from collections import defaultdict
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")

BACKEND = Path(__file__).resolve().parent.parent
APP = BACKEND / "app"
TESTS = BACKEND / "tests"
REPO = BACKEND.parent
sys.path.insert(0, str(BACKEND))

KNOWN: set[str] = set()  # every module name under app.* (filled by main)


def module_name(path: Path) -> str:
    rel = path.relative_to(APP).with_suffix("")
    parts = list(rel.parts)
    if parts and parts[-1] == "__init__":
        parts = parts[:-1]
    return "app." + ".".join(parts)


def with_parents(mod: str) -> set[str]:
    """`a.b.c` implies `a` and `a.b` are executed too (parent __init__)."""
    parts = mod.split(".")
    return {".".join(parts[: i + 1]) for i in range(len(parts) - 1)}


def package_of(path: Path, base: Path, prefix: str) -> str:
    """Dotted package a module lives in (its own dir, unless it is __init__)."""
    try:
        rel = path.relative_to(base).with_suffix("")
    except ValueError:
        return prefix  # file lives outside the scanned tree
    parts = list(rel.parts)
    if parts and parts[-1] == "__init__":
        parts = parts[:-1]
    else:
        parts = parts[:-1]  # module file -> its package
    return prefix + ".".join(parts) if parts else prefix


def local_imports(path: Path, base: Path, prefix: str) -> set[str]:
    """Modules under prefix that this file imports (parents included).

    Handles absolute imports (`from app.x import y`, `import app.x`) AND
    relative imports (`from .x import y`, `from ..x import y`) -- the latter
    are how most service packages wire themselves together.
    """
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"))
    except (OSError, SyntaxError):
        return set()
    found: set[str] = set()
    pkg = package_of(path, base, prefix)
    pkg_parts = pkg.split(".")
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                name = alias.name
                if name.startswith(prefix):
                    found.add(name)
                    found |= with_parents(name)
                elif name and (base / name.replace(".", "/")).is_dir():
                    mod = prefix + name
                    found.add(mod)
                    found |= with_parents(mod)
        elif isinstance(node, ast.ImportFrom):
            if node.level and node.level > 0:
                # relative: strip level-1 components from the package
                keep = len(pkg_parts) - (node.level - 1)
                if keep < 0:
                    continue
                head = ".".join(pkg_parts[:keep])
                target = f"{head}.{node.module}" if node.module else head
            elif node.module:
                target = node.module
            else:
                continue
            if target.startswith(prefix):
                found.add(target)
                found |= with_parents(target)
            elif target and (base / target.replace(".", "/")).is_dir():
                mod = prefix + target
                found.add(mod)
                found |= with_parents(mod)
            # `from pkg import submodule` also imports the submodule itself
            if node.names:
                for alias in node.names:
                    sub = f"{target}.{alias.name}"
                    if sub in KNOWN:
                        found.add(sub)
                        found |= with_parents(sub)
    return found


def entry_points() -> set[str]:
    """Real production entry points."""
    entries = {"app.main", "app.tasks.celery_app"}
    for router in (APP / "api" / "routers").glob("*.py"):
        if router.name != "__init__.py":
            entries.add(module_name(router))
    for task in (APP / "tasks").glob("*.py"):
        if task.name != "__init__.py":
            entries.add(module_name(task))
    return entries


def reachable_from(roots: set[str], graph: dict[str, set[str]]) -> set[str]:
    seen: set[str] = set()
    stack = list(roots)
    while stack:
        mod = stack.pop()
        if mod in seen:
            continue
        seen.add(mod)
        stack.extend(graph.get(mod, ()))
    return seen


def main() -> int:
    files = {p: module_name(p) for p in APP.rglob("*.py")}
    by_module = {m: p for p, m in files.items()}
    KNOWN.clear()
    KNOWN.update(by_module)

    graph: dict[str, set[str]] = {}
    for path, mod in files.items():
        graph[mod] = {m for m in local_imports(path, APP, "app.") if m in by_module}

    entries = entry_points()
    reachable = reachable_from(entries, graph)

    # Who imports each module, outside app/ itself?
    importers: dict[str, set[str]] = defaultdict(set)
    for path in list(TESTS.rglob("*.py")) + list((REPO / "scripts").rglob("*.py")) + list(
        (BACKEND / "scripts").rglob("*.py")
    ):
        try:
            rel = path.relative_to(BACKEND)
        except ValueError:
            rel = path
        for mod in local_imports(path, BACKEND, "app."):
            importers[mod].add(str(rel).replace("\\", "/"))

    size = {m: len(p.read_text(encoding="utf-8", errors="replace").splitlines())
            for m, p in by_module.items()}

    unreachable = sorted(set(by_module) - reachable)
    truly_dead = [m for m in unreachable if not importers.get(m)]
    frozen = [m for m in unreachable if importers.get(m)]

    print("=" * 72)
    print("  1. REACHABILITY from the real production entry points")
    print("=" * 72)
    print(f"  entry points     : {len(entries)}  (app.main + celery_app + 14 routers + 5 tasks)")
    print(f"  app modules      : {len(by_module)}")
    print(f"  reachable        : {len(reachable)}")
    print(f"  unreachable      : {len(unreachable)}  ({sum(size[m] for m in unreachable)} lines)")
    print()
    print("  -- TRULY DEAD (nothing in app/, tests/ or scripts/ imports them) --")
    print(f"     {len(truly_dead)} modules, {sum(size[m] for m in truly_dead)} lines")
    for m in sorted(truly_dead, key=lambda x: -size[x]):
        print(f"       {m:<58} {size[m]:>4}")
    print()
    print("  -- FROZEN (unreachable in prod, still imported by tests/scripts) --")
    print(f"     {len(frozen)} modules, {sum(size[m] for m in frozen)} lines")
    for m in sorted(frozen, key=lambda x: -size[x]):
        who = sorted(importers[m])[:2]
        print(f"       {m:<58} {size[m]:>4}  <- {', '.join(who)}")

    print()
    print("=" * 72)
    print("  2. CODE MASS per layer")
    print("=" * 72)
    layers: dict[str, list[int]] = defaultdict(list)
    for m, p in by_module.items():
        rel = p.relative_to(APP)
        key = ".".join(rel.parts[:2]) if len(rel.parts) > 1 else rel.parts[0]
        layers[key].append(size[m])
    for k in sorted(layers, key=lambda k: -sum(layers[k]))[:14]:
        print(f"  {k:<40} {sum(layers[k]):>6} lines / {len(layers[k]):>3} files")

    return 0


if __name__ == "__main__":
    sys.exit(main())
