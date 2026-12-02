// ==========================================
// HydroPrecision — utilitários de interface compartilhados
// (ícones, estrutura do app, toasts, diálogo, formatação, faixas de status)
// ==========================================

const ICONES_SVG = `
<svg xmlns="http://www.w3.org/2000/svg" width="0" height="0" style="position:absolute" aria-hidden="true" focusable="false"><defs>
<symbol id="i-folha" viewBox="0 0 24 24"><path d="M11 20A7 7 0 0 1 9.8 6.1C15.5 5 17 4.48 19 2c1 2 2 4.18 2 8 0 5.5-4.78 10-10 10Z"/><path d="M2 21c0-3 1.85-5.36 5.08-6C9.5 14.52 12 13 13 12"/></symbol>
<symbol id="i-gota" viewBox="0 0 24 24"><path d="M12 22a7 7 0 0 0 7-7c0-2-1-3.9-3-5.5s-3.5-4-4-6.5c-.5 2.5-2 4.9-4 6.5C6 11.1 5 13 5 15a7 7 0 0 0 7 7z"/></symbol>
<symbol id="i-termometro" viewBox="0 0 24 24"><path d="M14 4v10.54a4 4 0 1 1-4 0V4a2 2 0 0 1 4 0Z"/></symbol>
<symbol id="i-raio" viewBox="0 0 24 24"><path d="M13 2 3 14h9l-1 8 10-12h-9l1-8z"/></symbol>
<symbol id="i-ondas" viewBox="0 0 24 24"><path d="M2 6c.6.5 1.2 1 2.5 1C7 7 7 5 9.5 5c2.6 0 2.4 2 5 2 2.5 0 2.5-2 5-2 1.3 0 1.9.5 2.5 1"/><path d="M2 12c.6.5 1.2 1 2.5 1 2.5 0 2.5-2 5-2 2.6 0 2.4 2 5 2 2.5 0 2.5-2 5-2 1.3 0 1.9.5 2.5 1"/><path d="M2 18c.6.5 1.2 1 2.5 1 2.5 0 2.5-2 5-2 2.6 0 2.4 2 5 2 2.5 0 2.5-2 5-2 1.3 0 1.9.5 2.5 1"/></symbol>
<symbol id="i-ok" viewBox="0 0 24 24"><circle cx="12" cy="12" r="10"/><path d="m9 12 2 2 4-4"/></symbol>
<symbol id="i-alerta" viewBox="0 0 24 24"><path d="m21.73 18-8-14a2 2 0 0 0-3.48 0l-8 14A2 2 0 0 0 4 21h16a2 2 0 0 0 1.73-3Z"/><path d="M12 9v4"/><path d="M12 17h.01"/></symbol>
<symbol id="i-erro" viewBox="0 0 24 24"><circle cx="12" cy="12" r="10"/><path d="m15 9-6 6"/><path d="m9 9 6 6"/></symbol>
<symbol id="i-info" viewBox="0 0 24 24"><circle cx="12" cy="12" r="10"/><path d="M12 16v-4"/><path d="M12 8h.01"/></symbol>
<symbol id="i-painel" viewBox="0 0 24 24"><rect x="3" y="3" width="7" height="9" rx="1"/><rect x="14" y="3" width="7" height="5" rx="1"/><rect x="14" y="12" width="7" height="9" rx="1"/><rect x="3" y="16" width="7" height="5" rx="1"/></symbol>
<symbol id="i-ajustes" viewBox="0 0 24 24"><path d="M4 21v-7M4 10V3M12 21v-9M12 8V3M20 21v-5M20 12V3M2 14h4M10 8h4M18 16h4"/></symbol>
<symbol id="i-historico" viewBox="0 0 24 24"><path d="M3 12a9 9 0 1 0 9-9 9.75 9.75 0 0 0-6.74 2.74L3 8"/><path d="M3 3v5h5"/><path d="M12 7v5l4 2"/></symbol>
<symbol id="i-usuario" viewBox="0 0 24 24"><circle cx="12" cy="8" r="4"/><path d="M20 21a8 8 0 0 0-16 0"/></symbol>
<symbol id="i-usuarios" viewBox="0 0 24 24"><path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2"/><circle cx="9" cy="7" r="4"/><path d="M22 21v-2a4 4 0 0 0-3-3.87"/><path d="M16 3.13a4 4 0 0 1 0 7.75"/></symbol>
<symbol id="i-remover-usuario" viewBox="0 0 24 24"><path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2"/><circle cx="9" cy="7" r="4"/><path d="M22 11h-6"/></symbol>
<symbol id="i-sair" viewBox="0 0 24 24"><path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4"/><path d="m16 17 5-5-5-5"/><path d="M21 12H9"/></symbol>
<symbol id="i-seta-cima" viewBox="0 0 24 24"><path d="m5 12 7-7 7 7"/><path d="M12 19V5"/></symbol>
<symbol id="i-seta-baixo" viewBox="0 0 24 24"><path d="M12 5v14"/><path d="m19 12-7 7-7-7"/></symbol>
<symbol id="i-seta-direita" viewBox="0 0 24 24"><path d="M5 12h14"/><path d="m12 5 7 7-7 7"/></symbol>
<symbol id="i-bomba" viewBox="0 0 24 24"><path d="M21 12a9 9 0 1 1-3-6.7L21 8"/><path d="M21 3v5h-5"/></symbol>
<symbol id="i-valvula" viewBox="0 0 24 24"><circle cx="12" cy="12" r="3"/><path d="M3 12h6M15 12h6M12 3v6"/><path d="M8 3h8"/></symbol>
<symbol id="i-olho" viewBox="0 0 24 24"><path d="M2 12s3-7 10-7 10 7 10 7-3 7-10 7-10-7-10-7Z"/><circle cx="12" cy="12" r="3"/></symbol>
<symbol id="i-olho-fechado" viewBox="0 0 24 24"><path d="M9.88 9.88a3 3 0 1 0 4.24 4.24"/><path d="M10.73 5.08A10.43 10.43 0 0 1 12 5c7 0 10 7 10 7a13.16 13.16 0 0 1-1.67 2.68"/><path d="M6.61 6.61A13.53 13.53 0 0 0 2 12s3 7 10 7a9.74 9.74 0 0 0 5.39-1.61"/><path d="m2 2 20 20"/></symbol>
<symbol id="i-cadeado" viewBox="0 0 24 24"><rect x="3" y="11" width="18" height="11" rx="2"/><path d="M7 11V7a5 5 0 0 1 10 0v4"/></symbol>
<symbol id="i-copiar" viewBox="0 0 24 24"><rect x="8" y="8" width="14" height="14" rx="2"/><path d="M4 16c-1.1 0-2-.9-2-2V4c0-1.1.9-2 2-2h10c1.1 0 2 .9 2 2"/></symbol>
<symbol id="i-mais" viewBox="0 0 24 24"><path d="M12 5v14M5 12h14"/></symbol>
<symbol id="i-baixar" viewBox="0 0 24 24"><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><path d="m7 10 5 5 5-5"/><path d="M12 15V3"/></symbol>
<symbol id="i-atualizar" viewBox="0 0 24 24"><path d="M3 12a9 9 0 0 1 9-9 9.75 9.75 0 0 1 6.74 2.74L21 8"/><path d="M21 3v5h-5"/><path d="M21 12a9 9 0 0 1-9 9 9.75 9.75 0 0 1-6.74-2.74L3 16"/><path d="M8 16H3v5"/></symbol>
<symbol id="i-chip" viewBox="0 0 24 24"><rect x="4" y="4" width="16" height="16" rx="2"/><rect x="9" y="9" width="6" height="6"/><path d="M15 2v2M15 20v2M2 15h2M2 9h2M20 15h2M20 9h2M9 2v2M9 20v2"/></symbol>
<symbol id="i-chevron" viewBox="0 0 24 24"><path d="m6 9 6 6 6-6"/></symbol>
</defs></svg>`;

