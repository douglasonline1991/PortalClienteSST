# PortalClienteSST: download por pasta, tamanho da pasta e logo da empresa

Este pacote **inclui toda a interface** (`templates/` e `static/`). Ele é a versão **corrigida** do pacote
de mesmo nome: o cálculo de tamanho agora roda em **segundo plano**, o que é necessário para volumes grandes
(centenas de GB). Não use pacotes anteriores junto com este.

## O que foi adicionado

| Recurso | Como aparece |
|---|---|
| **Download por pasta (.zip)** | Botão **Baixar pasta** no topo de cada pasta e botão **.zip** em cada linha de pasta. O arquivo é gerado aos poucos (streaming), sem arquivo temporário e sem carregar tudo na memória. |
| **Tamanho da pasta** | A coluna **Tamanho** mostra o total de cada subpasta. O resumo mostra o total da pasta aberta (por exemplo, "4 pastas · 0 arquivos · 100,6 MB no total") e o botão **Baixar pasta** mostra o tamanho do `.zip`. Pastas também ordenam por tamanho. Enquanto calcula, a tela mostra "calculando…" e **se atualiza sozinha**. |
| **Logo da empresa** | No cabeçalho, na tela de login e como ícone da aba. Aceita versão para o tema escuro. |
| Rotas auxiliares | `/folder-sizes` (a tela consulta os tamanhos) e `/healthz` (verificação de saúde). |

## Arquivos

```
folder_tools.py                 NOVO: tamanho, .zip, logo e rotas auxiliares
app.py                          alterado em 3 pontos (veja app_alteracoes.diff)
run.py                          alterado: inicia o cálculo de tamanhos em segundo plano
templates/  base, index, login, admin_logs, _icons
static/     style.css, app.js
tests_folder_features.py        NOVO: 74 verificações das funções novas
tests_smoke.py                  teste original, agora autossuficiente (cria seus próprios documentos)
app_alteracoes.diff             as mudanças do app.py, linha a linha
```

## Instalação (Windows, `D:\PortalClienteSST`)

1. **Backup**:
   ```powershell
   cd D:\PortalClienteSST
   Copy-Item app.py, run.py, templates, static -Destination ..\PortalSST_antes_pasta -Recurse
   ```
2. Copie para a raiz do projeto: `folder_tools.py`, `run.py`, as pastas `templates` e `static` e os testes.
3. **`app.py`**
   - **Se o seu `app.py` é o do ZIP original (sem alterações suas):** substitua-o pelo `app.py` do pacote.
   - **Se você alterou o `app.py` (por exemplo, já tem uma rota de ZIP):** aplique à mão apenas as 3 mudanças de
     `app_alteracoes.diff` (um `import`, a mudança em `index()` e a chamada `folder_tools.register(...)` antes de `init_db()`).
     Se a sua rota de ZIP se chama `download_folder`, **ela é mantida** (o módulo só liga os botões a ela, qualquer que
     seja o nome do parâmetro). Com outro nome de rota, as duas passam a existir; remova a antiga para evitar confusão.
4. **Reinicie o serviço** (os templates ficam em cache): `nssm restart PortalSST`.
5. **Teste** (opcional; não toca nos seus dados):
   ```powershell
   .\venv\Scripts\Activate.ps1
   python tests_folder_features.py
   python tests_smoke.py
   ```
6. **Valide pelo domínio**: abra uma pasta, confira tamanhos e botões, baixe uma pasta pequena e abra o `.zip`.

## Colocar o logo

