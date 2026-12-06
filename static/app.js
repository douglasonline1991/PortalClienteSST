/* Portal de Documentação — comportamento da interface.
 * Melhoria progressiva: sem JavaScript, todos os links e formulários continuam funcionando
 * (carregamento normal de página). Com JavaScript, a navegação troca só o conteúdo. */
(() => {
  'use strict';

  const $ = (s, r = document) => r.querySelector(s);
  const $$ = (s, r = document) => Array.from(r.querySelectorAll(s));
  const root = document.documentElement;
  const reduzMov = () => matchMedia('(prefers-reduced-motion: reduce)').matches;
  const guarda = {
    get(k, d) { try { const v = localStorage.getItem(k); return v === null ? d : v; } catch { return d; } },
    set(k, v) { try { localStorage.setItem(k, v); } catch { /* armazenamento bloqueado */ } },
  };
  const norm = s => s.normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase();
  const plural = (n, um, varios) => `${n} ${n === 1 ? um : varios}`;

  /* ---------- Avisos (toast e leitor de tela) ---------- */
  function toast(msg, ms = 3200) {
    const caixa = $('#toasts'); if (!caixa) return;
    const t = document.createElement('div');
    t.className = 'toast'; t.textContent = msg;
    caixa.appendChild(t);
    setTimeout(() => t.remove(), ms);
  }
  const anunciar = msg => { const a = $('#anuncio'); if (a) a.textContent = msg; };

  /* ---------- Tema ---------- */
  function aplicarTema(t, salvar = true) {
    if (t === 'light' || t === 'dark') root.setAttribute('data-theme', t); else root.removeAttribute('data-theme');
    if (salvar) guarda.set('tema', t);
    $$('[data-tema]').forEach(b => b.setAttribute('aria-pressed', String(b.dataset.tema === t)));
  }

  /* ---------- CSRF (token do botão Sair expira; renovamos junto da navegação) ---------- */
  let csrfEm = Date.now();
  function atualizarCsrf(doc) {
    const novo = $('#form-sair input[name=csrf_token]', doc);
    const atual = $('#form-sair input[name=csrf_token]');
    if (novo && atual && novo.value) { atual.value = novo.value; csrfEm = Date.now(); }
  }
  async function renovarCsrf() {
    if (Date.now() - csrfEm < 20 * 60e3) return;
    try {
      const r = await fetch(location.href, { credentials: 'same-origin', headers: { 'X-Requested-With': 'fetch' } });
      if (r.ok) atualizarCsrf(new DOMParser().parseFromString(await r.text(), 'text/html'));
    } catch { /* sem rede: mantém o token atual */ }
  }

  /* ---------- Menu do usuário ---------- */
  function iniciarMenuUsuario() {
    const btn = $('#btn-usuario'), pop = $('#menu-usuario');
    if (!btn || !pop) return;
    const fechar = (foco) => { pop.hidden = true; btn.setAttribute('aria-expanded', 'false'); if (foco) btn.focus(); };
    const abrir = () => {
      pop.hidden = false; btn.setAttribute('aria-expanded', 'true');
      renovarCsrf();
      const primeiro = $('[data-tema][aria-pressed="true"]', pop) || $('button', pop);
      if (primeiro) primeiro.focus();
    };
    btn.addEventListener('click', () => (pop.hidden ? abrir() : fechar(false)));
    document.addEventListener('click', e => { if (!pop.hidden && !pop.contains(e.target) && !btn.contains(e.target)) fechar(false); });
    document.addEventListener('keydown', e => { if (e.key === 'Escape' && !pop.hidden) { e.preventDefault(); fechar(true); } });
    pop.addEventListener('focusout', e => {
      if (e.relatedTarget && !pop.contains(e.relatedTarget) && e.relatedTarget !== btn) fechar(false);
    });
    $$('[data-tema]', pop).forEach(b => b.addEventListener('click', () => aplicarTema(b.dataset.tema)));
    // evita duplo clique em "Sair"
    $('#form-sair')?.addEventListener('submit', () => { $('.pop-sair')?.setAttribute('disabled', ''); });
  }

  /* ---------- Barra de progresso ---------- */
  const barra = $('#progresso');
  let tAtraso = 0, tAvanco = 0, valor = 0;
  function progressoIniciar() {
    clearTimeout(tAtraso);
    // só aparece se a resposta demorar (evita piscar em navegação rápida)
    tAtraso = setTimeout(() => {
      if (!barra) return;
      valor = .2; barra.style.opacity = 1; barra.style.transform = `scaleX(${valor})`;
      clearInterval(tAvanco);
      tAvanco = setInterval(() => { valor += (0.9 - valor) * .12; barra.style.transform = `scaleX(${valor})`; }, 180);
    }, 130);
  }
  function progressoFim() {
    clearTimeout(tAtraso); clearInterval(tAvanco);
    if (!barra || barra.style.opacity !== '1') return;
    barra.style.transform = 'scaleX(1)';
    setTimeout(() => { barra.style.opacity = 0; setTimeout(() => { barra.style.transform = 'scaleX(0)'; }, 220); }, 160);
  }

  /* ---------- Navegação sem recarregar a página ---------- */
  const cachePag = new Map();           // href -> { t, html, final, ok }
  const TTL = 20000;
  let ctrl = null, navId = 0;
  let orcamento = { n: 0, t: Date.now() }; // limita pré-carregamentos (não gastar o limite de requisições)
  const urlAbs = h => new URL(h, location.href);

  async function buscar(url, { usarCache = true, sinal } = {}) {
    const c = cachePag.get(url.href);
    if (usarCache && c && Date.now() - c.t < TTL) return c;
    const r = await fetch(url.href, { credentials: 'same-origin', headers: { 'X-Requested-With': 'fetch' }, signal: sinal });
    const resp = { t: Date.now(), html: await r.text(), ok: r.ok, final: new URL(r.url) };
    if (r.ok) {
      cachePag.set(url.href, resp);
      if (cachePag.size > 24) cachePag.delete(cachePag.keys().next().value);
    }
    return resp;
  }

  function marcarMenu() {
    const ativo = $('#conteudo')?.dataset.ativo || '';
    $$('.menu a').forEach(a => {
      if (a.dataset.menu === ativo) a.setAttribute('aria-current', 'page'); else a.removeAttribute('aria-current');
    });
  }

  function trocar(doc, novo, finalUrl, op) {
    const atual = $('#conteudo');
    if (op.empurrar !== false) {
      history.replaceState({ y: window.scrollY }, '');
      history.pushState({ y: 0 }, '', finalUrl.pathname + finalUrl.search + finalUrl.hash);
    }
    document.title = doc.title;
    atual.innerHTML = novo.innerHTML;
    atual.dataset.ativo = novo.dataset.ativo || '';
    marcarMenu();
    atualizarCsrf(doc);
    window.scrollTo(0, op.y || 0);
    if (!reduzMov()) { atual.classList.remove('entra'); void atual.offsetWidth; atual.classList.add('entra'); }
    iniciarPagina();
    anunciar(doc.title.replace(/ · .*$/, ''));
    atual.focus({ preventScroll: true });
  }

  async function navegar(href, op = {}) {
    const url = urlAbs(href);
    const id = ++navId;
    if (ctrl) ctrl.abort();
    ctrl = new AbortController();
    progressoIniciar();
    try {
      const resp = await buscar(url, { usarCache: op.usarCache !== false, sinal: ctrl.signal });
      if (id !== navId) return;
      const doc = new DOMParser().parseFromString(resp.html, 'text/html');
      const novo = doc.getElementById('conteudo');
      const caiuNoLogin = resp.final.pathname.endsWith('/login') && !url.pathname.endsWith('/login');
      if (!resp.ok || !novo || caiuNoLogin || resp.final.origin !== location.origin) {
        location.assign(url.href);   // sessão expirada, erro ou página diferente: carregamento normal
        return;
      }
      trocar(doc, novo, resp.final, op);
    } catch (e) {
      if (e.name === 'AbortError') return;
      location.assign(url.href);
    } finally {
      if (id === navId) progressoFim();
    }
  }

  function iniciarNavegacao() {
    if (!window.fetch || !window.DOMParser || !history.pushState) return;   // navegador antigo: fica no modo normal
    history.scrollRestoration = 'manual';
    history.replaceState({ y: (history.state && history.state.y) || 0 }, '');
    if (history.state && history.state.y) window.scrollTo(0, history.state.y);
    addEventListener('pagehide', () => history.replaceState({ y: window.scrollY }, ''));

    document.addEventListener('click', e => {
      if (e.defaultPrevented || e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
      const a = e.target.closest('a[data-nav]');
      if (!a || a.target === '_blank') return;
      const u = urlAbs(a.href);
      if (u.origin !== location.origin) return;
      e.preventDefault();
      navegar(u.href);
    });

    document.addEventListener('submit', e => {
      const f = e.target;
      if (!(f instanceof HTMLFormElement) || !f.matches('form[data-nav]') || (f.method || '').toLowerCase() !== 'get') return;
      e.preventDefault();
      const dados = new URLSearchParams();
      new FormData(f).forEach((v, k) => { if (typeof v === 'string' && v.trim() !== '') dados.append(k, v.trim()); });
      const u = urlAbs(f.getAttribute('action') || location.pathname);
      u.search = dados.toString();
      navegar(u.href, { usarCache: false });
    });

    addEventListener('popstate', e => navegar(location.href, { empurrar: false, y: (e.state && e.state.y) || 0, usarCache: false }));

    // pré-carrega a página ao passar o mouse / tocar / focar (com limite)
    let tHover = 0;
    const prefetch = a => {
      const u = urlAbs(a.href);
      if (u.origin !== location.origin) return;
      const c = cachePag.get(u.href);
      if (c && Date.now() - c.t < TTL) return;
      const agora = Date.now();
      if (agora - orcamento.t > 300000) orcamento = { n: 0, t: agora };
      if (orcamento.n >= 20) return;
      orcamento.n++;
      buscar(u).catch(() => {});
    };
    document.addEventListener('pointerover', e => {
      const a = e.target.closest && e.target.closest('a[data-nav]'); if (!a) return;
      clearTimeout(tHover); tHover = setTimeout(() => prefetch(a), 150);
    }, { passive: true });
    document.addEventListener('pointerout', () => clearTimeout(tHover), { passive: true });
    document.addEventListener('touchstart', e => {
      const a = e.target.closest && e.target.closest('a[data-nav]'); if (a) prefetch(a);
    }, { passive: true });
  }

  /* ---------- Downloads: confirmação visual ---------- */
  function iniciarDownloads() {
    document.addEventListener('click', e => {
      const a = e.target.closest && e.target.closest('a[data-download]');
      if (!a || e.defaultPrevented) return;
      const tipo = a.dataset.download;
      toast(tipo === 'zip' ? 'Preparando o .zip… o download começa em instantes.' : 'Download iniciado.');
    });
    document.addEventListener('click', e => {
      const f = e.target.closest && e.target.closest('.aviso .fechar');
      if (f) f.closest('.aviso').remove();
    });
  }

  /* ---------- Página de documentos ---------- */
  function iniciarIndice() {
    const lista = $('#itens'); if (!lista) return;
    const filtro = $('#filtro'), limpar = $('#limpar'), resumo = $('#resumo');
    const semRes = $('#sem-resultado'), termo = $('#termo');
    const trilha = $('.trilha'); if (trilha) trilha.scrollLeft = trilha.scrollWidth;   // mostra sempre a pasta atual
    const itens = $$('.item', lista);
    const nPastas = itens.filter(i => i.dataset.tipo === 'pasta').length;
    const nArq = itens.length - nPastas;
    const textoTotal = () => `${plural(nPastas, 'pasta', 'pastas')} · ${plural(nArq, 'arquivo', 'arquivos')}${resumo.dataset.extra || ''}`;

    const bytes = txt => {
      const m = /([\d.,]+)\s*(B|KB|MB|GB)/i.exec(txt || '');
      return m ? parseFloat(m[1].replace(',', '.')) * ({ B: 1, KB: 1024, MB: 1048576, GB: 1073741824 })[m[2].toUpperCase()] : 0;
    };
    itens.forEach(i => {   // bytes exatos enviados pelo servidor (pastas e arquivos); senão, lê o texto do tamanho
      const b = parseFloat(i.dataset.bytes);
      i._tam = Number.isFinite(b) ? b : (i.dataset.tipo === 'arquivo' ? bytes(i.dataset.tam) : 0);
    });

    // --- ordenação (lembrada entre pastas) ---
    const [colSalva, dirSalva] = guarda.get('ordem', 'nome:1').split(':');
    const estado = { col: colSalva === 'tam' ? 'tam' : 'nome', dir: dirSalva === '-1' ? -1 : 1 };
    const ordenar = () => {
      const { col, dir } = estado;
      const cmpNome = (a, b) => a.dataset.nome.localeCompare(b.dataset.nome, 'pt-BR', { numeric: true, sensitivity: 'base' });
      [...itens].sort((a, b) => {
        if (a.dataset.tipo !== b.dataset.tipo) return a.dataset.tipo === 'pasta' ? -1 : 1;   // pastas primeiro
        if (col === 'tam' && a._tam !== b._tam) return (a._tam - b._tam) * dir;   // vale para pastas e arquivos
        return cmpNome(a, b) * (col === 'nome' ? dir : 1);
      }).forEach(i => lista.appendChild(i));
      $$('.cab [data-ordem]').forEach(b => {
        const rot = b.dataset.ordem === 'nome' ? 'nome' : 'tamanho';
        if (b.dataset.ordem === col) {
          b.dataset.dir = dir === 1 ? 'asc' : 'desc';
          b.setAttribute('aria-label', `Ordenar por ${rot}: ${dir === 1 ? 'crescente' : 'decrescente'}. Ativar para inverter`);
        } else { delete b.dataset.dir; b.setAttribute('aria-label', `Ordenar por ${rot}`); }
      });
    };
    $$('.cab [data-ordem]').forEach(b => b.addEventListener('click', () => {
      if (estado.col === b.dataset.ordem) estado.dir *= -1; else { estado.col = b.dataset.ordem; estado.dir = 1; }
      guarda.set('ordem', `${estado.col}:${estado.dir}`);
      ordenar();
    }));
    ordenar();

    // --- filtro (ignora acentos e maiúsculas) ---
    const filtrar = () => {
      const bruto = filtro.value.trim(), q = norm(bruto);
      let vis = 0;
      itens.forEach(i => { const ok = !q || norm(i.dataset.nome).includes(q); i.hidden = !ok; if (ok) vis++; });
      limpar.hidden = !bruto;
      resumo.textContent = q ? `${vis} de ${plural(itens.length, 'item', 'itens')}` : textoTotal();
      semRes.hidden = !(q && vis === 0);
      if (q && vis === 0) termo.textContent = bruto;
    };
    const limparFiltro = () => { filtro.value = ''; filtrar(); filtro.focus(); };
    filtro.addEventListener('input', filtrar);
    limpar.addEventListener('click', limparFiltro);
    $('#limpar2')?.addEventListener('click', limparFiltro);

    // --- tamanhos calculados em segundo plano: a tela se atualiza quando ficam prontos ---
    const painel = $('.painel[data-pasta]');
    const urlTam = painel && painel.dataset.urlTamanhos;
    const pendentes = () => $$('[data-pend]', painel || document);
    if (urlTam && pendentes().length) {
      const desabilitar = (el, msg, rotulo) => {
        el.removeAttribute('href'); el.removeAttribute('data-download');
        el.classList.add('off'); el.setAttribute('role', 'link'); el.setAttribute('aria-disabled', 'true');
        el.title = msg; if (rotulo) el.setAttribute('aria-label', rotulo);
      };
      const aplicarLinha = (li, d) => {
        if (!d || d.pending) return;
        li.removeAttribute('data-pend');
        const tam = $('.tam', li);
        tam.textContent = d.known ? d.size : '—';
        if (d.known) tam.title = `${plural(d.count, 'arquivo', 'arquivos')} no total`;
        li.dataset.bytes = String(d.bytes || 0); li._tam = d.bytes || 0;
        const z = $('a[data-download=zip], .ib.off', li);
        if (!z || !d.known) return;
        if (!d.count) z.remove();
        else if (!d.zip_ok) desabilitar(z, d.zip_msg, `Baixar a pasta ${li.querySelector('.rot').textContent} como .zip (indisponível: ${d.zip_msg})`);
        else z.title = `Baixar pasta como .zip (${plural(d.count, 'arquivo', 'arquivos')}, ${d.size})`;
      };
      const aplicarAtual = c => {
        if (!c || c.pending) return;
        resumo.removeAttribute('data-pend');
        resumo.dataset.extra = c.known && c.count ? ` · ${c.size} no total` : '';
        const b = $('.barra > .btn');
        if (!b || !c.known) return;
        if (!c.count) { b.remove(); return; }
        let t = $('.btn-tam', b);
        if (!t) { t = document.createElement('small'); t.className = 'rot-btn btn-tam'; b.appendChild(t); }
        t.textContent = c.size;
        if (!c.zip_ok) desabilitar(b, c.zip_msg, null);
        else b.title = `Baixar ${plural(c.count, 'arquivo', 'arquivos')} (${c.size}) em um .zip`;
      };
      let tentativas = 0;
      const rodar = async () => {
        if (!document.contains(lista) || tentativas++ > 90) return;   // saiu da página ou desistiu
        try {
          const r = await fetch(`${urlTam}?p=${encodeURIComponent(painel.dataset.pasta)}`,
                                { credentials: 'same-origin', headers: { 'X-Requested-With': 'fetch' } });
          if (r.ok) {
            const j = await r.json();
            itens.forEach(li => { if (li.dataset.rel in j.dirs) aplicarLinha(li, j.dirs[li.dataset.rel]); });
            aplicarAtual(j.current);
            ordenar(); filtrar();
            if (!j.pending) return;
          }
        } catch { /* sem rede: tenta de novo */ }
        setTimeout(rodar, Math.min(3000 + tentativas * 500, 10000));
      };
      setTimeout(rodar, 2500);
    }
  }

  // Teclado (registrado uma vez): "/" foca o filtro; setas percorrem a lista; Esc limpa o filtro.
  function iniciarTeclado() {
    const visiveis = () => $$('#itens .item:not([hidden]) .nome');
    document.addEventListener('keydown', e => {
      const filtro = $('#filtro'); if (!filtro) return;
      const alvo = e.target, digitando = alvo.matches && alvo.matches('input, textarea, select');
      if (e.key === '/' && !digitando && !e.ctrlKey && !e.metaKey && !e.altKey) { e.preventDefault(); filtro.focus(); filtro.select(); return; }
      if (alvo === filtro) {
        if (e.key === 'Escape') { if (filtro.value) { filtro.value = ''; filtro.dispatchEvent(new Event('input')); } else filtro.blur(); }
        else if (e.key === 'ArrowDown') { const v = visiveis(); if (v[0]) { e.preventDefault(); v[0].focus(); } }
        return;
      }
      if ((e.key === 'ArrowDown' || e.key === 'ArrowUp') && alvo.matches && alvo.matches('#itens .nome')) {
        const v = visiveis(), i = v.indexOf(alvo);
        e.preventDefault();
        if (e.key === 'ArrowDown') (v[i + 1] || v[i]).focus();
        else if (i > 0) v[i - 1].focus(); else filtro.focus();
      }
    });
  }

  /* ---------- Página de logs ---------- */
  function iniciarLogs() {
    const form = $('#form-filtros'); if (!form) return;
    const det = $('.filtros-det', form);   // no celular os filtros começam recolhidos (se não houver filtro ativo)
    if (det && matchMedia('(max-width: 640px)').matches && form.dataset.filtrado !== '1') det.open = false;
    $$('select, input[type=date]', form).forEach(el => el.addEventListener('change', () => form.requestSubmit()));

    $$('[data-faixa]', form).forEach(b => b.addEventListener('click', () => {
      const iso = d => d.toISOString().slice(0, 10);            // datas em UTC, como no servidor
      const hoje = new Date(), dias = parseInt(b.dataset.faixa, 10);
      form.elements.date_from.value = iso(new Date(hoje.getTime() - dias * 864e5));
      form.elements.date_to.value = iso(hoje);
      form.requestSubmit();
    }));

    const btn = $('#alterna-fuso');
    const fmt = d => d.toLocaleString('pt-BR', { day: '2-digit', month: '2-digit', year: 'numeric',
                                                  hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false });
    const desenhar = () => {
      const local = guarda.get('fuso', 'utc') === 'local';
      $$('time[data-utc]').forEach(t => {
        const d = new Date(t.dataset.utc.replace(' ', 'T') + 'Z');
        if (isNaN(d)) return;
        t.textContent = local ? fmt(d) : t.dataset.utc;
        t.title = local ? `UTC: ${t.dataset.utc}` : `Neste computador: ${fmt(d)}`;
      });
      const rot = $('#rotulo-hora'); if (rot) rot.textContent = local ? 'Data/hora (local)' : 'Data/hora (UTC)';
      const txt = $('#fuso-rot'); if (txt) txt.textContent = local ? 'Horário: local' : 'Horário: UTC';
      if (btn) btn.setAttribute('aria-pressed', String(local));
    };
    btn?.addEventListener('click', () => { guarda.set('fuso', guarda.get('fuso', 'utc') === 'local' ? 'utc' : 'local'); desenhar(); });
    desenhar();
  }

  /* ---------- Login ---------- */
  function iniciarLogin() {
    const form = $('#form-login'); if (!form) return;
    const senha = $('#senha'), ver = $('#ver-senha'), caps = $('#aviso-caps'), entrar = $('#btn-entrar');
    ver?.addEventListener('click', () => {
      const mostrar = senha.type === 'password';
      senha.type = mostrar ? 'text' : 'password';
      ver.setAttribute('aria-pressed', String(mostrar));
      ver.setAttribute('aria-label', mostrar ? 'Ocultar senha' : 'Mostrar senha');
      ver.title = mostrar ? 'Ocultar senha' : 'Mostrar senha';
      ver.querySelector('use').setAttribute('href', mostrar ? '#i-eyeoff' : '#i-eye');
    });
    senha?.addEventListener('keyup', e => { if (e.getModifierState) caps.hidden = !e.getModifierState('CapsLock'); });
    senha?.addEventListener('blur', () => { caps.hidden = true; });
    form.addEventListener('submit', () => {          // evita enviar 2x (o login tem limite de tentativas por minuto)
      if (!form.checkValidity()) return;
      entrar.disabled = true; entrar.textContent = 'Entrando…';
    });
    addEventListener('pageshow', e => { if (e.persisted) { entrar.disabled = false; entrar.textContent = 'Entrar'; } });
  }

  function iniciarContaEEnvios() {
    $$('.ver-senha').forEach(ver => {
      const campo = ver.closest('.campo-senha')?.querySelector('input');
      if (!campo) return;
      ver.addEventListener('click', () => {
        const mostrar = campo.type === 'password';
        campo.type = mostrar ? 'text' : 'password';
        ver.setAttribute('aria-pressed', String(mostrar));
        ver.setAttribute('aria-label', mostrar ? 'Ocultar senha' : 'Mostrar senha');
        ver.title = mostrar ? 'Ocultar senha' : 'Mostrar senha';
        ver.querySelector('use')?.setAttribute('href', mostrar ? '#i-eyeoff' : '#i-eye');
      });
    });
    const caps = $('#aviso-caps');
    if (caps && $('#form-senha')) {
      $$('#form-senha input[type=password]').forEach(el => {
        el.addEventListener('keyup', e => { if (e.getModifierState) caps.hidden = !e.getModifierState('CapsLock'); });
        el.addEventListener('blur', () => { caps.hidden = true; });
      });
    }
    const fUp = $('#form-upload'), btnUp = $('#btn-enviar');
    fUp?.addEventListener('submit', () => {
      if (!fUp.checkValidity() || !btnUp) return;
      btnUp.disabled = true; const s = $('span', btnUp); if (s) s.textContent = 'Enviando…';
    });
  }

  function iniciarPagina() { iniciarIndice(); iniciarLogs(); iniciarLogin(); iniciarContaEEnvios(); }

  /* ---------- Partida ---------- */
  const t = guarda.get('tema', 'auto');
  aplicarTema(t === 'light' || t === 'dark' ? t : 'auto', false);
  iniciarMenuUsuario();
  iniciarNavegacao();
  iniciarDownloads();
  iniciarTeclado();
  iniciarPagina();
})();
