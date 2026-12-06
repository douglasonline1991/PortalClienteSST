"""Testes de tamanho de pasta, download de pasta (.zip) e logo.

Rode na pasta do projeto, com o venv ativo:   python tests_folder_features.py
Usa banco, documentos e pasta estática TEMPORÁRIOS: não toca nos seus dados nem no seu logo.
"""
import io, os, re, sys, tempfile, time, zipfile
from pathlib import Path

tmp = Path(tempfile.mkdtemp(prefix="pasta_test_"))
docs = tmp / "docs"
os.environ.update(SECRET_KEY="x" * 64, HTTPS="0", TRUST_PROXY="0",
                  DB_PATH=str(tmp / "t.db"), DOCS_DIR=str(docs), SIZE_PREWARM="0")

import app as portal
import folder_tools as ft
from werkzeug.security import generate_password_hash
import sqlite3

with sqlite3.connect(portal.DB_PATH) as c:
    c.execute("INSERT INTO users(username,password_hash,is_admin) VALUES ('admin',?,1)", (generate_password_hash("senhaforte123"),))
    c.execute("INSERT INTO users(username,password_hash) VALUES ('leitor',?)", (generate_password_hash("senhaforte456"),))

portal.limiter.enabled = False
FAILS = []


def ok(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg)
    if not cond:
        FAILS.append(msg)


def entrar(user, pw):
    c = portal.app.test_client()
    tok = re.search(r'name="csrf_token" value="([^"]+)"', c.get("/login").text).group(1)
    r = c.post("/login", data={"username": user, "password": pw, "csrf_token": tok})
    assert r.status_code == 302, "login de teste falhou"
    return c


def escrever(rel, conteudo):
    p = docs / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(conteudo if isinstance(conteudo, bytes) else conteudo.encode())
    return p


# ---------------------------------------------------------------- massa de dados
escrever("Cliente A/RTA/relatório março.pdf", b"P" * 5000)
escrever("Cliente A/RTA/notas.txt", "olá, ação\n" * 50)
escrever("Cliente A/backup.bak", b"B" * 12_000)
escrever("Cliente A/.oculto.txt", "segredo")
escrever("Cliente A/.privado/x.txt", "segredo")
escrever("Cliente B/único.txt", "x" * 10)
(docs / "Cliente C").mkdir()                       # pasta vazia
(docs / "Cliente D/sub vazia").mkdir(parents=True)  # só pastas vazias
escrever("raiz.txt", "r" * 100)
fora = tmp / "fora"
fora.mkdir()
(fora / "secreto.txt").write_text("nao pode vazar")
simbolicos = True
try:
    os.symlink(fora / "secreto.txt", docs / "Cliente A/link_para_fora.txt")
    os.symlink(fora, docs / "Cliente A/pasta_link")
    os.symlink(docs / "Cliente B/único.txt", docs / "Cliente A/link_interno.txt")
except (OSError, NotImplementedError):
    simbolicos = False

# tamanho esperado de Cliente A (visível): 5000 + 500 chars(utf-8) + 12000 (+ link_interno 10 se houver)
esperado_a = {"Cliente A/RTA/relatório março.pdf", "Cliente A/RTA/notas.txt", "Cliente A/backup.bak"}
if simbolicos:
    esperado_a.add("Cliente A/link_interno.txt")
bytes_a = sum((docs / r).stat().st_size for r in esperado_a)

leitor = entrar("leitor", "senhaforte456")
admin = entrar("admin", "senhaforte123")

# ---------------------------------------------------------------- importar o app não inicia varredura
ok(not ft._scanning and not ft._trabalhadores_iniciados, "importar o app não inicia varredura (create_user.py e testes não ficam presos)")
r = portal.app.test_client().get("/healthz")
ok(r.status_code == 200 and r.text == "ok", "/healthz responde 'ok' sem login e sem banco")
portal.limiter.enabled = True
cods = {portal.app.test_client().get("/healthz").status_code for _ in range(650)}
portal.limiter.enabled = False
ok(cods == {200}, "/healthz não conta no limite de requisições (verificação de saúde a cada 30 s)")

