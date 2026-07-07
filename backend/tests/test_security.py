from app.security import (
    hash_senha,
    verificar_senha,
    gerar_device_id,
    gerar_device_secret,
    hash_device_secret,
    verificar_device_secret,
    criar_token_acesso,
    decodificar_token_acesso,
)


def test_hash_senha_gera_hash_diferente_da_senha_original():
    assert hash_senha("minha-senha-123") != "minha-senha-123"


def test_verificar_senha_aceita_senha_correta():
    hash_resultado = hash_senha("minha-senha-123")
    assert verificar_senha("minha-senha-123", hash_resultado) is True


def test_verificar_senha_rejeita_senha_errada():
    hash_resultado = hash_senha("minha-senha-123")
    assert verificar_senha("senha-errada", hash_resultado) is False


def test_device_secret_tem_64_caracteres_hexadecimais():
    device_secret = gerar_device_secret()
    assert len(device_secret) == 64
    int(device_secret, 16)  # não deve lançar ValueError


def test_verificar_device_secret_aceita_secret_correto():
    device_secret = gerar_device_secret()
    device_secret_hash = hash_device_secret(device_secret)
    assert verificar_device_secret(device_secret, device_secret_hash) is True


def test_verificar_device_secret_rejeita_secret_errado():
    device_secret_hash = hash_device_secret(gerar_device_secret())
    assert verificar_device_secret(gerar_device_secret(), device_secret_hash) is False


def test_gerar_device_id_tem_prefixo_dev():
    assert gerar_device_id().startswith("dev_")


def test_token_de_acesso_pode_ser_decodificado():
    token = criar_token_acesso(user_id=42)
    assert decodificar_token_acesso(token) == 42


def test_token_invalido_retorna_none():
    assert decodificar_token_acesso("token-invalido") is None
