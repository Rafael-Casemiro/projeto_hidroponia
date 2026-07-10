def test_registrar_cria_usuario(client):
    resposta = client.post("/api/auth/registrar", json={
        "email": "usuario@example.com", "senha": "senha12345", "nome": "Usuário Teste",
    })
    assert resposta.status_code == 201
    corpo = resposta.json()
    assert corpo["email"] == "usuario@example.com"
    assert "senha" not in corpo
    assert "senha_hash" not in corpo


def test_registrar_rejeita_email_duplicado(client):
    payload = {"email": "dup@example.com", "senha": "senha12345", "nome": "Dup"}
    client.post("/api/auth/registrar", json=payload)
    resposta = client.post("/api/auth/registrar", json=payload)
    assert resposta.status_code == 409


def test_login_com_credenciais_corretas_retorna_token(client):
    client.post("/api/auth/registrar", json={
        "email": "login@example.com", "senha": "senha12345", "nome": "Login Teste",
    })
    resposta = client.post("/api/auth/login", json={"email": "login@example.com", "senha": "senha12345"})
    assert resposta.status_code == 200
    assert "access_token" in resposta.json()


def test_login_com_senha_errada_retorna_401(client):
    client.post("/api/auth/registrar", json={
        "email": "errado@example.com", "senha": "senha12345", "nome": "Errado",
    })
    resposta = client.post("/api/auth/login", json={"email": "errado@example.com", "senha": "senha-errada"})
    assert resposta.status_code == 401


def test_me_retorna_dados_do_usuario_logado(client):
    client.post("/api/auth/registrar", json={
        "email": "me@example.com", "senha": "senha12345", "nome": "Perfil Teste",
    })
    login = client.post("/api/auth/login", json={"email": "me@example.com", "senha": "senha12345"})
    token = login.json()["access_token"]

    resposta = client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert resposta.status_code == 200
    corpo = resposta.json()
    assert corpo["email"] == "me@example.com"
    assert corpo["nome"] == "Perfil Teste"
    assert "senha" not in corpo
    assert "senha_hash" not in corpo


def test_me_sem_token_retorna_401(client):
    resposta = client.get("/api/auth/me")
    assert resposta.status_code == 401
