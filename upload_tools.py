"""Upload individual de documentos (.pdf e .zip) em pasta separada por usuário.

Uso (em app.py): `import upload_tools` e, antes de init_db():
    upload_tools.register(app, upload_dir=UPLOAD_DIR, log_event=log_event, limiter=limiter, max_mb=UPLOAD_MAX_MB)

Variáveis opcionais no .env:
  UPLOAD_DIR=...     pasta raiz dos envios (padrão: <projeto>/uploads, fora de docs/)
  UPLOAD_MAX_MB=100  tamanho máximo por arquivo enviado (em MB)
"""
import hashlib
import os
import re
from datetime import datetime
from pathlib import Path

from flask import (abort, flash, redirect, render_template, request,
                   send_from_directory, url_for)
from flask_login import current_user, login_required
from werkzeug.utils import secure_filename

ALLOWED_EXT = {".pdf", ".zip"}
_PDF_MAGIC = b"%PDF-"
_ZIP_MAGICS = (b"PK\x03\x04", b"PK\x05\x06")
_SAFE_USER_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")


def _human_size(n):
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024


def user_folder_name(username):
    """Retorna um nome de subpasta seguro e exclusivo para o usuário."""
    u = (username or "").strip()
    if _SAFE_USER_RE.match(u) and ".." not in u:
        return u
    slug = re.sub(r"[^A-Za-z0-9_-]+", "_", u).strip("_") or "usuario"
    digest = hashlib.sha256(u.encode("utf-8")).hexdigest()[:10]
    return f"{slug[:32]}_{digest}"


def _user_root(upload_root, username):
    root = Path(upload_root).resolve()
    target = (root / user_folder_name(username)).resolve()
    if not target.is_relative_to(root):
        abort(403)
    return target


def _safe_user_file(user_root, filename):
    if not filename or filename.startswith(".") or "/" in filename or "\\" in filename:
        abort(404)
    p = (user_root / filename).resolve()
    if not p.is_relative_to(user_root) or p.parent != user_root or not p.is_file():
        abort(404)
    return p


def _valid_magic(ext, head):
    if ext == ".pdf":
        return head.startswith(_PDF_MAGIC)
    if ext == ".zip":
        return any(head.startswith(m) for m in _ZIP_MAGICS)
    return False


def _unique_name(user_root, clean_name):
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    stem = Path(clean_name).stem[:80] or "arquivo"
    ext = Path(clean_name).suffix.lower()
    candidate = f"{stamp}_{stem}{ext}"
    idx = 1
    while (user_root / candidate).exists():
        candidate = f"{stamp}_{stem}_{idx}{ext}"
        idx += 1
    return candidate


def register(app, *, upload_dir, log_event, limiter, max_mb=100):
    upload_root = Path(upload_dir).resolve()
    max_mb = max(int(max_mb), 1)
    max_bytes = max_mb * 1024 * 1024

    @app.route("/envios", methods=["GET"])
    @login_required
    def uploads_index():
        uroot = _user_root(upload_root, current_user.username)
        files = []
        if uroot.is_dir():
            entries = sorted(
                (e for e in uroot.iterdir() if e.is_file() and not e.name.startswith(".")),
                key=lambda x: x.stat().st_mtime,
                reverse=True,
            )
            for e in entries:
                st = e.stat()
                ext = e.suffix.lower()
                if ext not in ALLOWED_EXT:
                    continue
                files.append({
                    "name": e.name,
                    "bytes": st.st_size,
                    "size": _human_size(st.st_size),
                    "viewable": ext == ".pdf",
                    "mtime": datetime.fromtimestamp(st.st_mtime).strftime("%d/%m/%Y %H:%M"),
                })
        return render_template("uploads.html", files=files, max_mb=max_mb)

    @app.route("/envios", methods=["POST"])
    @login_required
    @limiter.limit("20 per hour")
    def uploads_send():
        f = request.files.get("file")
        if not f or not f.filename:
            flash("Selecione um arquivo .pdf ou .zip para enviar.")
            return redirect(url_for("uploads_index"))

        clean = secure_filename(f.filename)
        ext = Path(clean).suffix.lower()
        if not clean or ext not in ALLOWED_EXT:
            flash("Formato inválido. Envie apenas arquivos .pdf ou .zip.")
            return redirect(url_for("uploads_index"))

        head = f.stream.read(8)
        if not _valid_magic(ext, head):
            flash("O conteúdo do arquivo não corresponde a um .pdf ou .zip válido.")
            return redirect(url_for("uploads_index"))

        uroot = _user_root(upload_root, current_user.username)
        uroot.mkdir(parents=True, exist_ok=True)
        final_name = _unique_name(uroot, clean)
        tmp_path = uroot / f".tmp_{os.getpid()}_{final_name}"
        final_path = uroot / final_name

        total = len(head)
        try:
            if total > max_bytes:
                raise ValueError("limit")
            with open(tmp_path, "wb") as out:
                out.write(head)
                while True:
                    chunk = f.stream.read(65536)
                    if not chunk:
                        break
                    total += len(chunk)
                    if total > max_bytes:
                        raise ValueError("limit")
                    out.write(chunk)
            os.replace(tmp_path, final_path)
        except ValueError:
            tmp_path.unlink(missing_ok=True)
            flash(f"Arquivo acima do limite permitido ({max_mb} MB).")
            return redirect(url_for("uploads_index"))
        except Exception:
            tmp_path.unlink(missing_ok=True)
            raise

        rel_log = f"{user_folder_name(current_user.username)}/{final_name}"
        log_event("upload", rel_log)
        flash(f"Arquivo '{final_name}' enviado com sucesso.")
        return redirect(url_for("uploads_index"))

    @app.route("/envios/ver/<path:filename>")
    @login_required
    def uploads_view(filename):
        uroot = _user_root(upload_root, current_user.username)
        p = _safe_user_file(uroot, filename)
        if p.suffix.lower() != ".pdf":
            abort(404)
        log_event("upload_view", f"{user_folder_name(current_user.username)}/{p.name}")
        return send_from_directory(uroot, p.name, as_attachment=False)

    @app.route("/envios/baixar/<path:filename>")
    @login_required
    def uploads_download(filename):
        uroot = _user_root(upload_root, current_user.username)
        p = _safe_user_file(uroot, filename)
        log_event("upload_download", f"{user_folder_name(current_user.username)}/{p.name}")
        return send_from_directory(uroot, p.name, as_attachment=True)
