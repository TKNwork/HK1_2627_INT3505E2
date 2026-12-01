import hashlib
import os
import re
import secrets
import sqlite3
import time
from datetime import UTC, datetime
from functools import wraps
from pathlib import Path

import click
import jwt
from flask import Flask, current_app, g, jsonify, request
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address
from flask_talisman import Talisman
from werkzeug.security import check_password_hash, generate_password_hash


ISSUER = "https://auth.social.example.invalid"
AUDIENCE = "social-network-api"
ACCESS_TTL = 900
REFRESH_TTL = 7 * 24 * 60 * 60
POST_SCOPES = "posts:read posts:write"


def database():
    if "database" not in g:
        g.database = sqlite3.connect(current_app.config["DATABASE_PATH"])
        g.database.row_factory = sqlite3.Row
        g.database.execute("PRAGMA foreign_keys = ON")
    return g.database


def error(code, status):
    message = code.replace("_", " ").capitalize() + "."
    return jsonify(error={"code": code, "message": message}), status


def jwt_user():
    if "jwt_user" not in g:
        g.jwt_user = None
        scheme, _, token = request.headers.get("Authorization", "").partition(" ")
        if scheme.lower() != "bearer" or not 0 < len(token) <= 2048:
            return None
        try:
            claims = jwt.decode(
                token,
                current_app.config["JWT_SECRET"],
                algorithms=["HS256"],
                issuer=ISSUER,
                audience=AUDIENCE,
                options={"require": ["sub", "iat", "exp", "iss", "aud", "token_use", "scope"]},
            )
        except jwt.InvalidTokenError:
            return None
        if (
            claims["token_use"] != "access"
            or not isinstance(claims["sub"], str)
            or not re.fullmatch(r"[1-9][0-9]{0,17}", claims["sub"])
            or not isinstance(claims["scope"], str)
        ):
            return None
        g.jwt_user = database().execute(
            "SELECT id, role FROM users WHERE id = ?", (int(claims["sub"]),)
        ).fetchone()
        g.scopes = claims["scope"].split()
    return g.jwt_user


def authenticated(scope):
    def decorate(handler):
        @wraps(handler)
        def wrapped(*args, **kwargs):
            if jwt_user() is None:
                response, status = error("unauthorized", 401)
                response.headers["WWW-Authenticate"] = 'Bearer realm="social-network"'
                return response, status
            if scope not in g.scopes:
                response, status = error("insufficient_scope", 403)
                response.headers["WWW-Authenticate"] = (
                    f'Bearer error="insufficient_scope", scope="{scope}"'
                )
                return response, status
            return handler(*args, **kwargs)

        return wrapped

    return decorate


def client_key():
    user = jwt_user()
    return f"user:{user['id']}" if user is not None else f"ip:{get_remote_address()}"


def token_pair(db, user, family, expires_at, now):
    refresh_token = secrets.token_urlsafe(32)
    db.execute(
        "INSERT INTO refresh_tokens (token_hash, family, user_id, expires_at) VALUES (?, ?, ?, ?)",
        (hashlib.sha256(refresh_token.encode()).hexdigest(), family, user["id"], expires_at),
    )
    access_token = jwt.encode(
        {
            "sub": str(user["id"]), "iss": ISSUER, "aud": AUDIENCE,
            "iat": now, "exp": now + ACCESS_TTL, "jti": secrets.token_hex(16),
            "token_use": "access", "scope": POST_SCOPES,
        },
        current_app.config["JWT_SECRET"],
        algorithm="HS256",
    )
    return {
        "access_token": access_token, "refresh_token": refresh_token,
        "token_type": "Bearer", "expires_in": ACCESS_TTL,
        "refresh_expires_in": expires_at - now, "scope": POST_SCOPES,
        "user": {"id": user["id"], "roles": [user["role"]]},
    }


def valid_text(value, maximum):
    if not isinstance(value, str) or not 1 <= len(value) <= maximum:
        return False
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return True