function icone(nome, classe = '') {
    return `<svg class="icon ${classe}" aria-hidden="true" focusable="false"><use href="#i-${nome}"/></svg>`;
}

function escaparHtml(texto) {
    return String(texto ?? '').replace(/[&<>"']/g, c => ({
        '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
    }[c]));
}

// ==========================================
// FORMATAÇÃO
// ==========================================
// O backend grava em UTC; se a data vier sem fuso (ex.: SQLite), assume UTC.
function lerDataApi(texto) {
    if (!texto) return null;
    const temFuso = /(Z|[+-]\d{2}:?\d{2})$/.test(texto);
    return new Date(temFuso ? texto : texto + 'Z');
}

function formatarNumero(valor, casas) {
    if (valor === null || valor === undefined || Number.isNaN(Number(valor))) return '—';
    return Number(valor).toLocaleString('pt-BR', { minimumFractionDigits: casas, maximumFractionDigits: casas });
}

function formatarDataHora(data) {
    if (!data) return '—';
    return data.toLocaleString('pt-BR', { day: '2-digit', month: '2-digit', year: 'numeric', hour: '2-digit', minute: '2-digit' });
}

function tempoDesde(data) {
    if (!data) return 'sem leituras';
    const segundos = Math.max(0, Math.round((Date.now() - data.getTime()) / 1000));
    if (segundos < 60) return `há ${segundos} s`;
    const minutos = Math.round(segundos / 60);
    if (minutos < 60) return `há ${minutos} min`;
    const horas = Math.round(minutos / 60);
    if (horas < 24) return `há ${horas} h`;
    return `em ${formatarDataHora(data)}`;
}

