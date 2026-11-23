"""Database endpoint helper: read / switch / probe the app's DATABASE_URL.

Why this exists
---------------
2026-11-23: the CVM that hosts the production database (134.175.247.82:5432)
went unreachable at 17:45 and stayed that way for ~24 hours. Nothing noticed.
The watchdog only probed the LOCAL PostgreSQL port (5433) -- which was
perfectly healthy -- while the application was actually talking to the dead
CVM. Every celery fetch round failed with "cannot access network location"
and the monitoring dashboard showed a green local database.

So the question that matters is not "is some postgres running" but
"is the database the APPLICATION is configured to use reachable and usable".

This module is that question, in one place:

* ``status``       -- which endpoint is configured, and is it alive?
* ``probe``        -- reachability + a real ``SELECT 1`` (no secrets printed)
* ``switch``       -- point ``backend/.env`` at the local copy or the CVM
* ``repair-role``  -- make sure the application role exists locally

Design constraints
------------------
* stdlib only (no asyncpg import at module level) so the watchdog can import
  it without the backend venv. The real query is attempted through asyncpg
  when it is importable, and degrades to a TCP probe otherwise.
* Never prints the password. ``describe_target`` masks it.
* The password is read from ``backend/.env`` at call time; it is never
  echoed, never logged, never written to a report.

Usage:
    python scripts\\db_endpoint.py status
    python scripts\\db_endpoint.py probe
    python scripts\\db_endpoint.py switch local
    python scripts\\db_endpoint.py switch cvm
    python scripts\\db_endpoint.py repair-role
"""
from __future__ import annotations

import argparse
import asyncio
import contextlib
import re
import shutil
import socket
import sys
from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse, urlunparse

SCRIPT_DIR = Path(__file__).resolve().parent
PROJECT_DIR = SCRIPT_DIR.parent
BACKEND_DIR = PROJECT_DIR / "backend"
ENV_PATH = BACKEND_DIR / ".env"

# Known endpoints. The passwords live in backend/.env -- these templates only
# carry the shape, the password is filled in from whatever is already there.
LOCAL_HOST, LOCAL_PORT = "127.0.0.1", 5433
CVM_HOST, CVM_PORT = "134.175.247.82", 5432

DEFAULT_TIMEOUT = 8.0


def read_env_value(key: str, env_path: Path = ENV_PATH) -> str | None:
    """Read one key from a .env file without depending on python-dotenv.

    The .env file is ASCII by project rule (see CLAUDE.md), but tolerate
    UTF-8 anyway so a stray character cannot break the watchdog.
    """
    try:
        text = env_path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    match = re.search(rf"^{re.escape(key)}\s*=\s*(.+)$", text, re.MULTILINE)
    if not match:
        return None
    value = match.group(1).strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
        value = value[1:-1]
    return value


def configured_url(env_path: Path = ENV_PATH) -> str | None:
    """The DATABASE_URL the application will use (backend/.env is the truth)."""
    url = read_env_value("DATABASE_URL", env_path)
    if not url:
        return None
    # An environment variable would shadow the .env file for pydantic-settings.
    import os

    return os.environ.get("DATABASE_URL") or url


def parse_target(url: str) -> dict[str, object]:
    """Split a DATABASE_URL into its parts. The password is NOT returned."""
    parsed = urlparse(url)
    return {
        "host": parsed.hostname or "127.0.0.1",
        "port": parsed.port or 5432,
        "database": (parsed.path or "/info_aggregator").lstrip("/"),
        "user": parsed.username or "",
        "scheme": parsed.scheme,
    }


def describe_target(url: str) -> str:
    """Human readable endpoint description WITHOUT the password."""
    info = parse_target(url)
    return f"{info['host']}:{info['port']}/{info['database']}"


def is_local(url: str) -> bool:
    info = parse_target(url)
    return str(info["host"]) in {"127.0.0.1", "localhost", "::1"}


def tcp_probe(host: str, port: int, timeout: float = DEFAULT_TIMEOUT) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


async def _asyncpg_probe(url: str, timeout: float) -> tuple[bool, str]:
    """Try a real ``SELECT 1``. Returns (ok, detail)."""
    try:
        import asyncpg  # noqa: PLC0415 - optional dependency, probed lazily
    except ImportError:
        return False, "asyncpg unavailable"

    dsn = url.replace("postgresql+asyncpg://", "postgresql://", 1)
    ssl_enabled = (read_env_value("DATABASE_SSL") or "false").strip().lower() in {
        "1",
        "true",
        "yes",
        "on",
    }
    conn = None
    try:
        conn = await asyncpg.connect(
            dsn=dsn,
            timeout=timeout,
            ssl=True if ssl_enabled else None,
        )
        value = await conn.fetchval("SELECT 1")
        return value == 1, "SELECT 1 ok" if value == 1 else f"unexpected value {value!r}"
    except Exception as exc:  # noqa: BLE001 - any failure is a failed probe
        return False, f"{type(exc).__name__}: {exc}"
    finally:
        if conn is not None:
            with contextlib.suppress(Exception):
                await conn.close()


