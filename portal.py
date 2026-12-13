from contextlib import closing
from datetime import datetime, timezone
from zoneinfo import ZoneInfo
from functools import wraps
import getpass
import hmac
import json
import os
import re
import secrets

import click
from flask import abort, g, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

from retiro import read_retreat


def require_role(*roles):
    def decorate(view):
        @wraps(view)
        def protected(*args, **kwargs):
            if not g.user:
                return redirect(url_for("login"))
            if g.user[1] not in roles:
                abort(403)
            return view(*args, **kwargs)
        return protected
    return decorate


def import_timestamp():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def format_import_timestamp(value):
    local = datetime.fromisoformat(value).astimezone(ZoneInfo("America/Sao_Paulo"))
    return f"{local:%d/%m/%Y às %H:%M} (horário de Brasília)"


def configure_portal(app, connect):
    app.add_template_filter(format_import_timestamp, "import_time")
    app.config.update(SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE="Lax",
                      SESSION_COOKIE_SECURE=os.environ.get("PORTAL_HTTPS") == "1")
    fake_password = generate_password_hash(secrets.token_urlsafe())

    def portal_db():
        db = connect()
        db.execute("""CREATE TABLE IF NOT EXISTS portal_users (
                   username TEXT PRIMARY KEY, password_hash TEXT NOT NULL, role TEXT NOT NULL)""")
        db.execute("CREATE TABLE IF NOT EXISTS portal_settings (name TEXT PRIMARY KEY, value TEXT NOT NULL)")
        db.execute("CREATE TABLE IF NOT EXISTS retreat_report (id INTEGER PRIMARY KEY, data TEXT NOT NULL)")
        return db

    # Load the session key before Flask opens its session. Keep it in the persistent database.
    def load_session_key():
        if app.secret_key:
            return
        secret = os.environ.get("PORTAL_SECRET_KEY")
        if not secret:
            with closing(portal_db()) as db, db:
                db.execute("INSERT OR IGNORE INTO portal_settings VALUES ('session_key', ?)",
                           (secrets.token_hex(32),))
                secret = db.execute("SELECT value FROM portal_settings WHERE name = 'session_key'").fetchone()[0]
        app.secret_key = secret

    original_wsgi = app.wsgi_app

    def portal_wsgi(environ, start_response):
        load_session_key()
        return original_wsgi(environ, start_response)

    app.wsgi_app = portal_wsgi

    def csrf_token():
        if "csrf" not in session:
            session["csrf"] = secrets.token_urlsafe(32)
        return session["csrf"]

    app.add_template_global(csrf_token)

    @app.before_request
    def identify_user():
        g.user = None
        if session.get("username"):
            with closing(portal_db()) as db:
                g.user = db.execute("SELECT username, role FROM portal_users WHERE username = ?",
                                    (session["username"],)).fetchone()
        if request.method == "POST":
            expected = session.get("csrf")
            supplied = request.form.get("csrf", "")
            if not expected or not hmac.compare_digest(expected, supplied.encode("ascii", "replace").decode()):
                abort(400)

    @app.after_request
    def prevent_shared_caching(response):
        if request.endpoint != "static":
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.context_processor
    def user_context():
        return {"current_role": g.user[1] if g.user else None}

    @app.route("/entrar", methods=["GET", "POST"])
    def login():
        if g.user:
            return redirect(url_for("home"))
        if request.method == "POST":
            username = request.form.get("username", "").strip().lower()
            with closing(portal_db()) as db:
                user = db.execute("SELECT password_hash FROM portal_users WHERE username = ?", (username,)).fetchone()
            valid = check_password_hash(user[0] if user else fake_password, request.form.get("password", ""))
            if user and valid:
                session.clear()
                session["username"] = username
                return redirect(url_for("home"))
            return render_template("portal.html", login_error=True), 401
        return render_template("portal.html")

    @app.post("/sair")
    def logout():
        session.clear()
        return redirect(url_for("login"))

    @app.get("/")
    @require_role("admin", "geral", "regional")
    def home():
        return render_template("portal.html")

    @app.get("/retiro")
    @require_role("admin", "geral", "regional")
    def retreat():
        with closing(portal_db()) as db:
            row = db.execute("SELECT data FROM retreat_report WHERE id = 1").fetchone()
        report = json.loads(row[0]) if row else None
        region = request.args.get("regiao", "")
        name = request.args.get("nome", "").strip()
        people = [person for person in report["people"]
                  if (not region or person["fields"][2]["text"] == region)
                  and name.casefold() in person["fields"][0]["text"].casefold()] if report else []
        return render_template("retreat.html", report=report, people=people, region=region, name=name,
                               error=request.args.get("erro"), imported=request.args.get("importada"))

    @app.post("/retiro/importar")
    @require_role("admin")
    def import_retreat():
        upload = request.files.get("planilha")
        if not upload or not upload.filename.lower().endswith(".xlsx"):
            return redirect(url_for("retreat", erro="Selecione um arquivo .xlsx."))
        try:
            report = read_retreat(upload.stream)
        except ValueError as error:
            return redirect(url_for("retreat", erro=str(error)))
        report["imported_at"] = import_timestamp()
        with closing(portal_db()) as db, db:
            db.execute("INSERT OR REPLACE INTO retreat_report VALUES (1, ?)",
                       (json.dumps(report, ensure_ascii=False),))
        return redirect(url_for("retreat", importada="sim"))

    @app.cli.command("criar-usuario")
    @click.argument("username")
    @click.argument("role", type=click.Choice(["admin", "geral", "regional"]))
    def create_user(username, role):
        username = username.strip().lower()
        if not username:
            raise click.ClickException("Informe um nome de usuário.")
        password_hash = prompt_password_hash()
        with closing(portal_db()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            if db.execute("SELECT 1 FROM portal_users WHERE username = ?", (username,)).fetchone():
                raise click.ClickException("Esse usuário já existe.")
            if role in ("admin", "geral"):
                count = db.execute("SELECT COUNT(*) FROM portal_users WHERE role IN ('admin', 'geral')").fetchone()[0]
                if count >= 4:
                    raise click.ClickException("O limite de quatro acessos à Tesouraria já foi atingido.")
            db.execute("INSERT INTO portal_users VALUES (?, ?, ?)", (username, password_hash, role))
        click.echo("Usuário criado.")

    @app.cli.command("alterar-senha")
    @click.argument("username")
    def change_password(username):
        password_hash = prompt_password_hash()
        with closing(portal_db()) as db, db:
            updated = db.execute("UPDATE portal_users SET password_hash = ? WHERE username = ?",
                                 (password_hash, username.strip().lower()))
            if not updated.rowcount:
                raise click.ClickException("Usuário não encontrado.")
        click.echo("Senha atualizada.")


def prompt_password_hash():
    password = getpass.getpass("Senha: ")
    if len(password) < 12 and not re.fullmatch(r"[0-9]{6}", password):
        raise click.ClickException("Use seis dígitos ou uma senha com pelo menos 12 caracteres.")
    if password != getpass.getpass("Repita a senha: "):
        raise click.ClickException("Digite a mesma senha nas duas vezes.")
    return generate_password_hash(password)
