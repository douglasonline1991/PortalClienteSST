#!/usr/bin/env python3
"""
Backup do PortalClienteSST (Windows e Linux, somente biblioteca padrão).

O que faz:
  1. Banco SQLite: cópia CONSISTENTE via API de backup (seguro com o serviço
     rodando e o modo WAL ativo), verificação de integridade e compactação .gz.
  2. Documentos (pasta docs): cópia incremental para <destino>/docs
     (só copia o que é novo ou mudou; NÃO apaga nada no destino), ou um .zip
     datado com --docs zip.
  3. Retenção: remove bancos/zips antigos (somente arquivos criados por este script).
  4. (Opcional) --env guarda cópia do .env. Contém segredo: use só em destino protegido.

Uso (na pasta do projeto, com o venv ativo ou com o python do venv):
  python backup_portal.py --dest D:\\BackupsPortalSST
  python backup_portal.py --dest D:\\BackupsPortalSST --keep-days 60 --docs zip
  python backup_portal.py --dest \\\\servidor\\backup\\portal --no-docs

Código de saída: 0 = sucesso, 1 = falha (use no Agendador de Tarefas / cron).
"""
import argparse
import gzip
import os
import shutil
import sqlite3
import sys
import time
import zipfile
from datetime import datetime
from pathlib import Path


def load_env(base: Path) -> dict:
    """Lê o .env (CHAVE=VALOR, sem aspas). Variáveis de ambiente prevalecem."""
    env = {}
    f = base / ".env"
    if f.exists():
        for line in f.read_text(encoding="utf-8-sig").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                env[k.strip()] = v.strip()
    env.update({k: v for k, v in os.environ.items() if k in ("DB_PATH", "DOCS_DIR")})
    return env


def resolve(base: Path, value: str, default: str) -> Path:
    p = Path(value or default)
    return p if p.is_absolute() else (base / p)


class Log:
    def __init__(self, logfile: Path):
        self.f = open(logfile, "a", encoding="utf-8")

    def __call__(self, msg: str):
        line = f"{datetime.now():%Y-%m-%d %H:%M:%S}  {msg}"
        print(line)
        self.f.write(line + "\n")
        self.f.flush()


def backup_db(db: Path, dest: Path, stamp: str, log: Log) -> Path:
    if not db.exists():
        raise FileNotFoundError(f"Banco não encontrado: {db}")
    tmp = dest / f"portal_{stamp}.db.tmp"
    src = sqlite3.connect(f"file:{db.as_posix()}?mode=ro", uri=True, timeout=30)
    dst = sqlite3.connect(tmp)
    try:
        src.backup(dst)  # cópia consistente, mesmo com o serviço em uso
    finally:
        dst.close()
        src.close()

    chk = sqlite3.connect(tmp)
    try:
        result = chk.execute("PRAGMA integrity_check").fetchone()[0]
        n_users = chk.execute("SELECT COUNT(*) FROM users").fetchone()[0]
        n_logs = chk.execute("SELECT COUNT(*) FROM audit_log").fetchone()[0]
    finally:
        chk.close()
    if result != "ok":
        tmp.unlink(missing_ok=True)
        raise RuntimeError(f"Verificação de integridade falhou: {result}")

    final = dest / f"portal_{stamp}.db.gz"
    with open(tmp, "rb") as fin, gzip.open(final, "wb", compresslevel=6) as fout:
        shutil.copyfileobj(fin, fout)
    tmp.unlink()
    log(f"Banco OK: {final.name} ({final.stat().st_size/1024:.0f} KB; "
        f"{n_users} usuários, {n_logs} registros de auditoria; integridade ok)")
    return final


