"""Ferramentas de pasta do portal: tamanho, download em .zip e logo da empresa.

Uso (em app.py): `import folder_tools` e, no fim do arquivo, antes de init_db():
    folder_tools.register(app, docs=DOCS, safe_path=safe_path, log_event=log_event, limiter=limiter)

Regras de visibilidade (iguais às do resto do portal, e usadas tanto no tamanho quanto no .zip,
então o tamanho mostrado é o do que realmente vai no arquivo):
  - nomes iniciados por ponto são ignorados;
  - pastas que são links simbólicos não são seguidas;
  - links simbólicos para arquivos fora de docs (ou para itens ocultos) são ignorados.

Variáveis opcionais no .env:
  ZIP_MAX_MB=2048      limite de tamanho de um .zip (padrão 2048 MB)
  ZIP_MAX_FILES=5000   limite de arquivos de um .zip
  ZIP_CONCURRENT=2     quantos .zip podem ser gerados ao mesmo tempo
  COMPANY_NAME=...     texto alternativo do logotipo
  SIZE_ENABLED=1       0 desliga o cálculo de tamanho de pasta (mostra "—")
  SIZE_PREWARM=1       calcula os tamanhos em segundo plano ao iniciar o servidor
  SIZE_CACHE_MIN=60    minutos até um tamanho ser recalculado (o valor antigo continua sendo exibido)
  SIZE_SCAN_MAX_MIN=120  tempo máximo de uma varredura (acima disso o resultado é marcado como parcial "+")

Tamanhos de pasta são calculados em SEGUNDO PLANO (importante com muitos arquivos, por exemplo centenas de GB):
a tela nunca espera o cálculo; mostra "calculando…" e se atualiza sozinha quando o valor fica pronto.
"""
import os
import posixpath
import queue
import re
import threading
import time
import unicodedata
import zipfile
from pathlib import Path
from urllib.parse import quote

from flask import Response, abort, flash, jsonify, redirect, request, url_for
from flask_login import login_required


def _env_int(name, default):
    try:
        return max(int(os.environ.get(name, default)), 1)
    except (TypeError, ValueError):
        return default


ZIP_MAX_MB = _env_int("ZIP_MAX_MB", 300000)
ZIP_MAX_FILES = _env_int("ZIP_MAX_FILES", 50000)
ZIP_CONCURRENT = _env_int("ZIP_CONCURRENT", 5)

SIZE_ENABLED = os.environ.get("SIZE_ENABLED", "1") != "0"
SIZE_PREWARM = os.environ.get("SIZE_PREWARM", "1") != "0"
SIZE_CACHE_S = _env_int("SIZE_CACHE_MIN", 60) * 60       # validade de um tamanho calculado
SIZE_SCAN_MAX_S = _env_int("SIZE_SCAN_MAX_MIN", 120) * 60  # tempo máximo de uma varredura
SIZE_WORKERS = 2           # varreduras simultâneas (o resto fica na fila)
_MAX_ENTRIES = 200_000     # pastas guardadas no cache (as mais rasas têm prioridade)
# Formatos já comprimidos: guardar sem recomprimir (mais rápido, mesmo tamanho)
STORED_EXT = {".pdf", ".zip", ".7z", ".rar", ".gz", ".jpg", ".jpeg", ".png", ".webp", ".gif",
              ".docx", ".xlsx", ".pptx", ".mp4", ".mp3", ".bak", ".zap"}

SLOTS = threading.BoundedSemaphore(ZIP_CONCURRENT)
_lock = threading.Lock()


# ---------------------------------------------------------------- utilidades
def human_size(n):
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024


def _hidden(parts):
    return any(p.startswith(".") for p in parts)


def iter_visible_files(folder, docs):
    """Gera (caminho, tamanho) dos arquivos visíveis de `folder`, recursivamente
    (arquivos da pasta primeiro, depois as subpastas, em ordem alfabética)."""
    try:
        with os.scandir(folder) as it:
            entries = sorted(it, key=lambda e: e.name.lower())
    except OSError:
        return
    dirs = []
    for e in entries:
        if e.name.startswith("."):
            continue
        try:
            if e.is_dir(follow_symlinks=False):
                dirs.append(e.path)
            elif e.is_file():  # arquivo comum ou link para arquivo
                p = Path(e.path)
                if e.is_symlink():
                    real = p.resolve()
                    if not real.is_relative_to(docs) or _hidden(real.relative_to(docs).parts):
                        continue
                yield p, e.stat().st_size
        except OSError:
            continue
    for d in dirs:
        yield from iter_visible_files(d, docs)


