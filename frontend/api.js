function obterToken() {
    return localStorage.getItem("access_token");
}

function salvarSessao(token) {
    localStorage.setItem("access_token", token);
}

function obterDeviceId() {
    return localStorage.getItem("device_id");
}

function salvarDeviceId(deviceId) {
    localStorage.setItem("device_id", deviceId);
}

function limparSessao() {
    localStorage.removeItem("access_token");
    localStorage.removeItem("device_id");
}

async function apiFetch(caminho, opcoes = {}) {
    const token = obterToken();
    const cabecalhos = Object.assign({}, opcoes.headers || {});
    if (token) {
        cabecalhos["Authorization"] = `Bearer ${token}`;
    }

    const resposta = await fetch(`${API_BASE_URL}${caminho}`, Object.assign({}, opcoes, { headers: cabecalhos }));

    if (resposta.status === 401) {
        limparSessao();
        window.location.href = "/tela_login.html";
    }

    return resposta;
}