def sync_docs(docs: Path, dest: Path, log: Log) -> None:
    """Cópia incremental: copia arquivo novo ou alterado (tamanho/data). Não apaga."""
    out = dest / "docs"
    copied = skipped = failed = 0
    total = 0
    for root, dirs, files in os.walk(docs):
        rel = Path(root).relative_to(docs)
        (out / rel).mkdir(parents=True, exist_ok=True)
        for name in files:
            s, d = Path(root) / name, out / rel / name
            try:
                st = s.stat()
                if d.exists() and d.stat().st_size == st.st_size and \
                        int(d.stat().st_mtime) >= int(st.st_mtime):
                    skipped += 1
                else:
                    shutil.copy2(s, d)
                    copied += 1
                    total += st.st_size
            except OSError as e:
                failed += 1
                log(f"  AVISO: não copiou {s}: {e}")
    log(f"Documentos (incremental): {copied} copiados ({total/1048576:.1f} MB), "
        f"{skipped} já atualizados, {failed} com erro")
    if failed:
        raise RuntimeError(f"{failed} arquivo(s) de documentos não foram copiados")


def zip_docs(docs: Path, dest: Path, stamp: str, log: Log) -> None:
    out = dest / f"docs_{stamp}.zip"
    n = 0
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, allowZip64=True) as z:
        for root, _dirs, files in os.walk(docs):
            for name in files:
                p = Path(root) / name
                z.write(p, p.relative_to(docs))
                n += 1
    log(f"Documentos (zip): {out.name} com {n} arquivos ({out.stat().st_size/1048576:.1f} MB)")


def retention(dest: Path, keep_days: int, log: Log) -> None:
    if keep_days <= 0:
        return
    limit = time.time() - keep_days * 86400
    removed = 0
    for pattern in ("portal_*.db.gz", "docs_*.zip", "env_*.bak"):
        for f in dest.glob(pattern):
            if f.stat().st_mtime < limit:
                f.unlink()
                removed += 1
    log(f"Retenção: {removed} arquivo(s) com mais de {keep_days} dias removido(s)")


def main() -> int:
    ap = argparse.ArgumentParser(description="Backup do PortalClienteSST")
    ap.add_argument("--dest", required=True, help="pasta de destino (de preferência em outro disco/máquina)")
    ap.add_argument("--base", default=str(Path(__file__).resolve().parent),
                    help="pasta do projeto (padrão: onde este script está)")
    ap.add_argument("--keep-days", type=int, default=30, help="retenção em dias (0 = não apagar)")
    ap.add_argument("--docs", choices=["sync", "zip"], default="sync",
                    help="sync = cópia incremental (padrão); zip = arquivo .zip datado")
    ap.add_argument("--no-docs", action="store_true", help="não copiar a pasta docs")
    ap.add_argument("--env", action="store_true", help="incluir cópia do .env (contém segredo)")
    a = ap.parse_args()

    base, dest = Path(a.base).resolve(), Path(a.dest).resolve()
    env = load_env(base)
    db = resolve(base, env.get("DB_PATH", ""), "data/portal.db")
    docs = resolve(base, env.get("DOCS_DIR", ""), "docs").resolve()

    # valida ANTES de criar qualquer pasta/arquivo
    if dest == docs or docs in dest.parents:
        print("ERRO: o destino não pode ficar dentro da pasta docs (ela é publicada no portal).")
        return 1

    dest.mkdir(parents=True, exist_ok=True)
    log = Log(dest / "backup.log")
    stamp = datetime.now().strftime("%Y-%m-%d_%H%M")

    log(f"=== Backup iniciado | projeto={base} | destino={dest}")
    try:
        backup_db(db, dest, stamp, log)
        if not a.no_docs:
            if not docs.exists():
                raise FileNotFoundError(f"Pasta de documentos não encontrada: {docs}")
            (zip_docs(docs, dest, stamp, log) if a.docs == "zip" else sync_docs(docs, dest, log))
        if a.env:
            shutil.copy2(base / ".env", dest / f"env_{stamp}.bak")
            log("AVISO: .env copiado; proteja o destino (contém SECRET_KEY).")
        retention(dest, a.keep_days, log)
    except Exception as e:  # noqa: BLE001
        log(f"FALHA: {type(e).__name__}: {e}")
        return 1
    log("=== Backup concluído com sucesso")
    return 0


if __name__ == "__main__":
    sys.exit(main())