// ==========================================
// FAIXAS DE STATUS
// ==========================================
// A placa envia telemetria a cada 60 s; acima disto o dado é tratado como antigo.
const LIMITE_DADO_ANTIGO_MS = 5 * 60 * 1000;
const PADRAO_SETPOINTS = { ph_min: 5.5, ph_max: 6.5, ce_min: 1.2, ce_max: 2.0 };
// Sem setpoint de temperatura no sistema: faixa de referência ajustada ao clima
// local (Piauí), onde a solução fica naturalmente acima de 30 °C.
const FAIXA_TEMPERATURA = { min: 20, max: 35 };

const STATUS = {
    ok: { classe: 'ok', icone: 'ok' },
    atencao: { classe: 'atencao', icone: 'alerta' },
    perigo: { classe: 'perigo', icone: 'erro' },
    neutro: { classe: 'neutro', icone: 'info' },
};

function classificarFaixa(valor, min, max, margem) {
    if (valor === null || valor === undefined) return { nivel: 'neutro', rotulo: 'Sem leitura' };
    if (valor >= min && valor <= max) return { nivel: 'ok', rotulo: 'Ideal' };
    const distancia = valor < min ? min - valor : valor - max;
    const direcao = valor < min ? 'abaixo' : 'acima';
    return distancia <= margem
        ? { nivel: 'atencao', rotulo: 'Atenção', direcao, distancia }
        : { nivel: 'perigo', rotulo: 'Fora da faixa', direcao, distancia };
}

function classificarLeitura(tipo, valor, config = PADRAO_SETPOINTS) {
    if (tipo === 'ph') return classificarFaixa(valor, config.ph_min, config.ph_max, 0.3);
    if (tipo === 'ce') return classificarFaixa(valor, config.ce_min, config.ce_max, config.ce_max * 0.15);
    if (tipo === 'temperatura') return classificarFaixa(valor, FAIXA_TEMPERATURA.min, FAIXA_TEMPERATURA.max, 2);
    if (tipo === 'nivel') {
        if (valor === 'CHEIO') return { nivel: 'ok', rotulo: 'Cheio' };
        if (valor === 'VAZIO') return { nivel: 'perigo', rotulo: 'Nível baixo' };
        if (valor === 'OK') return { nivel: 'neutro', rotulo: 'Sem sensor' };
        return { nivel: 'neutro', rotulo: 'Sem leitura' };
    }
    return { nivel: 'neutro', rotulo: '—' };
}

function chipStatus(status) {
    const s = STATUS[status.nivel] || STATUS.neutro;
    const classe = { ok: 'chip-ok', atencao: 'chip-atencao', perigo: 'chip-perigo', neutro: 'chip-neutro' }[s.classe];
    return `<span class="chip ${classe}">${icone(s.icone, 'icon-sm')}${escaparHtml(status.rotulo)}</span>`;
}