def probe_database(
    url: str | None = None, timeout: float = DEFAULT_TIMEOUT
) -> dict[str, object]:
    """Check that the configured database is reachable and usable.

    Returns a dict with ``ok``, ``endpoint``, ``reachable`` (TCP level) and
    ``detail`` (human readable, never contains the password).
    """
    url = url or configured_url()
    if not url:
        return {
            "ok": False,
            "endpoint": "(not configured)",
            "reachable": False,
            "detail": "DATABASE_URL is not set in backend/.env",
        }

    info = parse_target(url)
    host, port = str(info["host"]), int(info["port"])
    endpoint = describe_target(url)

    reachable = tcp_probe(host, port, timeout=timeout)
    if not reachable:
        return {
            "ok": False,
            "endpoint": endpoint,
            "reachable": False,
            "detail": f"TCP connect to {host}:{port} failed",
        }

    try:
        ok, detail = asyncio.run(_asyncpg_probe(url, timeout))
    except Exception as exc:  # noqa: BLE001 - asyncio plumbing must not throw
        ok, detail = False, f"{type(exc).__name__}: {exc}"

    return {
        "ok": ok,
        "endpoint": endpoint,
        "reachable": True,
        "detail": detail,
    }


def target_url(target: str) -> str | None:
    """Build the URL for a known endpoint, reusing the configured credentials.

    Lets an operator ask "is the CVM back yet?" without putting a password on
    the command line.
    """
    url = configured_url()
    if not url:
        return None
    parsed = urlparse(url)
    if target == "local":
        host, port = LOCAL_HOST, LOCAL_PORT
    elif target == "cvm":
        host, port = CVM_HOST, CVM_PORT
    else:
        return None
    netloc = parsed.netloc
    if parsed.username:
        netloc = f"{parsed.username}:{parsed.password or ''}@{host}:{port}"
    else:
        netloc = f"{host}:{port}"
    return urlunparse(
        (parsed.scheme, netloc, parsed.path, parsed.params, parsed.query,
         parsed.fragment)
    )


def _replace_in_env(old: str, new: str, env_path: Path = ENV_PATH) -> None:
    """Rewrite DATABASE_URL in place, keeping a timestamped backup.

    The file is rewritten byte-wise so the original line endings survive --
    read_text()/write_text() would silently turn a CRLF .env into an LF one.
    """
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    backup = env_path.with_name(f"{env_path.name}.bak-{stamp}")
    shutil.copy2(env_path, backup)

    raw = env_path.read_bytes().decode("utf-8", errors="replace")
    newline = "\r\n" if "\r\n" in raw else "\n"
    lines = raw.splitlines()
    out: list[str] = []
    replaced = False
    for line in lines:
        if re.match(r"^DATABASE_URL\s*=", line):
            out.append(f"DATABASE_URL={new}")
            replaced = True
        else:
            out.append(line)
    if not replaced:
        out.append(f"DATABASE_URL={new}")
    env_path.write_bytes((newline.join(out) + newline).encode("utf-8"))

    print(f"backup: {backup.name}")
    print(f"DATABASE_URL -> {describe_target(new)}")


def switch(target: str) -> int:
    """Point backend/.env at the local copy (``local``) or the CVM (``cvm``)."""
    url = configured_url()
    if not url:
        print("DATABASE_URL not found in backend/.env", file=sys.stderr)
        return 1

    parsed = urlparse(url)
    password = parsed.password or ""
    user = parsed.username or "infagg"
    dbname = (parsed.path or "/info_aggregator").lstrip("/")

    if target == "local":
        host, port = LOCAL_HOST, LOCAL_PORT
    elif target == "cvm":
        host, port = CVM_HOST, CVM_PORT
    else:
        print(f"unknown target {target!r} (use local|cvm)", file=sys.stderr)
        return 1

    new = urlunparse(
        (parsed.scheme, f"{user}:{password}@{host}:{port}/{dbname}", "", "", "", "")
    )
    _replace_in_env(url, new)
    return 0


