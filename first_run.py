"""Primeira execução: gera .env com SECRET_KEY e cria o banco."""
import secrets
from pathlib import Path

env = Path(__file__).parent / ".env"
if env.exists():
    print(".env já existe - nada alterado.")
else:
    env.write_text(
        "# Configuração do portal (não versionar, não compartilhar)\n"
        f"SECRET_KEY={secrets.token_hex(32)}\n"
        "# 0 = teste local em http://  |  1 = produção com HTTPS\n"
        "HTTPS=0\n"
        "HOST=127.0.0.1\nPORT=8000\n"
        "# 1 quando estiver atrás do Caddy/Nginx; 0 se acessar direto\n"
        "TRUST_PROXY=0\n", encoding="utf-8")
    print(".env criado.")

import app  # noqa: F401  (cria data/portal.db)
print("Banco criado em data/portal.db")
print("Próximo passo: python create_user.py")