def post_body(partial=False):
    body = request.get_json(silent=True)
    if not isinstance(body, dict) or not body or body.keys() - {"content", "visibility"}:
        return None
    if not partial and "content" not in body:
        return None
    if "content" in body and (not valid_text(body["content"], 10000) or not body["content"].strip()):
        return None
    if "visibility" in body and body["visibility"] not in ("public", "private"):
        return None
    return body


def timestamp():
    return datetime.now(UTC).isoformat(timespec="milliseconds")


def create_app():
    secret = os.environ.get("JWT_SECRET", "")
    if len(secret.encode()) < 32:
        raise RuntimeError("JWT_SECRET must contain at least 32 bytes.")

    app = Flask(__name__)
    default_db = Path(app.instance_path) / "b2.sqlite3"
    db_path = Path(os.environ.get("B2_DATABASE_PATH") or default_db)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    hosts = os.environ.get("B2_TRUSTED_HOSTS", "127.0.0.1,localhost")
    app.config.update(
        JWT_SECRET=secret, DATABASE_PATH=db_path, MAX_CONTENT_LENGTH=128 * 1024,
        TRUSTED_HOSTS=[host.strip() for host in hosts.split(",") if host.strip()],
    )

    @app.teardown_appcontext
    def close_database(_exception):
        connection = g.pop("database", None)
        if connection is not None:
            connection.close()

    with app.app_context():
        schema = Path(__file__).with_name("schema.sql").read_text(encoding="utf-8")
        database().executescript(schema)

    @app.before_request
    def use_wsgi_scheme():
        # Talisman also consults this header. Use the scheme set by the WSGI server.
        request.environ.pop("HTTP_X_FORWARDED_PROTO", None)

    Talisman(app, force_https=True, content_security_policy={"default-src": "'none'"})
    limiter = Limiter(
        client_key, app=app, headers_enabled=True, default_limits=["60/minute"],
        storage_uri=os.environ.get("RATELIMIT_STORAGE_URI", "memory://"),
    )
    dummy_password_hash = generate_password_hash(secrets.token_hex(32))

    @app.after_request
    def prevent_caching(response):
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.errorhandler(429)
    def too_many_requests(_exception):
        return error("too_many_requests", 429)

    @app.errorhandler(413)
    def request_too_large(_exception):
        return error("request_too_large", 413)

    @app.cli.command("create-user")
    @click.argument("email")
    @click.password_option()
    @click.option("--admin", is_flag=True)
    def create_user(email, password, admin):
        email = email.strip().lower()
        if not valid_text(email, 254) or "@" not in email or not valid_text(password, 128) or len(password) < 12:
            raise click.ClickException("Enter an email and a password of 12 to 128 characters.")
        db = database()
        try:
            with db:
                db.execute(
                    "INSERT INTO users (email, password_hash, role) VALUES (?, ?, ?)",
                    (email, generate_password_hash(password), "admin" if admin else "user"),
                )
        except sqlite3.IntegrityError as exc:
            raise click.ClickException("Email already exists.") from exc
        click.echo("User created.")

    @app.post("/auth/login")
    @limiter.limit("5/minute", key_func=get_remote_address)
    def login():
        if not request.is_json:
            return error("unsupported_media_type", 415)
        body = request.get_json(silent=True)
        if (
            not isinstance(body, dict) or body.keys() != {"email", "password"}
            or not valid_text(body["email"], 254) or not valid_text(body["password"], 128)
        ):
            return error("invalid_request", 400)
        db = database()
        user = db.execute(
            "SELECT * FROM users WHERE email = ?", (body["email"].strip().lower(),)
        ).fetchone()
        password_hash = user["password_hash"] if user is not None else dummy_password_hash
        if not check_password_hash(password_hash, body["password"]) or user is None:
            return error("invalid_credentials", 401)
        now = int(time.time())
        with db:
            db.execute("DELETE FROM refresh_tokens WHERE expires_at <= ?", (now,))
            return token_pair(db, user, secrets.token_hex(16), now + REFRESH_TTL, now)

    @app.post("/auth/refresh")
    @limiter.limit("10/minute", key_func=get_remote_address)
    def refresh():
        if not request.is_json:
            return error("unsupported_media_type", 415)
        body = request.get_json(silent=True)
        if (
            not isinstance(body, dict) or body.keys() != {"refresh_token"}
            or not valid_text(body["refresh_token"], 256)
        ):
            return error("invalid_request", 400)
        token_hash = hashlib.sha256(body["refresh_token"].encode()).hexdigest()
        db = database()
        with db:
            db.execute("BEGIN IMMEDIATE")
            now = int(time.time())
            ticket = db.execute(
                "SELECT * FROM refresh_tokens WHERE token_hash = ? AND expires_at > ?",
                (token_hash, now),
            ).fetchone()
            if ticket is None:
                return error("invalid_refresh_token", 401)
            if ticket["used"]:
                db.execute("DELETE FROM refresh_tokens WHERE family = ?", (ticket["family"],))
                return error("invalid_refresh_token", 401)
            user = db.execute(
                "SELECT id, role FROM users WHERE id = ?", (ticket["user_id"],)
            ).fetchone()
            db.execute("UPDATE refresh_tokens SET used = 1 WHERE token_hash = ?", (token_hash,))
            return token_pair(db, user, ticket["family"], ticket["expires_at"], now)

    @app.post("/posts")
    @limiter.limit("10/minute")
    @authenticated("posts:write")
    def create_post():
        if not request.is_json:
            return error("unsupported_media_type", 415)
        body = post_body()
        if body is None:
            return error("invalid_post", 400)
        now = timestamp()
        db = database()
        with db:
            row = db.execute(
                "INSERT INTO posts (author_id, content, visibility, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?) RETURNING *",
                (g.jwt_user["id"], body["content"], body.get("visibility", "public"), now, now),
            ).fetchone()
        return dict(row), 201, {"Location": f"/posts/{row['id']}"}

    @app.get("/posts/<post_id>")
    @authenticated("posts:read")
    def read_post(post_id):
        if not re.fullmatch(r"[1-9][0-9]{0,17}", post_id):
            return error("invalid_post_id", 400)
        row = database().execute("SELECT * FROM posts WHERE id = ?", (int(post_id),)).fetchone()
        if row is None:
            return error("not_found", 404)
        if (
            row["visibility"] == "private" and row["author_id"] != g.jwt_user["id"]
            and g.jwt_user["role"] != "admin"
        ):
            return error("forbidden", 403)
        return dict(row)

    @app.route("/posts/<post_id>", methods=["PATCH", "DELETE"])
    @authenticated("posts:write")
    def change_post(post_id):
        if not re.fullmatch(r"[1-9][0-9]{0,17}", post_id):
            return error("invalid_post_id", 400)
        body = None
        if request.method == "PATCH":
            if not request.is_json:
                return error("unsupported_media_type", 415)
            body = post_body(partial=True)
            if body is None:
                return error("invalid_post", 400)
        db = database()
        with db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT * FROM posts WHERE id = ?", (int(post_id),)).fetchone()
            if row is None:
                return error("not_found", 404)
            if row["author_id"] != g.jwt_user["id"]:
                return error("forbidden", 403)
            if body is None:
                db.execute("DELETE FROM posts WHERE id = ?", (row["id"],))
                return "", 204
            updated = db.execute(
                "UPDATE posts SET content = ?, visibility = ?, updated_at = ? WHERE id = ? RETURNING *",
                (body.get("content", row["content"]), body.get("visibility", row["visibility"]),
                 timestamp(), row["id"]),
            ).fetchone()
            return dict(updated)

    return app


if __name__ == "__main__":
    create_app().run(host="127.0.0.1", port=8443, ssl_context="adhoc", debug=False)
