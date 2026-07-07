def _criar_usuario_e_obter_token(client, email="tele@example.com"):
    client.post("/api/auth/registrar", json={"email": email, "senha": "senha12345", "nome": "Tele"})
    resposta = client.post("/api/auth/login", json={"email": email, "senha": "senha12345"})
    return resposta.json()["access_token"]


def _criar_device(client, token, apelido="Estufa Telemetria"):
    resposta = client.post("/api/devices", json={"apelido": apelido}, headers={"Authorization": f"Bearer {token}"})
    corpo = resposta.json()
    return corpo["device_id"], corpo["device_secret"]


def test_telemetria_com_credenciais_corretas_e_consulta_leituras(client):
    token = _criar_usuario_e_obter_token(client)
    device_id, device_secret = _criar_device(client, token)

    resposta = client.post(
        f"/api/devices/{device_id}/telemetria",
        json={"ph": 6.2, "ce": 1.9, "tds": 950, "temperatura": 24.3, "nivel": "CHEIO"},
        headers={"X-Device-Id": device_id, "X-Device-Secret": device_secret},
    )
    assert resposta.status_code == 201

    leituras_resp = client.get(
        f"/api/devices/{device_id}/leituras", headers={"Authorization": f"Bearer {token}"}
    )
    leituras = leituras_resp.json()
    assert len(leituras) == 1
    assert leituras[0]["ph"] == 6.2


def test_telemetria_com_secret_errado_retorna_401(client):
    token = _criar_usuario_e_obter_token(client)
    device_id, _ = _criar_device(client, token)

    resposta = client.post(
        f"/api/devices/{device_id}/telemetria",
        json={"ph": 6.2},
        headers={"X-Device-Id": device_id, "X-Device-Secret": "secret-errado"},
    )
    assert resposta.status_code == 401


def test_telemetria_atualiza_ultimo_visto_em(client):
    token = _criar_usuario_e_obter_token(client)
    device_id, device_secret = _criar_device(client, token)

    antes = client.get("/api/devices", headers={"Authorization": f"Bearer {token}"}).json()
    assert antes[0]["ultimo_visto_em"] is None

    client.post(
        f"/api/devices/{device_id}/telemetria",
        json={"ph": 6.0},
        headers={"X-Device-Id": device_id, "X-Device-Secret": device_secret},
    )

    depois = client.get("/api/devices", headers={"Authorization": f"Bearer {token}"}).json()
    assert depois[0]["ultimo_visto_em"] is not None


def test_leituras_de_dispositivo_sem_acesso_retorna_403(client):
    token_dono = _criar_usuario_e_obter_token(client, email="dono3@example.com")
    device_id, _ = _criar_device(client, token_dono)

    token_estranho = _criar_usuario_e_obter_token(client, email="estranho@example.com")
    resposta = client.get(
        f"/api/devices/{device_id}/leituras", headers={"Authorization": f"Bearer {token_estranho}"}
    )
    assert resposta.status_code == 403


def test_telemetria_com_apenas_token_de_usuario_falha(client):
    token = _criar_usuario_e_obter_token(client)
    device_id, _ = _criar_device(client, token)

    resposta = client.post(
        f"/api/devices/{device_id}/telemetria",
        json={"ph": 6.2},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resposta.status_code in (401, 422)


def test_leituras_com_apenas_credenciais_de_dispositivo_falha(client):
    token = _criar_usuario_e_obter_token(client)
    device_id, device_secret = _criar_device(client, token)

    resposta = client.get(
        f"/api/devices/{device_id}/leituras",
        headers={"X-Device-Id": device_id, "X-Device-Secret": device_secret},
    )
    assert resposta.status_code == 401
