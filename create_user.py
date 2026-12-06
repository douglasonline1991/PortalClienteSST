"""Cria usuário (ou redefine senha / ativa / desativa).

Uso:
  python create_user.py                 # cria usuário (interativo)
  python create_user.py --reset NOME    # redefine a senha
  python create_user.py --disable NOME  # desativa (mantém histórico)
  python create_user.py --enable NOME   # reativa
  python create_user.py --list          # lista usuários
"""
import getpass, sqlite3, sys
from pathlib import Path
from werkzeug.security import generate_password_hash

import app as portal  # garante .env, schema e banco

DB = portal.DB_PATH


def ask_password():
    pw = getpass.getpass("Senha (mín. 10 caracteres): ")
    if len(pw) < 10:
        sys.exit("Senha curta demais.")
    if pw != getpass.getpass("Repita a senha: "):
        sys.exit("As senhas não conferem.")
    return generate_password_hash(pw)


def main(argv):
    with sqlite3.connect(DB) as c:
        if argv[:1] == ["--list"]:
            for r in c.execute("SELECT username, is_admin, active, created_at FROM users"):
                print(f"{r[0]:20} admin={r[1]} ativo={r[2]} criado={r[3]}")
        elif argv[:1] == ["--reset"] and len(argv) == 2:
            n = c.execute("UPDATE users SET password_hash=? WHERE username=?",
                          (ask_password(), argv[1])).rowcount
            print("Senha redefinida." if n else "Usuário não encontrado.")
        elif argv[:1] in (["--disable"], ["--enable"]) and len(argv) == 2:
            v = 0 if argv[0] == "--disable" else 1
            n = c.execute("UPDATE users SET active=? WHERE username=?", (v, argv[1])).rowcount
            print("OK." if n else "Usuário não encontrado.")
        elif not argv:
            user = input("Usuário: ").strip()
            if not user:
                sys.exit("Usuário vazio.")
            admin = input("Admin (acessa os logs)? (s/N): ").lower() == "s"
            try:
                c.execute("INSERT INTO users(username, password_hash, is_admin) VALUES (?,?,?)",
                          (user, ask_password(), int(admin)))
                print("Usuário criado.")
            except sqlite3.IntegrityError:
                sys.exit("Esse usuário já existe (use --reset para trocar a senha).")
        else:
            print(__doc__)


if __name__ == "__main__":
    main(sys.argv[1:])