// ==========================================
// FEEDBACK: TOAST, DIÁLOGO, BOTÃO CARREGANDO
// ==========================================
function toast(mensagem, tipo = 'ok') {
    let regiao = document.getElementById('toasts');
    if (!regiao) {
        regiao = document.createElement('div');
        regiao.id = 'toasts';
        regiao.className = 'toasts';
        regiao.setAttribute('role', 'status');
        regiao.setAttribute('aria-live', 'polite');
        document.body.appendChild(regiao);
    }
    const el = document.createElement('div');
    el.className = 'toast' + (tipo === 'erro' ? ' erro' : '');
    el.innerHTML = icone(tipo === 'erro' ? 'erro' : 'ok') + '<span></span>';
    el.querySelector('span').textContent = mensagem;
    regiao.appendChild(el);
    setTimeout(() => el.remove(), tipo === 'erro' ? 6000 : 4000);
}

function confirmar({ titulo, mensagem, textoConfirmar = 'Confirmar', perigo = false }) {
    const dialogo = document.createElement('dialog');
    if (typeof dialogo.showModal !== 'function') {
        return Promise.resolve(window.confirm(mensagem));
    }
    dialogo.className = 'dialogo';
    dialogo.setAttribute('aria-labelledby', 'dialogo-titulo');
    dialogo.innerHTML = `
        <h2 id="dialogo-titulo"></h2>
        <p></p>
        <div class="dialogo-acoes">
            <button type="button" class="btn btn-secundario" value="nao">Cancelar</button>
            <button type="button" class="btn ${perigo ? 'btn-perigo' : 'btn-primario'}" value="sim"></button>
        </div>`;
    dialogo.querySelector('h2').textContent = titulo;
    dialogo.querySelector('p').textContent = mensagem;
    dialogo.querySelector('[value="sim"]').textContent = textoConfirmar;
    document.body.appendChild(dialogo);

    return new Promise(resolver => {
        dialogo.addEventListener('click', e => {
            const botao = e.target.closest('button');
            if (botao) dialogo.close(botao.value);
            else if (e.target === dialogo) dialogo.close('nao'); // clique no fundo
        });
        dialogo.addEventListener('close', () => {
            resolver(dialogo.returnValue === 'sim');
            dialogo.remove();
        });
        dialogo.showModal();
        dialogo.querySelector('[value="nao"]').focus();
    });
}

// Desabilita o botão e mostra um spinner enquanto `tarefa` roda.
async function comCarregamento(botao, textoCarregando, tarefa) {
    if (botao.getAttribute('aria-busy') === 'true') return;
    const conteudoOriginal = botao.innerHTML;
    botao.setAttribute('aria-busy', 'true');
    botao.disabled = true;
    botao.innerHTML = `<span class="spinner" aria-hidden="true"></span>${escaparHtml(textoCarregando)}`;
    try {
        return await tarefa();
    } finally {
        botao.removeAttribute('aria-busy');
        botao.disabled = false;
        botao.innerHTML = conteudoOriginal;
    }
}

function mensagemDeErro(dados, padrao) {
    if (typeof dados?.detail === 'string') return dados.detail;
    if (Array.isArray(dados?.detail) && dados.detail.length > 0) {
        return dados.detail.map(e => e.msg || JSON.stringify(e)).join('; ');
    }
    return padrao;
}

// ==========================================
// SESSÃO E ESTRUTURA DO APP
// ==========================================
function sair() {
    limparSessao();
    window.location.href = '/tela_login.html';
}

const PAGINAS_APP = [
    { id: 'monitoramento', href: 'painel_principal.html', rotulo: 'Monitoramento', curto: 'Início', icone: 'painel' },
    { id: 'controle', href: 'painel_controle.html', rotulo: 'Controle', curto: 'Controle', icone: 'ajustes' },
    { id: 'historico', href: 'historico.html', rotulo: 'Histórico', curto: 'Histórico', icone: 'historico' },
    { id: 'perfil', href: 'painel_perfil.html', rotulo: 'Perfil', curto: 'Perfil', icone: 'usuario' },
];

