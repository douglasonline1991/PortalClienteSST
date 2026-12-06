# Portal de Documentação e Backups

Flask (Python) + SQLite + HTML/CSS/JS. Acesso por login, somente leitura e download,
com auditoria de login, visualização e download. Painel de logs para administradores.

## Requisitos
Python 3.10+ (Windows ou Linux).

## Instalação (5 minutos)

```bash
python -m venv venv
# Windows:  venv\Scripts\activate        Linux/macOS:  source venv/bin/activate
pip install -r requirements.txt

python first_run.py        # gera .env (SECRET_KEY) e cria o banco
python create_user.py      # crie seu usuário (responda "s" em Admin para ver os logs)
python run.py              # http://127.0.0.1:8000
```

Coloque seus arquivos em `docs/` (subpastas são suportadas).

## Logo da empresa
Coloque o arquivo em `static/` com o nome `logo.svg`, `logo.png`, `logo.webp` ou `logo.jpg`.
Ele aparece no cabeçalho, na tela de login e como ícone da aba. Sem arquivo, o portal usa o nome em texto.
- Tema escuro (opcional): `static/logo-dark.png` (ou .svg etc.) é usado quando o navegador está em modo escuro.
- Nome exibido (título da aba / texto alternativo): `COMPANY_NAME=Minha Empresa` no `.env`.
- Ao trocar o arquivo não é preciso reiniciar o serviço (o navegador recarrega sozinho).

## Download de pastas (.zip)
Na listagem há o botão **⬇ Baixar esta pasta (.zip)** (pasta atual, incluindo subpastas) e o
link **Baixar .zip** em cada subpasta. Na raiz, o arquivo gerado se chama `docs.zip`.
- Itens ocultos (iniciados por ponto) e links simbólicos para fora de `docs/` não entram no zip.
- Limite padrão de 1 GB por zip; ajuste com `MAX_ZIP_MB` no `.env` (ex.: `MAX_ZIP_MB=2048`).
- Máximo de 10 zips por minuto por IP. O zip é gerado em arquivo temporário (não consome RAM).
- Cada download é auditado com o evento `download_zip` (caminho da pasta).

## Teste automatizado
```bash
python tests_smoke.py
```

## Gerenciar usuários
```bash
python create_user.py --list
python create_user.py --reset NOME      # nova senha
python create_user.py --disable NOME    # desativa sem apagar histórico
python create_user.py --enable NOME
```

## Produção
1. Edite `.env`: `HTTPS=1`, `TRUST_PROXY=1`, `HOST=127.0.0.1`.
2. Instale o **Caddy** e use `deploy/Caddyfile` (HTTPS automático e gratuito).
3. Rode `python run.py` como serviço: `deploy/portal.service` (systemd) ou **NSSM** (Windows).
4. Libere no firewall somente 80/443. A porta 8000 fica só no localhost.
5. Restrinja o `.env` (`chmod 600 .env`).

> `TRUST_PROXY=1` só deve ser usado atrás do proxy; sem ele, o cabeçalho
> X-Forwarded-For poderia ser forjado e burlaria o limite de tentativas de login.

## Logs
Painel: menu **Logs** (somente admin), com filtros por usuário, evento, arquivo e data,
paginação e exportação CSV. Horários em UTC. Eventos: `login_ok`, `login_fail`,
`logout`, `view`, `download`, `download_zip`, `export_logs`.

Consulta direta:
```sql
SELECT ts, username, file_path, ip FROM audit_log WHERE event='download' ORDER BY ts DESC;
```

## Backup
`deploy/backup.sh` (cron) copia o banco de forma consistente e compacta `docs/`.
No Windows, use `robocopy` + `sqlite3 data\portal.db ".backup backups\portal.db"`.

## Segurança implementada
- Hash scrypt; tempo de resposta igual para usuário inexistente
- CSRF (Flask-WTF), limite de 5 logins/min por IP, sessão de 8 h
- Cookies HttpOnly/SameSite/Secure; cabeçalhos de segurança; `Cache-Control: no-store`
- Proteção contra path traversal e ocultação de arquivos iniciados por ponto
- `docs/` fora de `static/`: todo acesso passa por login e é registrado
- Sem cadastro público, sem upload; CSV protegido contra formula injection

## Limitações conhecidas
- Limitador de tentativas em memória (reinicia com o serviço; ok para 1 processo).
- "Somente leitura" impede edição/exclusão, mas quem visualiza pode salvar o arquivo.
- Sem 2FA nem bloqueio de conta após N falhas (próximos passos naturais).
