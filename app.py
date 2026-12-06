"""Portal de documentação e backups - Flask + SQLite (somente leitura / download)."""
import csv, io, os, sqlite3
from functools import wraps
from pathlib import Path

from flask import (Flask, Response, abort, flash, g, redirect, render_template,
                   request, send_from_directory, session, url_for)
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address
from flask_login import (LoginManager, UserMixin, current_user, login_required,
                         login_user, logout_user)
from flask_wtf.csrf import CSRFProtect
from werkzeug.middleware.proxy_fix import ProxyFix
from werkzeug.security import check_password_hash, generate_password_hash

import folder_tools  # tamanho de pasta, download .zip e logo
import upload_tools  # upload individual por usuário (.pdf e .zip)
import account_tools  # troca de senha pelo próprio usuário

BASE = Path(__file__).parent


def load_env():
    """Lê o arquivo .env (CHAVE=VALOR) sem sobrescrever variáveis já definidas."""
    f = BASE / ".env"
    if f.exists():
        for line in f.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip())


load_env()

DB_PATH = Path(os.environ.get("DB_PATH", BASE / "data" / "portal.db"))
DOCS = Path(os.environ.get("DOCS_DIR", BASE / "docs")).resolve()
UPLOAD_DIR = Path(os.environ.get("UPLOAD_DIR", BASE / "uploads")).resolve()
UPLOAD_MAX_MB = max(int(os.environ.get("UPLOAD_MAX_MB", "100")), 1)
INLINE_EXT = {".pdf", ".txt", ".png", ".jpg", ".jpeg", ".md", ".log"}
PER_PAGE = 50
# Hash falso para igualar o tempo de resposta quando o usuário não existe
DUMMY_HASH = generate_password_hash("senha-falsa-para-igualar-tempo")

app = Flask(__name__)
if os.environ.get("TRUST_PROXY", "1") == "1":  # atrás do Caddy/Nginx
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)

if not os.environ.get("SECRET_KEY"):
    raise RuntimeError("Defina SECRET_KEY (rode: python first_run.py)")

app.config.update(
    SECRET_KEY=os.environ["SECRET_KEY"],
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=os.environ.get("HTTPS", "1") == "1",
    PERMANENT_SESSION_LIFETIME=8 * 3600,
    MAX_CONTENT_LENGTH=UPLOAD_MAX_MB * 1024 * 1024,  # limite global para suportar uploads
)
CSRFProtect(app)
limiter = Limiter(get_remote_address, app=app, default_limits=["600 per hour"],
                  storage_uri="memory://")
login_manager = LoginManager(app)
login_manager.login_view = "login"
login_manager.login_message = "Faça login para continuar."


# ---------------- Banco ----------------
def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(DB_PATH, timeout=10)
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys=ON")
    return g.db


@app.teardown_appcontext
def close_db(_):
    db = g.pop("db", None)
    if db:
        db.close()


def init_db():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(DB_PATH) as c:
        c.execute("PRAGMA journal_mode=WAL")  # persistente no arquivo
        c.executescript((BASE / "schema.sql").read_text(encoding="utf-8"))


def log_event(event, file_path=None, username=None):
    user_id = None
    if current_user.is_authenticated:
        user_id, username = current_user.id, current_user.username
    db = get_db()
    db.execute(
        "INSERT INTO audit_log(user_id, username, event, file_path, ip, user_agent) "
        "VALUES (?,?,?,?,?,?)",
        (user_id, username, event, file_path, request.remote_addr,
         (request.user_agent.string or "")[:200]))
    db.commit()


# ---------------- Usuário ----------------
class User(UserMixin):
    def __init__(self, row):
        self.id = row["id"]
        self.username = row["username"]
        self.is_admin = bool(row["is_admin"])
        self._active = bool(row["active"])

    @property
    def is_active(self):
        return self._active


@login_manager.user_loader
def load_user(uid):
    row = get_db().execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone()
    return User(row) if row else None


def admin_required(f):
    @wraps(f)
    def wrapper(*a, **k):
        if not current_user.is_authenticated:
            return login_manager.unauthorized()
        if not current_user.is_admin:
            abort(403)
        return f(*a, **k)
    return wrapper


# ---------------- Segurança de caminho ----------------
def safe_path(rel):
    p = (DOCS / rel).resolve()
    if not p.is_relative_to(DOCS):  # bloqueia ../ e links simbólicos para fora
        abort(404)
    if any(part.startswith(".") for part in p.relative_to(DOCS).parts):
        abort(404)  # oculta arquivos/pastas iniciados por ponto
    return p


@app.before_request
def limit_non_upload_body():
    if request.endpoint != "uploads_send" and (request.content_length or 0) > 64 * 1024:
        abort(413)


@app.after_request
def secure_headers(r):
    r.headers["X-Content-Type-Options"] = "nosniff"
    r.headers["X-Frame-Options"] = "SAMEORIGIN"
    r.headers["Referrer-Policy"] = "same-origin"
    r.headers["Cache-Control"] = "no-store"
    return r