Copie os arquivos para `D:\PortalClienteSST\static\` com **exatamente** estes nomes (extensão `.svg`, `.png`, `.webp`, `.jpg` ou `.jpeg`):

| Arquivo | Uso |
|---|---|
| `logo.svg` (ou `.png`) | Logo principal (cabeçalho e login). **Obrigatório** para o logo aparecer. |
| `logo-dark.svg` (ou `.png`) | Opcional. Versão para o tema escuro. |
| `favicon.ico` (ou `.png`/`.svg`) | Opcional. Ícone da aba. Sem ele, é usado o próprio logo. |

- **Sem o `logo-dark`:** no tema escuro o logo aparece sobre uma pequena "placa" branca, para não sumir se for escuro.
- **Tamanho:** o cabeçalho exibe o logo com 30 px de altura (54 px no login), largura automática (até 180 px no cabeçalho).
  Prefira **SVG** ou PNG com fundo transparente e pelo menos o dobro do tamanho (por exemplo, 120 px de altura).
- **Texto alternativo** (leitores de tela): defina `COMPANY_NAME=Nome da Empresa` no `.env`.
- Não precisa reiniciar o serviço para trocar o logo; basta recarregar a página. Para voltar ao ícone padrão, remova os `logo.*`.

## Configurações opcionais (`.env`)

| Variável | Padrão | Efeito |
|---|---|---|
| `ZIP_MAX_MB` | 2048 | Tamanho máximo de um `.zip` (em MB) |
| `ZIP_MAX_FILES` | 5000 | Máximo de arquivos em um `.zip` |
| `ZIP_CONCURRENT` | 2 | Quantos `.zip` podem ser gerados ao mesmo tempo |
| `COMPANY_NAME` | (vazio) | Texto alternativo do logo |
| `SIZE_ENABLED` | 1 | `0` desliga o cálculo de tamanho (a coluna mostra "—") |
| `SIZE_PREWARM` | 1 | `0` impede o cálculo de tamanhos ao iniciar o servidor |
| `SIZE_CACHE_MIN` | 60 | Minutos até um tamanho ser recalculado (o valor antigo continua exibido) |
| `SIZE_SCAN_MAX_MIN` | 120 | Tempo máximo de uma varredura; acima disso o tamanho vira parcial ("120 GB+") |

## Como funciona (e o que esperar)

- **O que entra no `.zip`:** exatamente o que o portal já mostra: itens com nome iniciado por ponto são ignorados,
  pastas que são atalhos (links simbólicos) não são seguidas e links para fora de `docs` não vazam. O tamanho exibido usa a
  mesma regra.
- **Limites:** acima de `ZIP_MAX_MB` ou `ZIP_MAX_FILES`, o botão aparece desabilitado com a explicação (e o acesso direto à
  rota volta à lista com um aviso). Pastas vazias não têm botão.
- **Proteções:** exige login; no máximo **10 downloads de pasta por hora por IP** (429 ao exceder); no máximo `ZIP_CONCURRENT`
  gerações simultâneas (as demais recebem aviso); a vaga é devolvida mesmo se o usuário cancelar o download.
- **Auditoria:** cada download de pasta gera **um** evento `download_folder` no painel de **Logs** (filtrável e no CSV).
- **Arquivos ilegíveis:** se algum arquivo não puder ser lido durante a geração, o `.zip` inclui um `_AVISOS.txt` listando quais.
- **Tamanho em segundo plano:** a tela nunca espera o cálculo. Uma varredura da raiz preenche o tamanho de **todas** as
  subpastas de uma vez; o resultado fica em cache por 60 minutos e, depois, o valor antigo continua sendo exibido enquanto o
  portal atualiza. Ao iniciar o servidor (`run.py`), o cálculo já começa sozinho.
- **Volumes grandes e disco lento:** a primeira varredura pode demorar bastante (por exemplo, pasta do Windows vista pelo
  Docker). A tela abre na hora e se atualiza quando os valores chegam.
- **Limite por IP:** com `TRUST_PROXY=0` atrás do Cloudflare, todos os usuários compartilham um IP; ative `TRUST_PROXY=1`
  (guia, seção 5) para o limite valer por pessoa. `/folder-sizes` e `/healthz` não contam nesse limite.

## O que foi testado

- **Servidor real (Waitress), pasta de 503 MB:** `.zip` gerado em 9,3 s, íntegro, e a memória do servidor subiu só ~27 MB
  (não cresce com o tamanho da pasta). Pasta com 3.000 arquivos: `.zip` em 0,2 s.
- 5 cancelamentos seguidos não esgotam as vagas; o 3º download simultâneo é recusado com aviso.
- **150 mil arquivos em 3.300 pastas:** varridos em 0,3 s em disco Linux local, com +1 MB de memória.
- 74 testes de backend e o teste original do projeto.
- Navegador (Chromium): botões, ordenação, atualização automática dos tamanhos com disco lento simulado, logo claro/escuro,
  celular de 320 a 600 px e auditoria de acessibilidade sem violações.

**Não testado:** Firefox/Safari, o seu servidor Windows, o desempenho do seu disco de ~700 GB e o Cloudflare. Um `.zip` grande
passa pelo Cloudflare em fluxo contínuo (sem tamanho prévio); valide um download grande pelo domínio antes de divulgar.

## Reverter

Pare o serviço, restaure `app.py`, `run.py`, `templates` e `static` do backup do passo 1, apague `folder_tools.py` e reinicie.