# ---------------------------------------------------------------- tamanho da pasta
_sizes = {}          # caminho normalizado -> {"t", "files", "bytes", "partial"}
_scanning = set()    # pastas com varredura agendada ou em andamento
_idle = threading.Condition(_lock)
_fila = queue.Queue()
_trabalhadores_iniciados = False


def _key(path):
    return os.path.normcase(os.path.normpath(str(path)))


def _fresh(entry):
    return bool(entry) and time.monotonic() - entry["t"] < SIZE_CACHE_S


def clear_cache():
    with _lock:
        _sizes.clear()


def _store(path, res, depth):
    with _lock:
        if len(_sizes) < _MAX_ENTRIES or depth <= 3:
            _sizes[_key(path)] = dict(res, t=time.monotonic())


class _Scan:
    def __init__(self, docs, max_seconds):
        self.docs = docs
        self.deadline = time.monotonic() + max_seconds if max_seconds else None
        self.partial = False

    def expired(self):
        return self.deadline is not None and time.monotonic() > self.deadline


def _scan_dir(path, sc, depth, reuse_fresh):
    """(arquivos, bytes, parcial) de uma pasta, recursivo. Guarda no cache o resultado de CADA pasta visitada,
    então uma única varredura da raiz preenche todos os níveis. Pastas com resultado recente são reaproveitadas."""
    try:
        with os.scandir(path) as it:
            entries = list(it)
    except OSError:
        return 0, 0, False
    files = total = 0
    partial = False
    for e in entries:
        if e.name.startswith("."):
            continue
        try:
            if e.is_dir(follow_symlinks=False):
                if sc.expired():
                    sc.partial = partial = True
                    continue
                with _lock:
                    c = _sizes.get(_key(e.path))
                if reuse_fresh and _fresh(c):
                    f, b, p = c["files"], c["bytes"], c["partial"]
                else:
                    f, b, p = _scan_dir(e.path, sc, depth + 1, reuse_fresh)
                files += f
                total += b
                partial = partial or p
            elif e.is_file():
                if e.is_symlink():
                    real = Path(e.path).resolve()
                    if not real.is_relative_to(sc.docs) or _hidden(real.relative_to(sc.docs).parts):
                        continue
                total += e.stat().st_size
                files += 1
        except OSError:
            continue
    _store(path, {"files": files, "bytes": total, "partial": partial}, depth)
    return files, total, partial


def scan_now(folder, docs, max_seconds=None):
    """Varredura síncrona (usada em testes e pela rotina de segundo plano); devolve o resultado da pasta."""
    sc = _Scan(docs, max_seconds)
    f, b, p = _scan_dir(str(folder), sc, 0, False)
    return {"files": f, "bytes": b, "partial": p}


def _job(folder, docs):
    key = _key(folder)
    try:
        with _lock:
            e = _sizes.get(key)
        if not _fresh(e):
            _scan_dir(str(folder), _Scan(docs, SIZE_SCAN_MAX_S), 0, True)
    except Exception:  # noqa: BLE001  (um erro de leitura nunca deve derrubar o servidor)
        pass
    finally:
        with _idle:
            _scanning.discard(key)
            _idle.notify_all()


def _trabalhador():
    while True:
        folder, docs = _fila.get()
        try:
            _job(folder, docs)
        finally:
            _fila.task_done()


def schedule(folder, docs):
    """Agenda (sem bloquear) o cálculo do tamanho de uma pasta, se ainda não estiver agendado.
    As varreduras rodam em threads 'daemon': nunca impedem o programa de encerrar (ex.: create_user.py)."""
    global _trabalhadores_iniciados
    if not SIZE_ENABLED:
        return
    key = _key(folder)
    with _lock:
        if key in _scanning:
            return
        _scanning.add(key)
        iniciar = not _trabalhadores_iniciados
        _trabalhadores_iniciados = True
    if iniciar:
        for n in range(SIZE_WORKERS):
            threading.Thread(target=_trabalhador, name=f"tamanho-{n}", daemon=True).start()
    _fila.put((folder, docs))


def wait_idle(timeout=30):
    """Espera as varreduras terminarem (usado em testes)."""
    end = time.monotonic() + timeout
    with _idle:
        while _scanning:
            left = end - time.monotonic()
            if left <= 0:
                return False
            _idle.wait(left)
    return True