def repair_local_role() -> int:
    """Make sure the application role exists in the local cluster.

    2026-11-23: the local cluster was restored from the 11-18 migration
    snapshot, but the ``infagg`` role was only ever created on the CVM
    (see backend/scripts/cvm_pg_setup.py). Pointing DATABASE_URL back at
    127.0.0.1:5433 therefore failed with
    ``FATAL: role "infagg" does not exist``.
    """
    url = configured_url()
    if not url:
        print("DATABASE_URL not found in backend/.env", file=sys.stderr)
        return 1
    if not is_local(url):
        print(
            "refusing to touch a non-local endpoint "
            f"({describe_target(url)}) - repair-role only applies to 127.0.0.1",
            file=sys.stderr,
        )
        return 1

    try:
        import asyncpg  # noqa: PLC0415
    except ImportError:
        print("asyncpg unavailable - run with backend\\venv\\Scripts\\python.exe",
              file=sys.stderr)
        return 1

    parsed = urlparse(url)
    password = parsed.password or ""
    user = parsed.username or "infagg"
    info = parse_target(url)
    host, port = str(info["host"]), int(info["port"])

    async def _run() -> int:
        admin = await asyncpg.connect(
            dsn=f"postgresql://postgres@{host}:{port}/postgres", timeout=10
        )
        try:
            exists = await admin.fetchval(
                "SELECT 1 FROM pg_roles WHERE rolname = $1", user
            )
            if exists:
                stmt = await admin.fetchval(
                    "SELECT format('ALTER ROLE %I WITH LOGIN CREATEDB PASSWORD %L',"
                    " $1::text, $2::text)",
                    user,
                    password,
                )
                await admin.execute(stmt)
                print(f"role {user}: exists -> attributes refreshed")
            else:
                stmt = await admin.fetchval(
                    "SELECT format('CREATE ROLE %I WITH LOGIN CREATEDB PASSWORD %L',"
                    " $1::text, $2::text)",
                    user,
                    password,
                )
                await admin.execute(stmt)
                print(f"role {user}: created")

            for db in (info["database"], f"{info['database']}_shadow"):
                exists_db = await admin.fetchval(
                    "SELECT 1 FROM pg_database WHERE datname = $1", db
                )
                if not exists_db:
                    continue
                await admin.execute(f'ALTER DATABASE "{db}" OWNER TO "{user}"')
                await admin.execute(
                    f'GRANT ALL PRIVILEGES ON DATABASE "{db}" TO "{user}"'
                )
                conn = await asyncpg.connect(
                    dsn=f"postgresql://postgres@{host}:{port}/{db}", timeout=10
                )
                try:
                    await conn.execute(f'GRANT ALL ON SCHEMA public TO "{user}"')
                    await conn.execute(
                        f'GRANT ALL ON ALL TABLES IN SCHEMA public TO "{user}"'
                    )
                    await conn.execute(
                        f'GRANT ALL ON ALL SEQUENCES IN SCHEMA public TO "{user}"'
                    )
                    await conn.execute(
                        f'ALTER DEFAULT PRIVILEGES IN SCHEMA public '
                        f'GRANT ALL ON TABLES TO "{user}"'
                    )
                    await conn.execute(
                        f'ALTER DEFAULT PRIVILEGES IN SCHEMA public '
                        f'GRANT ALL ON SEQUENCES TO "{user}"'
                    )
                finally:
                    await conn.close()
                print(f"db {db}: grants applied")
            return 0
        finally:
            await admin.close()

    return asyncio.run(_run())


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "command",
        choices=("status", "probe", "switch", "repair-role"),
        help="what to do",
    )
    parser.add_argument(
        "target",
        nargs="?",
        choices=("local", "cvm"),
        help="endpoint for 'switch'",
    )
    parser.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT)
    parser.add_argument(
        "--endpoint",
        choices=("configured", "local", "cvm"),
        default="configured",
        help="which endpoint to probe (default: the one in backend/.env)",
    )
    args = parser.parse_args()

    if args.command == "switch":
        if not args.target:
            parser.error("switch needs a target: local|cvm")
        return switch(args.target)

    if args.command == "repair-role":
        return repair_local_role()

    url = configured_url()
    if args.endpoint != "configured":
        url = target_url(args.endpoint) or url

    result = probe_database(url, timeout=args.timeout)
    if args.command == "status":
        print(f"DATABASE_URL endpoint : {result['endpoint']}")
        print(f"local or remote       : {'local' if url and is_local(url) else 'remote'}")
        print(f"TCP reachable         : {result['reachable']}")
    print(f"query check           : {result['detail']}")
    print(f"result                : {'OK' if result['ok'] else 'FAIL'}")
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