# ---------------------------------------------------------------- acesso e segurança
anon = portal.app.test_client()
r = anon.get("/download-folder/Cliente%20A")
ok(r.status_code == 302 and "/login" in r.headers["Location"], "download de pasta sem login redireciona ao login")
ok(leitor.get("/download-folder/..").status_code == 404, "rota ../ bloqueada (404)")
ok(leitor.get("/download-folder/%2e%2e/%2e%2e").status_code == 404, "path traversal codificado bloqueado")
ok(leitor.get("/download-folder/Cliente%20A/.privado").status_code == 404, "pasta oculta (ponto) bloqueada")
ok(leitor.get("/download-folder/Cliente%20A/backup.bak").status_code == 404, "arquivo (não pasta) retorna 404")
ok(leitor.get("/download-folder/Inexistente").status_code == 404, "pasta inexistente retorna 404")

# ---------------------------------------------------------------- conteúdo do .zip
r = leitor.get("/download-folder/Cliente%20A")
dados = r.data
r.close()
ok(r.status_code == 200 and r.mimetype == "application/zip", "retorna application/zip")
cd = r.headers.get("Content-Disposition", "")
ok("attachment" in cd and "filename*=UTF-8''Cliente%20A.zip" in cd, f"nome do arquivo no cabeçalho: {cd}")
z = zipfile.ZipFile(io.BytesIO(dados))
ok(z.testzip() is None, "zip íntegro (CRC de todos os arquivos confere)")
nomes = set(z.namelist())
ok(nomes == esperado_a, f"conteúdo exato (visíveis, sem ocultos nem links externos): {sorted(nomes)}")
ok(z.read("Cliente A/RTA/notas.txt") == (docs / "Cliente A/RTA/notas.txt").read_bytes(), "conteúdo dos arquivos idêntico (UTF-8)")
ok(not any(".oculto" in n or ".privado" in n for n in nomes), "arquivos e pastas ocultos não entram")
if simbolicos:
    ok("link_para_fora" not in " ".join(nomes) and "secreto" not in " ".join(nomes) and "pasta_link" not in " ".join(nomes),
       "link simbólico para fora de docs não vaza")
    ok(z.read("Cliente A/link_interno.txt") == b"x" * 10, "link simbólico interno é incluído")
ok(all(n.startswith("Cliente A/") for n in nomes), "tudo dentro da pasta raiz 'Cliente A/' (extrai em uma pasta)")

# subpasta: nome do zip e prefixo
r = leitor.get("/download-folder/Cliente%20A/RTA")
z2 = zipfile.ZipFile(io.BytesIO(r.data)); r.close()
ok(set(z2.namelist()) == {"RTA/relatório março.pdf", "RTA/notas.txt"}, "subpasta: prefixo é só a própria pasta")

# ---------------------------------------------------------------- auditoria
with sqlite3.connect(portal.DB_PATH) as c:
    linhas = c.execute("SELECT username, event, file_path FROM audit_log WHERE event='download_folder' ORDER BY id").fetchall()
ok(linhas and linhas[0] == ("leitor", "download_folder", "Cliente A"), f"evento 'download_folder' registrado: {linhas[:2]}")
logs = admin.get("/admin/logs?event=download_folder")
ok(logs.status_code == 200 and "Cliente A/RTA" in logs.text and "s-download_folder" in logs.text, "painel de logs filtra e destaca o evento")

# ---------------------------------------------------------------- limites e casos especiais
r = leitor.get("/download-folder/Cliente%20C")
ok(r.status_code == 302, "pasta vazia: redireciona (não gera zip vazio)")
ok("não tem arquivos" in leitor.get("/").text, "pasta vazia: mensagem exibida na lista")
r = leitor.get("/download-folder/Cliente%20D")
ok(r.status_code == 302, "pasta só com subpastas vazias: redireciona")

