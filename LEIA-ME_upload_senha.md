# PortalClienteSST — Upload Individual e Troca de Senha (Windows 11 + NSSM)

Este pacote acrescenta ao **PortalClienteSST**:

1. **Upload individual de `.pdf` e `.zip` (`upload_tools.py`):**
   - Pasta separada da árvore `docs\` (`UPLOAD_DIR`, padrão `D:\PortalClienteSST\uploads`).
   - Subpasta exclusiva por usuário (`uploads\<usuario>\`) — usuários não enxergam nem acessam arquivos uns dos outros.
   - Validação de extensão (`.pdf`, `.zip`), *magic bytes* (`%PDF-` e `PK`), nome sanitizado com prefixo de data/hora, limite configurável (`UPLOAD_MAX_MB`, padrão `100` MB) e auditoria (`upload`, `upload_view`, `upload_download`).
2. **Troca de senha pelo próprio usuário (`account_tools.py`):**
   - Rota `/conta/senha` acessível pelo menu do usuário (**Alterar senha**).
   - Exige senha atual, mínimo de 10 caracteres e confirmação; grava no mesmo banco SQLite (`data\portal.db`) com `scrypt`.
   - Mantém `python create_user.py --reset NOME` 100% funcional para casos de esquecimento de senha.

---

## Arquivos incluídos neste pacote

- **Novos:** `upload_tools.py`, `account_tools.py`, `templates/uploads.html`, `templates/change_password.html`, `tests_upload_account.py`, `LEIA-ME_upload_senha.md`
- **Atualizados:** `app.py`, `templates/base.html`, `templates/_icons.html`, `templates/admin_logs.html`, `static/style.css`, `static/app.js`

---

## Procedimento passo a passo (Windows 11 + NSSM)

### 1. Fazer backup antes de alterar

No PowerShell, dentro da pasta do projeto (`D:\PortalClienteSST`):

```powershell
cd D:\PortalClienteSST
.\venv\Scripts\python.exe backup_portal.py --dest E:\BackupsPortalSST --no-docs
```

Guarde também uma cópia dos arquivos atuais que serão substituídos (`app.py`, `templates\`, `static\`).

### 2. Parar o serviço NSSM

```powershell
nssm stop PortalSST
```

*(Substitua `PortalSST` pelo nome real do seu serviço no NSSM, se for diferente.)*

### 3. Copiar os arquivos do pacote por cima do projeto

Extraia `PortalSST_upload_senha.zip` para uma pasta temporária e copie os arquivos mantendo a estrutura de pastas sobre `D:\PortalClienteSST`:

- `upload_tools.py`, `account_tools.py`, `app.py`, `tests_upload_account.py` -> `D:\PortalClienteSST\`
- `templates\*` -> `D:\PortalClienteSST\templates\`
- `static\*` -> `D:\PortalClienteSST\static\`

> Este pacote **não** sobrescreve `.env`, `data\portal.db`, `create_user.py`, `run.py`, `folder_tools.py` nem `docs\`.

### 4. (Opcional) Configurar variáveis no `.env`

Se quiser personalizar o local da pasta de envios ou o tamanho máximo por arquivo, adicione ao `D:\PortalClienteSST\.env`:

```ini
UPLOAD_DIR=D:\PortalClienteSST\uploads
UPLOAD_MAX_MB=100
```

Se omitir, o portal cria automaticamente `D:\PortalClienteSST\uploads` e usa `100` MB como limite por arquivo.

### 5. Executar os testes automatizados

Com o `venv` ativado em `D:\PortalClienteSST`:

```powershell
.\venv\Scripts\python.exe tests_smoke.py
.\venv\Scripts\python.exe tests_folder_features.py
.\venv\Scripts\python.exe tests_upload_account.py
```

Todos os testes usam banco e pastas temporárias e devem finalizar com sucesso sem alterar seus dados reais.

### 6. Iniciar o serviço e validar no navegador

```powershell
nssm start PortalSST
nssm status PortalSST
```

Validações recomendadas após subir:

1. **Menu Envios:** faça login com dois usuários diferentes, envie um `.pdf` ou `.zip` no primeiro e confirme que o segundo usuário **não** vê o arquivo nem consegue baixá-lo pela URL direta.
2. **Troca de senha:** abra o menu do usuário (canto superior direito) -> **Alterar senha**, troque a senha e teste o novo login.
3. **Fallback administrativo:** confirme que `.\venv\Scripts\python.exe create_user.py --list` responde normalmente e que `--reset NOME` continua disponível caso alguém esqueça a senha.
4. **Logs:** entre como administrador em **Logs** e verifique os eventos `upload`, `upload_view`, `upload_download` e `password_change`.

### 7. Incluir a pasta `uploads` no backup (opcional)

Se quiser incluir os arquivos enviados pelos clientes no backup diário com `robocopy`:

```powershell
robocopy D:\PortalClienteSST\uploads E:\BackupsPortalSST\uploads /E /COPY:DAT /DCOPY:DAT /R:2 /W:5 /MT:8 /XJ /NP /NDL /LOG+:E:\BackupsPortalSST\robocopy_uploads.log
```
