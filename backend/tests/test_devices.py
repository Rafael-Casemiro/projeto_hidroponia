def _criar_usuario_e_obter_token(client, email="dono@example.com"):
    client.post("/api/auth/registrar", json={"email": email, "senha": "senha12345", "nome": "Dono"})
    resposta = client.post("/api/auth/login", json={"email": email, "senha": "senha12345"})
    return resposta.json()["access_token"]


def test_criar_device_retorna_id_e_secret(client):
    token = _criar_usuario_e_obter_token(client)
    resposta = client.post(
        "/api/devices",
        json={"apelido": "Estufa Principal"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resposta.status_code == 201
    corpo = resposta.json()
    assert corpo["device_id"].startswith("dev_")
    assert len(corpo["device_secret"]) == 64
    assert corpo["apelido"] == "Estufa Principal"


def test_criar_device_sem_token_retorna_401(client):
    resposta = client.post("/api/devices", json={"apelido": "Sem Auth"})
    assert resposta.status_code == 401


def test_listar_devices_retorna_dispositivo_criado_como_admin(client):
    token = _criar_usuario_e_obter_token(client)
    client.post("/api/devices", json={"apelido": "Estufa A"}, headers={"Authorization": f"Bearer {token}"})
    resposta = client.get("/api/devices", headers={"Authorization": f"Bearer {token}"})
    assert resposta.status_code == 200
    dispositivos = resposta.json()
    assert len(dispositivos) == 1
    assert dispositivos[0]["nivel"] == "admin"
    assert dispositivos[0]["ultimo_visto_em"] is None
