"""Credential bootstrap must not disclose, overwrite, or widen access to secrets."""

import os
import runpy
from pathlib import Path

import pytest

bootstrap = runpy.run_path(str(Path(__file__).resolve().parents[1] / "scripts/langfuse_config.py"))


def test_local_bootstrap_is_private_and_keeps_server_secrets_out_of_app(tmp_path, capsys):
    bootstrap["initialize"](tmp_path)
    server = bootstrap["read_env"](tmp_path / ".env.langfuse")
    app = bootstrap["read_env"](tmp_path / ".env.langfuse.app")
    output = capsys.readouterr().out
    for filename in (".env.langfuse", ".env.langfuse.app"):
        assert os.stat(tmp_path / filename).st_mode & 0o777 == 0o600
    assert app["LANGFUSE_SECRET_KEY"] == server["LANGFUSE_SECRET_KEY"]
    assert app["LANGFUSE_PROJECT_ID"] == server["LANGFUSE_PROJECT_ID"]
    assert app["AGENT_TRACING_INCLUDE_SENSITIVE_DATA"] == "true"
    assert not any("PASSWORD" in key or "ENCRYPTION" in key for key in app)
    for key, value in server.items():
        if "PASSWORD" in key or "SECRET" in key or "KEY" in key or key.endswith("SALT"):
            assert value not in output
    assert len({value for key, value in server.items() if "PASSWORD" in key}) == 5


def test_local_bootstrap_preserves_keys_and_existing_app_privacy_choice(tmp_path):
    bootstrap["initialize"](tmp_path)
    server = (tmp_path / ".env.langfuse").read_bytes()
    app_path = tmp_path / ".env.langfuse.app"
    app_path.write_text(app_path.read_text().replace("SENSITIVE_DATA=true", "SENSITIVE_DATA=false"))
    app = app_path.read_bytes()
    bootstrap["initialize"](tmp_path)
    assert (tmp_path / ".env.langfuse").read_bytes() == server
    assert app_path.read_bytes() == app
    app_path.unlink()
    bootstrap["initialize"](tmp_path)
    assert bootstrap["read_env"](app_path)["LANGFUSE_SECRET_KEY"] == bootstrap["read_env"](
        tmp_path / ".env.langfuse"
    )["LANGFUSE_SECRET_KEY"]


@pytest.mark.parametrize("filename", [".env.langfuse", ".env.langfuse.app"])
def test_local_bootstrap_rejects_symlinks(tmp_path, filename):
    target = tmp_path / "unrelated.env"
    target.write_text("keep this file")
    (tmp_path / filename).symlink_to(target)
    with pytest.raises(ValueError):
        bootstrap["initialize"](tmp_path)
    assert target.read_text() == "keep this file"


def test_local_bootstrap_requires_original_server_secrets(tmp_path):
    app_path = tmp_path / ".env.langfuse.app"
    app_path.write_text("LANGFUSE_SECRET_KEY=existing-key\n")
    with pytest.raises(ValueError, match="restore"):
        bootstrap["initialize"](tmp_path)
    assert not (tmp_path / ".env.langfuse").exists()