function montarEstrutura(paginaAtual) {
    const links = (curto) => PAGINAS_APP.map(p => `
        <a href="${p.href}"${p.id === paginaAtual ? ' aria-current="page"' : ''}>
            ${icone(p.icone)}<span>${curto ? p.curto : p.rotulo}</span>
        </a>`).join('');

    const cabecalho = document.createElement('header');
    cabecalho.className = 'appbar';
    cabecalho.innerHTML = `
        <div class="appbar-interno">
            <a href="painel_principal.html" class="marca" aria-label="HydroPrecision — Monitoramento">${icone('folha', 'icon-lg')}<span class="marca-texto">HydroPrecision</span></a>
            <nav class="nav-principal" aria-label="Principal">${links(false)}</nav>
            <div class="appbar-acoes">
                <div class="seletor-dispositivo" id="seletor-dispositivo"></div>
                <button type="button" class="btn-sair" id="btn-sair" aria-label="Sair da conta" title="Sair">${icone('sair')}</button>
            </div>
        </div>`;

    const tabbar = document.createElement('nav');
    tabbar.className = 'tabbar';
    tabbar.setAttribute('aria-label', 'Principal');
    tabbar.innerHTML = links(true);

    const pular = document.createElement('a');
    pular.className = 'skip-link';
    pular.href = '#conteudo';
    pular.textContent = 'Pular para o conteúdo';

    document.body.prepend(pular, cabecalho);
    document.body.appendChild(tabbar);
    document.getElementById('btn-sair').addEventListener('click', sair);
    carregarSeletorDispositivo();
}

async function carregarSeletorDispositivo() {
    const container = document.getElementById('seletor-dispositivo');
    try {
        const resposta = await apiFetch('/api/devices');
        if (!resposta.ok) return;
        const dispositivos = await resposta.json();
        if (!Array.isArray(dispositivos) || dispositivos.length === 0) return;

        let atual = obterDeviceId();
        if (!dispositivos.some(d => d.device_id === atual)) {
            atual = dispositivos[0].device_id;
            salvarDeviceId(atual);
        }

        if (dispositivos.length === 1) {
            container.innerHTML = `<span class="chip chip-marca">${icone('chip', 'icon-sm')}<span></span></span>`;
            container.querySelector('.chip span').textContent = dispositivos[0].apelido;
            return;
        }

        container.innerHTML = `
            <label for="select-dispositivo" class="sr-only">Dispositivo ativo</label>
            <select id="select-dispositivo" class="select"></select>`;
        const select = container.querySelector('select');
        dispositivos.forEach(d => {
            const opcao = new Option(d.apelido, d.device_id, false, d.device_id === atual);
            select.appendChild(opcao);
        });
        select.addEventListener('change', () => {
            salvarDeviceId(select.value);
            window.location.reload();
        });
    } catch (e) {
        console.warn('Falha ao carregar dispositivos:', e);
    }
}

// Devolve o device_id ativo; sem nenhum salvo, usa o primeiro da conta
// ou leva à tela de adicionar dispositivo.
async function garantirDispositivo() {
    const atual = obterDeviceId();
    if (atual) return atual;
    const resposta = await apiFetch('/api/devices');
    const dispositivos = resposta.ok ? await resposta.json().catch(() => []) : [];
    if (Array.isArray(dispositivos) && dispositivos.length > 0) {
        salvarDeviceId(dispositivos[0].device_id);
        return dispositivos[0].device_id;
    }
    window.location.href = '/tela_adicionar_dispositivo.html';
    return null;
}

// Páginas internas declaram <body data-pagina="...">; exige sessão e monta a estrutura.
(function iniciarUi() {
    const iniciar = () => {
        document.body.insertAdjacentHTML('afterbegin', ICONES_SVG);
        const pagina = document.body.dataset.pagina;
        if (pagina) montarEstrutura(pagina);
    };
    const pagina = document.documentElement.dataset.exigeSessao;
    if (pagina !== undefined && !obterToken()) {
        window.location.replace('/tela_login.html');
        return;
    }
    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', iniciar);
    else iniciar();
})();