ft.ZIP_MAX_FILES = 2
r = leitor.get("/download-folder/Cliente%20A")
ok(r.status_code == 302, "acima do limite de arquivos: recusado")
ok("grande demais" in leitor.get("/").text, "mensagem de limite de arquivos exibida")
ft.ZIP_MAX_FILES = 5000
ft.ZIP_MAX_MB = 0.00001  # limite minúsculo: qualquer pasta com dados excede
r = leitor.get("/download-folder/Cliente%20A")
ok(r.status_code == 302, "acima do limite de tamanho: recusado")
leitor.get("/")  # consome a mensagem pendente
ft.ZIP_MAX_MB = 2048

# ---------------------------------------------------------------- concorrência e vagas
usadas = 0
while ft.SLOTS.acquire(blocking=False):
    usadas += 1
ok(usadas == ft.ZIP_CONCURRENT, f"vagas simultâneas = {ft.ZIP_CONCURRENT}")
r = leitor.get("/download-folder/Cliente%20B")
ok(r.status_code == 302 and "em andamento" in leitor.get("/").text, "sem vaga: pede para tentar de novo")
for _ in range(usadas):
    ft.SLOTS.release()
for _ in range(ft.ZIP_CONCURRENT + 2):  # vários downloads seguidos não podem vazar vagas
    r = leitor.get("/download-folder/Cliente%20B"); _ = r.data; r.close()
livres = 0
while ft.SLOTS.acquire(blocking=False):
    livres += 1
for _ in range(livres):
    ft.SLOTS.release()
ok(livres == ft.ZIP_CONCURRENT, "vagas são devolvidas ao terminar (sem vazamento)")
r = leitor.get("/download-folder/Cliente%20A")  # cliente desiste no meio
next(iter(r.response)); r.close()
livres = 0
while ft.SLOTS.acquire(blocking=False):
    livres += 1
for _ in range(livres):
    ft.SLOTS.release()
ok(livres == ft.ZIP_CONCURRENT, "vaga devolvida mesmo se o cliente cancelar o download")

# ---------------------------------------------------------------- tamanho da pasta (varredura)
ft.clear_cache()
st = ft.scan_now(docs / "Cliente A", docs)
ok(st["files"] == len(esperado_a) and st["bytes"] == bytes_a and not st["partial"], f"tamanho = soma dos arquivos visíveis ({st})")
sub = ft._sizes.get(ft._key(docs / "Cliente A" / "RTA"))
ok(sub and sub["files"] == 2 and sub["bytes"] == (docs / "Cliente A/RTA/relatório março.pdf").stat().st_size + (docs / "Cliente A/RTA/notas.txt").stat().st_size,
   "uma varredura já guarda o tamanho de cada subpasta (cache em todos os níveis)")
ok(ft.scan_now(docs / "Cliente C", docs)["files"] == 0, "pasta vazia: 0 arquivos")
parcial = ft.scan_now(docs, docs, max_seconds=-1)
ok(parcial["partial"] is True and ft.describe(parcial)["size"].endswith("+"), "varredura que estoura o tempo é marcada como parcial ('+')")
d = ft.describe({"files": 5001, "bytes": 10, "partial": False})
ok(d["zip_ok"] is False and "Acima do limite" in d["zip_msg"], "descrição marca pasta acima do limite")

# ---------------------------------------------------------------- tamanho em segundo plano
ft.clear_cache()
t0 = time.monotonic()
e, fresca = ft.get_stats(docs / "Cliente A", docs)
ok(e is None and fresca is False and time.monotonic() - t0 < 0.5, "sem valor em cache: responde na hora ('calculando') e agenda a varredura")
ok(ft.wait_idle(15), "a varredura em segundo plano termina")
e, fresca = ft.get_stats(docs / "Cliente A", docs)
ok(e and fresca and e["bytes"] == bytes_a, "depois da varredura o valor está pronto e recente")
d = ft.describe(None)
ok(d["pending"] is True and d["known"] is False, "descrição de valor ainda não calculado = pendente")
escrever("Cliente A/novo.txt", "z" * 1000)
e, fresca = ft.get_stats(docs / "Cliente A", docs)
ok(e["bytes"] == bytes_a, "dentro da validade, o valor em cache é mantido")
validade = ft.SIZE_CACHE_S
ft.SIZE_CACHE_S = 0
e, fresca = ft.get_stats(docs / "Cliente A", docs)
ok(e is not None and e["bytes"] == bytes_a and fresca is False, "valor vencido continua sendo exibido enquanto atualiza (sem tela vazia)")
ok(ft.wait_idle(15), "atualização em segundo plano termina")
ft.SIZE_CACHE_S = validade
e, fresca = ft.get_stats(docs / "Cliente A", docs)
ok(e["bytes"] == bytes_a + 1000 and fresca, "após atualizar, enxerga o arquivo novo")
(docs / "Cliente A/novo.txt").unlink()
ft.SIZE_ENABLED = False
ft.clear_cache()
ok(ft.get_stats(docs / "Cliente A", docs) == (None, True) and ft.describe(None)["pending"] is False and not ft._scanning, "SIZE_ENABLED=0: nada é agendado e aparece '—'")
ft.SIZE_ENABLED = True

