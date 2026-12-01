import json
import os
import secrets
import shutil
import subprocess
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from unittest.mock import patch

from werkzeug.serving import WSGIRequestHandler, make_server

from app import create_app


class QuietHandler(WSGIRequestHandler):
    def log_request(self, code="-", size="-"):
        pass


@contextmanager
def serve(app, tls=False):
    protocol = "https" if tls else "http"
    with make_server(
        "127.0.0.1", 0, app, request_handler=QuietHandler,
        ssl_context="adhoc" if tls else None,
    ) as server:
        thread = Thread(target=server.serve_forever)
        thread.start()
        try:
            yield f"{protocol}://127.0.0.1:{server.server_port}"
        finally:
            server.shutdown()
            thread.join()


def curl(url, expected, method="GET", token=None, data=None):
    executable = shutil.which("curl.exe") or shutil.which("curl")
    if executable is None:
        raise RuntimeError("curl is required")
    args = [
        executable, "--disable", "--silent", "--show-error", "--include",
        "--noproxy", "*", "--max-time", "5",
    ]
    if url.startswith("https://127.0.0.1:"):
        args.append("--insecure")
    args += ["--request", method, url]
    if token is not None:
        args += ["--header", f"Authorization: Bearer {token}"]
    payload = None
    if data is not None:
        args += ["--header", "Content-Type: application/json", "--data-binary", "@-"]
        payload = json.dumps(data).encode()
    result = subprocess.run(args, input=payload, capture_output=True)
    if result.returncode:
        raise RuntimeError(f"curl exited with {result.returncode}: {result.stderr.decode(errors='replace')}")
    raw = result.stdout
    header_block, _, body = raw.partition(b"\r\n\r\n")
    status_line, *header_lines = header_block.decode("iso-8859-1").split("\r\n")
    status = int(status_line.split()[1])
    assert status == expected, f"{method} {url}: expected {expected}, got {status}"
    headers = {name.lower(): value.strip() for name, value in (line.split(":", 1) for line in header_lines)}
    return headers, json.loads(body) if body and "application/json" in headers.get("content-type", "") else None


def verify(app):
    owner_email = "owner@example.invalid"
    other_email = "other@example.invalid"
    password = secrets.token_urlsafe(18)
    for email in (owner_email, other_email):
        result = app.test_cli_runner().invoke(args=["create-user", email, "--password", password])
        assert result.exit_code == 0, f"Could not create test account: {result.exception}"

    with serve(app) as http:
        redirect, _ = curl(http + "/posts/1", 302)
        assert redirect["location"].startswith("https://")

    with serve(app, tls=True) as https:
        curl(https + "/posts/1", 401)
        curl(https + "/posts/1", 401, token="invalid")
        headers, owner = curl(https + "/auth/login", 200, "POST", data={"email": owner_email, "password": password})
        _, other = curl(https + "/auth/login", 200, "POST", data={"email": other_email, "password": password})
        assert "max-age=" in headers["strict-transport-security"]
        assert "default-src 'none'" in headers["content-security-policy"]
        assert headers["x-content-type-options"] == "nosniff"
        assert headers["cache-control"] == "no-store"
        print("PASS Talisman: HTTP -> HTTPS (302), HSTS, CSP, nosniff and no-store")

        token = owner["access_token"]
        curl(https + "/posts", 400, "POST", token, {"content": 42})
        curl(https + "/posts", 400, "POST", token, {"content": "valid", "visibility": "draft"})
        print("PASS Input validation: invalid content and visibility -> 400")

        post_data = {"content": "First post", "visibility": "private"}
        _, post = curl(https + "/posts", 201, "POST", token, post_data)
        post_url = f"{https}/posts/{post['id']}"
        curl(post_url, 403, token=other["access_token"])
        _, read = curl(post_url, 200, token=token)
        assert read["content"] == post_data["content"]
        curl(post_url, 403, "PATCH", other["access_token"], {"content": "Updated"})
        _, updated = curl(post_url, 200, "PATCH", token, {"content": "Updated"})
        assert updated["content"] == "Updated"
        curl(post_url, 204, "DELETE", token)
        curl(post_url, 404, token=token)
        print("PASS JWT and CRUD: missing/invalid -> 401, non-owner -> 403, owner CRUD -> 201/200/204")

        old_refresh = {"refresh_token": owner["refresh_token"]}
        _, rotated = curl(https + "/auth/refresh", 200, "POST", data=old_refresh)
        assert rotated["refresh_token"] != owner["refresh_token"]
        curl(https + "/auth/refresh", 401, "POST", data=old_refresh)
        curl(https + "/auth/refresh", 401, "POST", data={"refresh_token": rotated["refresh_token"]})
        print("PASS Refresh: rotation -> 200, old token reuse revokes the family -> 401")

        for _ in range(7):
            curl(https + "/posts", 201, "POST", token, post_data)
        limited, _ = curl(https + "/posts", 429, "POST", token, post_data)
        assert int(limited["retry-after"]) > 0
        curl(https + "/posts", 201, "POST", other["access_token"], post_data)
        print("PASS Flask-Limiter: the 11th create -> 429 with Retry-After; another user -> 201")


if __name__ == "__main__":
    with patch.dict(os.environ):
        os.environ.pop("JWT_SECRET", None)
        try:
            create_app()
        except RuntimeError as exc:
            assert "JWT_SECRET" in str(exc)
        else:
            raise AssertionError("The app accepted a missing JWT_SECRET")
        print("PASS Secrets: startup requires JWT_SECRET from the environment")

    with TemporaryDirectory() as directory, patch.dict(os.environ, {
        "JWT_SECRET": secrets.token_urlsafe(32),
        "B2_DATABASE_PATH": str(Path(directory) / "curl-test.sqlite3"),
        "B2_TRUSTED_HOSTS": "127.0.0.1",
        "RATELIMIT_STORAGE_URI": "memory://",
    }):
        verify(create_app())
