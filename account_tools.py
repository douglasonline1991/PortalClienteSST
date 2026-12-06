"""Troca de senha pelo próprio usuário autenticado.

Compatível com create_user.py: utiliza a mesma tabela `users` e o mesmo
algoritmo de hash (`scrypt` via werkzeug.security) para que `create_user.py --reset`
continue funcionando normalmente como fallback administrativo.
"""
from flask import flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required
from werkzeug.security import check_password_hash, generate_password_hash


def register(app, *, get_db, log_event, limiter, min_length=10):
    @app.route("/conta/senha", methods=["GET", "POST"])
    @login_required
    @limiter.limit("5 per minute", methods=["POST"])
    def account_password():
        if request.method == "POST":
            atual = request.form.get("current_password", "")
            nova = request.form.get("new_password", "")
            confirma = request.form.get("confirm_password", "")

            db = get_db()
            row = db.execute(
                "SELECT password_hash FROM users WHERE id=?",
                (current_user.id,),
            ).fetchone()

            if not row or not check_password_hash(row["password_hash"], atual):
                log_event("password_change_fail", "")
                flash("Senha atual incorreta.")
                return render_template("change_password.html", min_length=min_length)

            if len(nova) < min_length:
                flash(f"A nova senha deve ter pelo menos {min_length} caracteres.")
                return render_template("change_password.html", min_length=min_length)

            if nova != confirma:
                flash("A nova senha e a confirmação não conferem.")
                return render_template("change_password.html", min_length=min_length)

            if nova == atual:
                flash("A nova senha deve ser diferente da senha atual.")
                return render_template("change_password.html", min_length=min_length)

            db.execute(
                "UPDATE users SET password_hash=? WHERE id=?",
                (generate_password_hash(nova), current_user.id),
            )
            db.commit()
            log_event("password_change", "")
            flash("Senha alterada com sucesso.")
            return redirect(url_for("index"))

        return render_template("change_password.html", min_length=min_length)