# ---------------------------------------------------------------- página: tamanhos e botões
ft.clear_cache()
pag = leitor.get("/").text
ok("calculando" in pag and 'data-pend="1"' in pag, "sem cache: a lista abre na hora mostrando 'calculando…'")
ok(ft.wait_idle(15), "varredura da tela termina")
j = leitor.get("/folder-sizes").get_json()
ok(j["pending"] is False and j["dirs"]["Cliente A"]["known"] and j["dirs"]["Cliente A"]["bytes"] == bytes_a, "rota /folder-sizes devolve os tamanhos prontos")
ok({"Cliente A", "Cliente B", "Cliente C", "Cliente D"} <= set(j["dirs"]) and j["current"]["known"], "…para todas as subpastas e para a pasta atual")
pag = leitor.get("/").text
ok(all(f'data-rel="{k}"' in pag for k in j["dirs"]), "as chaves da rota coincidem com data-rel das linhas (a tela usa isso para atualizar)")
ok('data-pend' not in pag.split('id="itens"')[0].split('id="resumo"')[1][:200], "pronto: sem marca de pendente no resumo")
jr = leitor.get("/folder-sizes?p=Cliente%20A").get_json()
ok("Cliente A/RTA" in jr["dirs"] and jr["dirs"]["Cliente A/RTA"]["count"] == 2, "rota funciona para subpastas")
ok(anon.get("/folder-sizes").status_code == 302, "/folder-sizes exige login")
ok(leitor.get("/folder-sizes?p=..").status_code == 404 and leitor.get("/folder-sizes?p=Cliente%20A/backup.bak").status_code == 404
   and leitor.get("/folder-sizes?p=Cliente%20A/.privado").status_code == 404, "/folder-sizes bloqueia traversal, arquivo e pasta oculta")
portal.limiter.enabled = True
cods = []
for _ in range(40):
    r = leitor.get("/folder-sizes"); cods.append(r.status_code)
portal.limiter.enabled = False
ok(set(cods) == {200}, "/folder-sizes não conta no limite de requisições (a tela consulta várias vezes)")

pag = leitor.get("/").text
ok(f'data-bytes="{bytes_a}"' in pag, "lista da raiz traz o tamanho (bytes) de cada pasta")
m = re.search(r'Cliente A</span>.*?class="tam"[^>]*>([^<]+)<', pag, re.S)
ok(m and m.group(1).strip() == ft.human_size(bytes_a), f"tamanho legível da pasta na lista: {m.group(1).strip() if m else None}")
ok('href="/download-folder/Cliente%20A"' in pag, "botão .zip por pasta aponta para a rota")
ok('href="/download-folder/Cliente%20C"' not in pag, "pasta vazia não tem botão .zip")
ok("no total" in pag, "resumo da pasta mostra o total")
ok('data-url-tamanhos="/folder-sizes"' in pag, "a tela recebe a URL para consultar os tamanhos")
leitor.get("/?p=Cliente%20A")
ft.wait_idle(15)  # varredura da subpasta
pag2 = leitor.get("/?p=Cliente%20A").text
ok('class="btn"' in pag2 and 'href="/download-folder/Cliente%20A"' in pag2 and ft.human_size(bytes_a) in pag2, "botão 'Baixar pasta' no topo com o tamanho")
ft.ZIP_MAX_FILES = 1
pag3 = leitor.get("/?p=Cliente%20A").text
ok('aria-disabled="true"' in pag3 and "Acima do limite" in pag3 and 'href="/download-folder/Cliente%20A"' not in pag3, "pasta acima do limite: botão desabilitado com explicação")
ft.ZIP_MAX_FILES = 5000

