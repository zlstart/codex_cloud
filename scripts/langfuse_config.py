"""Create local Langfuse credentials and validate its project without printing secrets."""

from __future__ import annotations

import base64
import json
import os
import secrets
import sys
import urllib.error
import urllib.request
from pathlib import Path


def read_env(path: Path) -> dict[str, str]:
    if path.is_symlink() or not path.is_file():
        raise ValueError(f"Expected a regular configuration file: {path.name}")
    return dict(
        line.split("=", 1)
        for line in path.read_text().splitlines()
        if line and not line.startswith("#")
    )


def write_new(path: Path, values: dict[str, str]) -> None:
    # Exclusive creation never truncates a user's existing secrets or follows a link.
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "w") as stream:
        stream.write("# Local secrets. Gitignored; do not share or commit.\n")
        stream.writelines(f"{key}={value}\n" for key, value in values.items())


def initialize(root: Path) -> None:
    server_path = root / ".env.langfuse"
    app_path = root / ".env.langfuse.app"
    if not server_path.exists() and not server_path.is_symlink():
        if app_path.exists() or app_path.is_symlink():
            raise ValueError(".env.langfuse is missing; restore it before creating a new instance.")
        server = {
            "LANGFUSE_PORT": "3000",
            "LANGFUSE_MEDIA_PORT": "9090",
            "LANGFUSE_PROJECT_ID": "famsun-local",
            "LANGFUSE_ADMIN_EMAIL": "admin@famsun.local",
            "LANGFUSE_PUBLIC_KEY": "pk-lf-" + secrets.token_hex(16),
            "LANGFUSE_SECRET_KEY": "sk-lf-" + secrets.token_hex(32),
        }
        for name in (
            "POSTGRES_PASSWORD", "CLICKHOUSE_PASSWORD", "REDIS_PASSWORD", "MINIO_PASSWORD",
            "SALT", "ENCRYPTION_KEY", "NEXTAUTH_SECRET", "ADMIN_PASSWORD",
        ):
            server[f"LANGFUSE_{name}"] = secrets.token_hex(32)
        write_new(server_path, server)
    server = read_env(server_path)
    # Keep an existing application configuration, including its privacy choice.
    if not app_path.exists() and not app_path.is_symlink():
        port = int(server["LANGFUSE_PORT"])
        if not 1 <= port <= 65535:
            raise ValueError("LANGFUSE_PORT must be between 1 and 65535.")
        write_new(app_path, {
            "AGENT_TRACING_ENABLED": "true",
            "AGENT_TRACING_INCLUDE_SENSITIVE_DATA": "true",
            "LANGFUSE_BASE_URL": f"http://127.0.0.1:{port}",
            "LANGFUSE_PUBLIC_BASE_URL": f"http://127.0.0.1:{port}",
            "LANGFUSE_PUBLIC_KEY": server["LANGFUSE_PUBLIC_KEY"],
            "LANGFUSE_SECRET_KEY": server["LANGFUSE_SECRET_KEY"],
            "LANGFUSE_PROJECT_ID": server["LANGFUSE_PROJECT_ID"],
            "LANGFUSE_TRACING_ENVIRONMENT": "development",
        })
    read_env(app_path)
    print("Local configuration ready: .env.langfuse and .env.langfuse.app (existing files preserved).")
    print("Admin login is stored in .env.langfuse; open it locally to sign in. No secrets are printed.")


def check(root: Path) -> None:
    server = read_env(root / ".env.langfuse")
    base_url = f"http://127.0.0.1:{int(server['LANGFUSE_PORT'])}"
    # Disable proxies only for this loopback check, never for external services.
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(base_url + "/api/public/health?failIfDatabaseUnavailable=true", timeout=10) as response:
        if response.status != 200:
            raise ValueError("Langfuse health check failed.")
    credentials = f"{server['LANGFUSE_PUBLIC_KEY']}:{server['LANGFUSE_SECRET_KEY']}"
    request = urllib.request.Request(base_url + "/api/public/projects", headers={
        "Authorization": "Basic " + base64.b64encode(credentials.encode()).decode(),
    })
    with opener.open(request, timeout=10) as response:
        projects = json.load(response)
    if not any(project["id"] == server["LANGFUSE_PROJECT_ID"] for project in projects["data"]):
        raise ValueError("The configured Langfuse project was not initialized.")
    print(f"Langfuse healthy; project authentication verified. Dashboard: {base_url}")


if __name__ == "__main__":
    try:
        action, root_argument = sys.argv[1:]
        root = Path(root_argument).resolve()
        if action == "init":
            initialize(root)
        elif action == "check":
            check(root)
        else:
            raise ValueError("Expected init or check.")
    except (ValueError, KeyError, OSError, urllib.error.URLError) as error:
        # Do not print response bodies or settings values, which may contain secrets.
        print(f"Langfuse configuration/check failed ({type(error).__name__}); check local files and service status.", file=sys.stderr)
        sys.exit(1)