def get_stats(folder, docs):
    """(resultado ou None, está_recente). Nunca bloqueia: sem valor ainda, devolve None e agenda o cálculo;
    com valor antigo, devolve o antigo e agenda a atualização."""
    if not SIZE_ENABLED:
        return None, True
    with _lock:
        e = _sizes.get(_key(folder))
    fresh = _fresh(e)
    if not fresh:
        schedule(folder, docs)
    return e, fresh


def describe(entry, fresh=True):
    """Campos prontos para o template."""
    if entry is None:
        return {"known": False, "pending": SIZE_ENABLED, "stale": False, "partial": False, "size": "—",
                "bytes": 0, "count": 0, "zip_ok": True, "zip_msg": ""}
    too_big = entry["files"] > ZIP_MAX_FILES or entry["bytes"] > ZIP_MAX_MB * 1048576
    return {
        "known": True, "pending": False, "stale": not fresh, "partial": entry["partial"],
        "size": human_size(entry["bytes"]) + ("+" if entry["partial"] else ""),
        "bytes": entry["bytes"],
        "count": entry["files"],
        "zip_ok": not too_big,
        "zip_msg": (f"Acima do limite para .zip ({ZIP_MAX_FILES} arquivos ou {ZIP_MAX_MB} MB). "
                    "Abra a pasta e baixe por subpasta ou arquivo.") if too_big else "",
    }


def annotate_dirs(dirs, docs, current=None):
    """Acrescenta tamanho/contagem a cada pasta da listagem (dicts com 'rel'). As subpastas entram na fila
    antes da pasta atual, para o resultado das filhas (mais rápido) aparecer primeiro."""
    for d in dirs:
        d.update(describe(*get_stats(docs / d["rel"], docs)))
    if current is not None:
        get_stats(current, docs)


def describe_folder(folder, docs):
    return describe(*get_stats(folder, docs))


def prewarm(docs):
    """Começa a calcular os tamanhos em segundo plano. Chamado pelo run.py (servidor), NUNCA na importação,
    para que comandos como create_user.py não iniciem uma varredura de centenas de GB."""
    if SIZE_ENABLED and SIZE_PREWARM:
        schedule(docs, docs)


# ---------------------------------------------------------------- download em .zip
class _Sink:
    """Destino 'sem retorno' para o zipfile: acumula bytes e entrega aos poucos."""

    def __init__(self):
        self._buf = bytearray()
        self._pos = 0

    def write(self, data):
        self._buf += data
        self._pos += len(data)
        return len(data)

    def tell(self):
        return self._pos

    def flush(self):
        pass

    def drain(self):
        if self._buf:
            data = bytes(self._buf)
            self._buf.clear()
            yield data


def _attachment(name):
    ascii_name = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    ascii_name = re.sub(r'[^A-Za-z0-9._ -]', "_", ascii_name) or "pasta.zip"
    return f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(name)}"


def _zip_stream(folder, files):
    """Gera o .zip aos poucos (sem arquivo temporário e sem carregar tudo na memória)."""
    sink = _Sink()
    avisos = []
    with zipfile.ZipFile(sink, "w", zipfile.ZIP_DEFLATED, compresslevel=1, allowZip64=True) as z:
        for p in files:
            arc = f"{folder.name}/{p.relative_to(folder).as_posix()}"
            try:
                zi = zipfile.ZipInfo.from_file(p, arc, strict_timestamps=False)
                zi.compress_type = zipfile.ZIP_STORED if p.suffix.lower() in STORED_EXT else zipfile.ZIP_DEFLATED
                zi._compresslevel = 1
                with open(p, "rb") as src, z.open(zi, "w", force_zip64=zi.file_size > (1 << 30)) as dst:
                    while True:
                        chunk = src.read(256 * 1024)
                        if not chunk:
                            break
                        dst.write(chunk)
                        yield from sink.drain()
            except OSError as e:
                avisos.append(f"{arc}: {e.strerror or e}")
        if avisos:
            texto = ("Os arquivos abaixo não puderam ser lidos e podem estar ausentes ou incompletos:\r\n"
                     + "\r\n".join(avisos) + "\r\n")
            z.writestr(f"{folder.name}/_AVISOS.txt", texto)
    yield from sink.drain()


