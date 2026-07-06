import os
import binascii
from app.storage import obter_usuarios

# ==========================================
# GERENCIADOR DE SESSÕES (Memória RAM)
# ==========================================
# Um dicionário para guardar quem está logado no momento.
# Exemplo: {"a1b2c3d4e5...": {"usuario": "admin", "nivel": "admin", "nome": "Administrador"}}
SESSOES_ATIVAS = {}

def _gerar_token():
    """Gera uma string hexadecimal aleatória de 32 caracteres."""
    # os.urandom gera bytes aleatórios com base no ruído do hardware do ESP32 (muito seguro)
    return binascii.hexlify(os.urandom(16)).decode('utf-8')

# ==========================================
# FUNÇÕES DE AUTENTICAÇÃO
# ==========================================

def autenticar(usuario_digitado, senha_digitada):
    """
    Verifica as credenciais no arquivo JSON (LittleFS).
    Se estiver correto, cria uma sessão na RAM e retorna o Token.
    """
    db_usuarios = obter_usuarios()
    
    # Verifica se o usuário existe e se a senha confere
    if usuario_digitado in db_usuarios:
        if db_usuarios[usuario_digitado]['senha'] == senha_digitada:
            
            # Credenciais válidas! Cria o passe de acesso (token)
            token_sessao = _gerar_token()
            
            # Salva na RAM do ESP32 para consultas rápidas depois
            SESSOES_ATIVAS[token_sessao] = {
                "usuario": usuario_digitado,
                "nivel": db_usuarios[usuario_digitado]['nivel'],
                "nome": db_usuarios[usuario_digitado].get('nome', usuario_digitado)
            }
            
            return token_sessao
            
    # Retorna vazio se a senha ou usuário estiverem errados
    return None

def encerrar_sessao(token):
    """Apaga o token da memória RAM (Logout)."""
    if token in SESSOES_ATIVAS:
        del SESSOES_ATIVAS[token]
        return True
    return False

# ==========================================
# FUNÇÕES DE VALIDAÇÃO (Para usar nas rotas)
# ==========================================

def get_usuario_logado(request):
    """
    Lê os cookies da requisição HTTP feita pelo celular.
    Se o token for válido, retorna as informações do usuário.
    """
    # Verifica se o navegador enviou o cookie chamado 'auth_token'
    token = request.cookies.get('auth_token')
    
    if token and token in SESSOES_ATIVAS:
        return SESSOES_ATIVAS[token]
        
    return None

def tem_permissao_admin(request):
    """
    Função de conveniência para bloquear ações críticas (ex: ligar bomba).
    """
    usuario = get_usuario_logado(request)
    if usuario and usuario['nivel'] == 'admin':
        return True
    return False