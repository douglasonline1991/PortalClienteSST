"""Teste de fumaça: python tests_smoke.py  (usa banco temporário, não toca nos seus dados)."""
import os, re, sys, tempfile
from pathlib import Path

tmp = Path(tempfile.mkdtemp())
docs_tmp = tmp / "docs"  # documentos de teste próprios (não depende da sua pasta docs)
(docs_tmp / "Exemplo").mkdir(parents=True)
(docs_tmp / "Exemplo" / "LEIA-ME.txt").write_text("arquivo de teste", encoding="utf-8")
(docs_tmp / "Exemplo" / "backup_exemplo.bak").write_bytes(b"conteudo de teste")
os.environ.update(SECRET_KEY="x" * 64, HTTPS="0", TRUST_PROXY="0", DB_PATH=str(tmp / "t.db"), DOCS_DIR=str(docs_tmp))

import app as portal
from werkzeug.security import generate_password_hash
import sqlite3

with sqlite3.connect(portal.DB_PATH) as c:
    c.execute("INSERT INTO users(username,password_hash,is_admin) VALUES (?,?,1)",
              ("admin", generate_password_hash("senhaforte123"), ))
    c.execute("UPDATE users SET is_admin=1 WHERE username='admin'")
    c.execute("INSERT INTO users(username,password_hash) VALUES (?,?)",
              ("leitor", generate_password_hash("senhaforte456")))

portal.limiter.enabled = False
ok = lambda cond, msg: (print(("PASS " if cond else "FAIL ") + msg), cond or sys.exit(1))


def client(user=None, pw=None):
    c = portal.app.test_client()
    tok = re.search(r'name="csrf_token" value="([^"]+)"', c.get("/login").text).group(1)
    if user:
        r = c.post("/login", data={"username": user, "password": pw, "csrf_token": tok})
        return c, r
    return c, None

c = portal.app.test_client()
ok(c.get("/").status_code == 302, "sem login redireciona")
ok(c.get("/download/Exemplo/LEIA-ME.txt").status_code == 302, "download sem login bloqueado")

c, r = client("leitor", "errada")
ok("inválidos" in r.text, "senha errada rejeitada")

c, r = client("leitor", "senhaforte456")
ok(r.status_code == 302, "login válido")
ok("Exemplo" in c.get("/").text, "lista pastas")
ok("LEIA-ME" in c.get("/?p=Exemplo").text, "lista arquivos")
ok(c.get("/view/Exemplo/LEIA-ME.txt").status_code == 200, "visualiza txt")
r = c.get("/download/Exemplo/backup_exemplo.bak")
ok(r.status_code == 200 and "attachment" in r.headers["Content-Disposition"], "download .bak")
ok(c.get("/view/Exemplo/backup_exemplo.bak").status_code == 404, "view bloqueado p/ tipo não permitido")
ok(c.get("/download/../app.py").status_code == 404, "path traversal bloqueado")
ok(c.get("/download/%2e%2e/app.py").status_code == 404, "path traversal codificado bloqueado")
ok(c.get("/?p=../").status_code == 404, "listagem fora de docs bloqueada")
ok(c.get("/admin/logs").status_code == 403, "usuário comum sem acesso aos logs")
ok(c.post("/logout").status_code == 400, "logout sem CSRF rejeitado")

c, r = client("admin", "senhaforte123")
page = c.get("/admin/logs").text
ok("download" in page and "backup_exemplo.bak" in page and "leitor" in page, "admin vê download registrado")
ok("login_fail" in page, "admin vê falha de login")
csvr = c.get("/admin/logs.csv?event=download")
ok(csvr.status_code == 200 and "backup_exemplo.bak" in csvr.text, "export CSV filtrado")
print("\nTodos os testes passaram.")
