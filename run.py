"""Servidor de produção (Waitress) - funciona em Windows e Linux."""
import os
from waitress import serve
import folder_tools
from app import app, DOCS

if __name__ == "__main__":
    host, port = os.environ.get("HOST", "127.0.0.1"), int(os.environ.get("PORT", "8000"))
    folder_tools.prewarm(DOCS)  # calcula os tamanhos das pastas em segundo plano (não atrasa a inicialização)
    print(f"Portal em http://{host}:{port}  (Ctrl+C para parar)")
    serve(app, host=host, port=port, threads=8)