# ---------------- Autenticação ----------------
@app.route("/login", methods=["GET", "POST"])
@limiter.limit("5 per minute", methods=["POST"])
def login():
    if current_user.is_authenticated:
        return redirect(url_for("index"))
    if request.method == "POST":
        u = request.form.get("username", "").strip()
        p = request.form.get("password", "")
        row = get_db().execute("SELECT * FROM users WHERE username=?", (u,)).fetchone()
        ok = check_password_hash(row["password_hash"] if row else DUMMY_HASH, p)
        if row and row["active"] and ok:
            session.clear()
            login_user(User(row))
            session.permanent = True
            log_event("login_ok")
            return redirect(url_for("index"))
        log_event("login_fail", username=u[:50])
        flash("Usuário ou senha inválidos.")
    return render_template("login.html")


@app.post("/logout")
@login_required
def logout():
    log_event("logout")
    logout_user()
    session.clear()
    return redirect(url_for("login"))


# ---------------- Documentos (somente leitura) ----------------
@app.route("/")
@login_required
def index():
    rel = request.args.get("p", "")
    folder = safe_path(rel)
    if not folder.is_dir():
        abort(404)
    dirs, files = [], []
    for e in sorted(folder.iterdir(), key=lambda x: x.name.lower()):
        if e.name.startswith("."):
            continue
        r = e.relative_to(DOCS).as_posix()
        if e.is_dir():
            dirs.append({"name": e.name, "rel": r})
        elif e.is_file():
            nbytes = e.stat().st_size
            files.append({"name": e.name, "rel": r, "bytes": nbytes,
                          "size": human_size(nbytes),
                          "viewable": e.suffix.lower() in INLINE_EXT})
    parent = None
    if rel:
        parent = folder.parent.relative_to(DOCS).as_posix()
        parent = "" if parent == "." else parent
    folder_tools.annotate_dirs(dirs, DOCS, folder)  # tamanho/nº de arquivos (calculados em segundo plano)
    cur = folder_tools.describe_folder(folder, DOCS)  # total da pasta aberta
    return render_template("index.html", dirs=dirs, files=files,
                           current=rel, parent=parent, cur=cur)


def human_size(n):
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024


@app.route("/view/<path:rel>")
@login_required
def view(rel):
    f = safe_path(rel)
    if not f.is_file() or f.suffix.lower() not in INLINE_EXT:
        abort(404)
    log_event("view", rel)
    return send_from_directory(DOCS, rel, as_attachment=False)


@app.route("/download/<path:rel>")
@login_required
def download(rel):
    f = safe_path(rel)
    if not f.is_file():
        abort(404)
    log_event("download", rel)
    return send_from_directory(DOCS, rel, as_attachment=True)


# ---------------- Admin: logs ----------------
def build_filters(args):
    where, params = [], []
    if args.get("user"):
        where.append("username = ?"); params.append(args["user"].strip())
    if args.get("event"):
        where.append("event = ?"); params.append(args["event"])
    if args.get("file"):
        where.append("file_path LIKE ?"); params.append(f"%{args['file'].strip()}%")
    if args.get("date_from"):
        where.append("ts >= ?"); params.append(args["date_from"])
    if args.get("date_to"):
        where.append("ts < date(?, '+1 day')"); params.append(args["date_to"])
    clause = (" WHERE " + " AND ".join(where)) if where else ""
    return clause, params


@app.route("/admin/logs")
@admin_required
def admin_logs():
    clause, params = build_filters(request.args)
    db = get_db()
    total = db.execute(f"SELECT COUNT(*) FROM audit_log{clause}", params).fetchone()[0]
    page = max(request.args.get("page", 1, type=int), 1)
    rows = db.execute(
        f"SELECT * FROM audit_log{clause} ORDER BY id DESC LIMIT ? OFFSET ?",
        params + [PER_PAGE, (page - 1) * PER_PAGE]).fetchall()
    pages = max((total + PER_PAGE - 1) // PER_PAGE, 1)
    args = {k: v for k, v in request.args.items() if k != "page" and v}
    return render_template("admin_logs.html", rows=rows, total=total,
                           page=page, pages=pages, args=args)


def csv_safe(v):
    v = "" if v is None else str(v)
    return "'" + v if v[:1] in ("=", "+", "-", "@") else v  # evita CSV injection


@app.route("/admin/logs.csv")
@admin_required
def admin_logs_csv():
    clause, params = build_filters(request.args)
    rows = get_db().execute(
        f"SELECT ts, username, event, file_path, ip, user_agent "
        f"FROM audit_log{clause} ORDER BY id DESC", params).fetchall()
    log_event("export_logs")
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["data_hora_utc", "usuario", "evento", "arquivo", "ip", "user_agent"])
    for r in rows:
        w.writerow([csv_safe(c) for c in tuple(r)])
    return Response("\ufeff" + buf.getvalue(), mimetype="text/csv",
                    headers={"Content-Disposition": "attachment; filename=logs.csv"})


# Rota de download de pasta (.zip), tamanho de pasta e logo da empresa
folder_tools.register(app, docs=DOCS, safe_path=safe_path, log_event=log_event, limiter=limiter)
upload_tools.register(app, upload_dir=UPLOAD_DIR, log_event=log_event, limiter=limiter, max_mb=UPLOAD_MAX_MB)
account_tools.register(app, get_db=get_db, log_event=log_event, limiter=limiter, min_length=10)

init_db()