# ---------------------------------------------------------------- logo
estatica_real = portal.app.static_folder
logos = tmp / "static"
logos.mkdir()
portal.app.static_folder = str(logos)
try:
    ok("<img" not in anon.get("/login").text.split("<main")[1].split("</main>")[0], "sem arquivo de logo: usa o ícone padrão")
    (logos / "logo.svg").write_text('<svg xmlns="http://www.w3.org/2000/svg" width="120" height="30"><rect width="120" height="30" fill="#c00"/></svg>')
    tela = leitor.get("/").text
    ok('class="logo-claro"' in tela and "logo.svg" in tela and "placa" in tela, "logo no cabeçalho (com 'placa' branca no tema escuro, pois não há versão escura)")
    ok("logo.svg" in anon.get("/login").text and "login-logo" in anon.get("/login").text, "logo também na tela de login")
    ok('rel="icon"' in tela and "logo.svg" in tela.split('rel="icon"')[1][:80], "logo usado como ícone da aba (favicon)")
    (logos / "logo-dark.png").write_bytes(b"\x89PNG\r\n\x1a\n")
    tela = leitor.get("/").text
    ok('class="logo-escuro"' in tela and "placa" not in tela.split('class="marca-logo')[1][:40], "versão escura do logo é usada quando existe")
    (logos / "favicon.ico").write_bytes(b"\0")
    ok("favicon.ico" in leitor.get("/").text, "favicon próprio tem prioridade")
    os.environ["COMPANY_NAME"] = "Empresa Teste"
    ok('alt="Empresa Teste"' in leitor.get("/").text, "texto alternativo usa COMPANY_NAME")
finally:
    portal.app.static_folder = estatica_real
    os.environ.pop("COMPANY_NAME", None)

# ---------------------------------------------------------------- limite de requisições (10 por hora)
portal.limiter.enabled = True
try:
    portal.limiter.reset()
except Exception:
    pass
codigos = []
for _ in range(12):
    r = leitor.get("/download-folder/Cliente%20B")
    codigos.append(r.status_code)
    r.close()
ok(429 in codigos and codigos.index(429) == 10, f"limite de 10 downloads de pasta por hora (resposta 429 na 11ª): {codigos}")
portal.limiter.enabled = False

# ---------------------------------------------------------------- convivência com uma rota já existente
from flask import Flask
outra = Flask("outra")
outra.config["SECRET_KEY"] = "x"

@outra.route("/meu-zip/<path:caminho>")
def download_folder(caminho):
    return "da-minha-rota"

class _Limitador:
    def limit(self, *_a, **_k):
        return lambda f: f

    def exempt(self, f):
        return f

try:
    ft.register(outra, docs=docs, safe_path=lambda r: None, log_event=lambda *a, **k: None, limiter=_Limitador())
    registrou = True
except Exception as e:  # noqa: BLE001
    registrou = False
    print("   erro:", e)
ok(registrou, "register() não quebra quando já existe uma rota 'download_folder'")
with outra.test_request_context():
    ctx = {}
    for f in outra.template_context_processors[None]:
        ctx.update(f())
    ok(ctx["zip_url"]("A/B") == "/meu-zip/A/B", f"botões usam a rota existente, com o nome do parâmetro dela: {ctx['zip_url']('A/B')}")
ok(outra.test_client().get("/meu-zip/x").text == "da-minha-rota", "a rota existente continua respondendo")

print("\n" + ("TODOS OS TESTES PASSARAM" if not FAILS else f"{len(FAILS)} FALHA(S)"))
sys.exit(1 if FAILS else 0)