def _voltar(rel):
    ref = request.referrer
    if ref and ref.startswith(request.host_url):
        return ref
    parent = rel.rsplit("/", 1)[0] if "/" in rel else ""
    return url_for("index", p=parent) if parent else url_for("index")


def register(app, *, docs, safe_path, log_event, limiter):
    """Liga rota de .zip, auxiliares de template (zip_url, logo) ao app Flask."""

    def download_folder(rel):
        folder = safe_path(rel)
        if not folder.is_dir() or folder == docs:
            abort(404)
        files, total = [], 0
        for p, size in iter_visible_files(folder, docs):
            files.append(p)
            total += size
            if len(files) > ZIP_MAX_FILES or total > ZIP_MAX_MB * 1048576:
                flash(f"A pasta é grande demais para um único .zip (limite: {ZIP_MAX_FILES} arquivos "
                      f"ou {ZIP_MAX_MB} MB). Baixe por subpasta ou por arquivo.")
                return redirect(_voltar(rel))
        if not files:
            flash("Esta pasta não tem arquivos para baixar.")
            return redirect(_voltar(rel))
        if not SLOTS.acquire(blocking=False):
            flash("Há outros downloads de pasta em andamento. Tente novamente em instantes.")
            return redirect(_voltar(rel))
        try:
            log_event("download_folder", rel)
            resp = Response(_zip_stream(folder, files), mimetype="application/zip",
                            headers={"Content-Disposition": _attachment(folder.name + ".zip"),
                                     "X-Accel-Buffering": "no"})
            resp.call_on_close(SLOTS.release)  # libera a vaga ao terminar ou se o cliente desistir
        except Exception:
            SLOTS.release()
            raise
        return resp

    if "download_folder" in app.view_functions:
        # Já existe uma rota com esse nome (sua implementação): ela é mantida; só ligamos os botões a ela.
        app.logger.warning("folder_tools: rota 'download_folder' já existe; mantendo a existente.")
    else:
        app.add_url_rule("/download-folder/<path:rel>", endpoint="download_folder",
                         view_func=login_required(limiter.limit("10 per hour")(download_folder)))

    def zip_url(rel):
        regra = next(iter(app.url_map.iter_rules("download_folder")))
        argumento = next(iter(regra.arguments))  # nome do parâmetro de caminho, seja qual for
        return url_for("download_folder", **{argumento: rel})

    @app.route("/folder-sizes")
    @login_required
    @limiter.exempt
    def folder_sizes():
        """Tamanhos já calculados das pastas de uma listagem (a tela consulta enquanto há 'calculando…')."""
        rel = request.args.get("p", "")
        folder = safe_path(rel) if rel else docs
        if not folder.is_dir():
            abort(404)
        campos = ("known", "pending", "size", "bytes", "count", "zip_ok", "zip_msg")
        dirs, pendente = {}, False
        try:
            with os.scandir(folder) as it:
                subpastas = sorted((e for e in it if not e.name.startswith(".") and e.is_dir()), key=lambda e: e.name.lower())
        except OSError:
            subpastas = []
        for e in subpastas:
            d = describe(*get_stats(Path(e.path), docs))
            pendente = pendente or d["pending"]
            dirs[posixpath.join(rel, e.name) if rel else e.name] = {k: d[k] for k in campos}
        cur = describe(*get_stats(folder, docs))
        pendente = pendente or cur["pending"]
        return jsonify({"current": {k: cur[k] for k in campos}, "dirs": dirs, "pending": pendente})

    @app.route("/healthz")
    @limiter.exempt
    def healthz():
        """Verificação de saúde (contêiner/monitoramento): sem login, sem banco, sem dados."""
        return Response("ok", mimetype="text/plain")

    def achar(stem, exts):
        static = Path(app.static_folder)  # lido a cada uso (permite trocar a pasta em testes)
        for ext in exts:
            f = static / (stem + ext)
            if f.is_file():
                return url_for("static", filename=f.name, v=int(f.stat().st_mtime))
        return None

    @app.context_processor
    def _auxiliares_de_interface():
        img = (".svg", ".png", ".webp", ".jpg", ".jpeg")
        logo = achar("logo", img)
        return {
            "zip_url": zip_url,
            "sizes_url": url_for("folder_sizes"),
            "logo_url": logo,
            "logo_dark_url": achar("logo-dark", img),
            "favicon_url": achar("favicon", img + (".ico",)) or logo,
            "empresa": os.environ.get("COMPANY_NAME", ""),
        }
