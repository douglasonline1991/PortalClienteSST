"""Testes funcionais e de integração para upload individual e troca de senha.

Uso:
    python tests_upload_account.py
"""
import io
import os
import re
import shutil
import sqlite3
import tempfile
import zipfile
from pathlib import Path

from werkzeug.security import check_password_hash, generate_password_hash


def _csrf(html):
    m = re.search(r'name="csrf_token"[^>]*value="([^"]+)"', html)
    assert m, "Token CSRF não encontrado no HTML"
    return m.group(1)


def _zip_bytes():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("documento.txt", "conteudo de teste")
    return buf.getvalue()


def _pdf_bytes():
    return b"%PDF-1.4\n1 0 obj\n<<>>\nendobj\ntrailer\n<<>>\n%%EOF\n"


def _login(client, username, password):
    r = client.get("/login")
    assert r.status_code == 200
    tok = _csrf(r.get_data(as_text=True))
    return client.post(
        "/login",
        data={"username": username, "password": password, "csrf_token": tok},
        follow_redirects=True,
    )


def run_tests():
    tmp = Path(tempfile.mkdtemp(prefix="portalsst_test_"))
    try:
        docs_dir = tmp / "docs"
        upload_dir = tmp / "uploads"
        db_path = tmp / "portal.db"
        docs_dir.mkdir()
        (docs_dir / "ClienteA").mkdir()
        (docs_dir / "ClienteA" / "info.txt").write_text("ok", encoding="utf-8")

        os.environ["SECRET_KEY"] = "chave-teste-automatizado-1234567890abcdef"
        os.environ["DB_PATH"] = str(db_path)
        os.environ["DOCS_DIR"] = str(docs_dir)
        os.environ["UPLOAD_DIR"] = str(upload_dir)
        os.environ["UPLOAD_MAX_MB"] = "1"  # 1 MB para testar limite facilmente
        os.environ["HTTPS"] = "0"
        os.environ["TRUST_PROXY"] = "0"

        import app as portal
        import create_user

        # Cria usuários de teste (alice, bob, admin)
        with sqlite3.connect(db_path) as c:
            c.execute(
                "INSERT INTO users(username, password_hash, is_admin, active) VALUES (?,?,?,1)",
                ("alice", generate_password_hash("AliceSenha@123"), 0),
            )
            c.execute(
                "INSERT INTO users(username, password_hash, is_admin, active) VALUES (?,?,?,1)",
                ("bob", generate_password_hash("BobSenha@12345"), 0),
            )
            c.execute(
                "INSERT INTO users(username, password_hash, is_admin, active) VALUES (?,?,?,1)",
                ("admin", generate_password_hash("AdminSenha@123"), 1),
            )

        c_alice = portal.app.test_client(); c_alice.environ_base["REMOTE_ADDR"] = "10.0.0.1"
        c_bob = portal.app.test_client(); c_bob.environ_base["REMOTE_ADDR"] = "10.0.0.2"
        c_admin = portal.app.test_client(); c_admin.environ_base["REMOTE_ADDR"] = "10.0.0.3"
        c_anon = portal.app.test_client(); c_anon.environ_base["REMOTE_ADDR"] = "10.0.0.4"

        # 1. Acesso anônimo bloqueado
        assert c_anon.get("/envios").status_code == 302
        assert c_anon.get("/conta/senha").status_code == 302
        print("PASS acesso anônimo bloqueado em /envios e /conta/senha")

        # 2. Login alice e envio válido (.pdf e .zip)
        r = _login(c_alice, "alice", "AliceSenha@123")
        assert "Documentos" in r.get_data(as_text=True)

        r = c_alice.get("/envios")
        assert r.status_code == 200
        tok = _csrf(r.get_data(as_text=True))

        # Upload sem CSRF deve falhar (400)
        r_nocsrf = c_alice.post(
            "/envios",
            data={"file": (io.BytesIO(_pdf_bytes()), "laudo.pdf")},
            content_type="multipart/form-data",
        )
        assert r_nocsrf.status_code == 400
        print("PASS upload sem CSRF rejeitado (400)")

        # Upload PDF válido
        r_pdf = c_alice.post(
            "/envios",
            data={"csrf_token": tok, "file": (io.BytesIO(_pdf_bytes()), "Relatorio SST.pdf")},
            content_type="multipart/form-data",
            follow_redirects=True,
        )
        assert r_pdf.status_code == 200
        html_alice = r_pdf.get_data(as_text=True)
        assert "enviado com sucesso" in html_alice
        assert "Relatorio_SST.pdf" in html_alice
        print("PASS upload .pdf válido para alice")

        # Upload ZIP válido
        tok = _csrf(html_alice)
        r_zip = c_alice.post(
            "/envios",
            data={"csrf_token": tok, "file": (io.BytesIO(_zip_bytes()), "pacote.zip")},
            content_type="multipart/form-data",
            follow_redirects=True,
        )
        assert r_zip.status_code == 200
        html_alice = r_zip.get_data(as_text=True)
        assert "pacote.zip" in html_alice
        print("PASS upload .zip válido para alice")

        # 3. Rejeição de extensão inválida, magic bytes falsos e tamanho acima do limite
        tok = _csrf(html_alice)
        r_exe = c_alice.post(
            "/envios",
            data={"csrf_token": tok, "file": (io.BytesIO(b"MZ..."), "virus.exe")},
            content_type="multipart/form-data",
            follow_redirects=True,
        )
        assert "Formato inválido" in r_exe.get_data(as_text=True)

        r_fake_pdf = c_alice.post(
            "/envios",
            data={"csrf_token": tok, "file": (io.BytesIO(b"nao sou pdf"), "falso.pdf")},
            content_type="multipart/form-data",
            follow_redirects=True,
        )
        assert "não corresponde a um .pdf ou .zip válido" in r_fake_pdf.get_data(as_text=True)

        big_pdf = _pdf_bytes() + (b"0" * (1024 * 1024 + 100))
        r_big = c_alice.post(
            "/envios",
            data={"csrf_token": tok, "file": (io.BytesIO(big_pdf), "grande.pdf")},
            content_type="multipart/form-data",
            follow_redirects=True,
        )
        assert r_big.status_code == 413 or "acima do limite" in r_big.get_data(as_text=True)
        print("PASS bloqueio de extensão inválida, magic bytes falsos e excesso de tamanho")

        # 4. Isolamento total entre usuários (alice vs bob) e separação de docs/
        alice_files = sorted(p.name for p in (upload_dir / "alice").iterdir())
        assert len(alice_files) == 2
        assert not (docs_dir / "alice").exists()
        assert not any("Relatorio_SST" in p.name for p in docs_dir.rglob("*"))

        _login(c_bob, "bob", "BobSenha@12345")
        r_bob = c_bob.get("/envios")
        bob_html = r_bob.get_data(as_text=True)
        assert "Relatorio_SST.pdf" not in bob_html
        assert "pacote.zip" not in bob_html
        assert "Você ainda não enviou nenhum arquivo" in bob_html

        # Bob tenta acessar/baixar arquivo da Alice diretamente pela URL
        for fname in alice_files:
            assert c_bob.get(f"/envios/baixar/{fname}").status_code == 404
            assert c_bob.get(f"/envios/ver/{fname}").status_code == 404
        assert c_bob.get("/envios/baixar/../alice/" + alice_files[0]).status_code == 404
        print("PASS isolamento individual por usuário e separação física de docs/")

        # Alice consegue visualizar o próprio PDF e baixar o próprio ZIP
        pdf_name = next(n for n in alice_files if n.endswith(".pdf"))
        zip_name = next(n for n in alice_files if n.endswith(".zip"))
        rv = c_alice.get(f"/envios/ver/{pdf_name}")
        assert rv.status_code == 200 and rv.data.startswith(b"%PDF-")
        rv.close()
        rd = c_alice.get(f"/envios/baixar/{zip_name}")
        assert rd.status_code == 200 and rd.data.startswith(b"PK")
        rd.close()
        assert c_alice.get(f"/envios/ver/{zip_name}").status_code == 404
        print("PASS alice visualiza próprio PDF e baixa próprio ZIP")

        # 5. Regra de 64 KB preservada nas rotas comuns (ex.: /login)
        tok_lg = _csrf(c_anon.get("/login").get_data(as_text=True))
        r_huge_login = c_anon.post("/login", data={"csrf_token": tok_lg, "username": "a" * 70000})
        assert r_huge_login.status_code == 413
        print("PASS trava de 64 KB preservada fora da rota de upload")

        # 6. Troca de senha pelo próprio usuário + integração com create_user.py
        r_pw = c_alice.get("/conta/senha")
        assert r_pw.status_code == 200
        tok_pw = _csrf(r_pw.get_data(as_text=True))

        # Senha atual errada
        r_bad = c_alice.post(
            "/conta/senha",
            data={
                "csrf_token": tok_pw,
                "current_password": "Errada@12345",
                "new_password": "NovaSenha@1234",
                "confirm_password": "NovaSenha@1234",
            },
        )
        assert "Senha atual incorreta" in r_bad.get_data(as_text=True)

        # Senha curta (< 10 caracteres)
        tok_pw = _csrf(r_bad.get_data(as_text=True))
        r_short = c_alice.post(
            "/conta/senha",
            data={
                "csrf_token": tok_pw,
                "current_password": "AliceSenha@123",
                "new_password": "curta",
                "confirm_password": "curta",
            },
        )
        assert "pelo menos 10 caracteres" in r_short.get_data(as_text=True)

        # Troca válida
        tok_pw = _csrf(r_short.get_data(as_text=True))
        r_ok = c_alice.post(
            "/conta/senha",
            data={
                "csrf_token": tok_pw,
                "current_password": "AliceSenha@123",
                "new_password": "AliceNovaSenha@2026",
                "confirm_password": "AliceNovaSenha@2026",
            },
            follow_redirects=True,
        )
        assert r_ok.status_code == 200
        assert "Senha alterada com sucesso" in r_ok.get_data(as_text=True)

        # Valida login com a nova senha e rejeição da antiga
        c_alice_new = portal.app.test_client(); c_alice_new.environ_base["REMOTE_ADDR"] = "10.0.0.5"
        r_old = _login(c_alice_new, "alice", "AliceSenha@123")
        assert "Usuário ou senha inválidos" in r_old.get_data(as_text=True)
        r_new = _login(c_alice_new, "alice", "AliceNovaSenha@2026")
        assert "Documentos" in r_new.get_data(as_text=True)
        print("PASS troca de senha pela web atualiza hash e autentica nova senha")

        # Integração com create_user.py --reset (fallback quando usuário esquece a senha)
        create_user.ask_password = lambda: generate_password_hash("ResetAdmin@2026")
        create_user.main(["--reset", "alice"])
        with sqlite3.connect(db_path) as c:
            row = c.execute("SELECT password_hash FROM users WHERE username='alice'").fetchone()
            assert check_password_hash(row[0], "ResetAdmin@2026")
        c_alice_reset = portal.app.test_client(); c_alice_reset.environ_base["REMOTE_ADDR"] = "10.0.0.6"
        r_reset_login = _login(c_alice_reset, "alice", "ResetAdmin@2026")
        assert "Documentos" in r_reset_login.get_data(as_text=True)
        print("PASS create_user.py --reset funciona perfeitamente após troca pela web")

        # 7. Auditoria no painel de logs (admin)
        _login(c_admin, "admin", "AdminSenha@123")
        logs_html = c_admin.get("/admin/logs").get_data(as_text=True)
        assert "upload" in logs_html
        assert "upload_download" in logs_html
        assert "password_change" in logs_html
        assert "password_change_fail" in logs_html
        print("PASS eventos de upload e troca de senha visíveis no painel de auditoria")

        print("\nTODOS OS TESTES FUNCIONAIS E DE INTEGRAÇÃO PASSARAM.")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    run_tests()
