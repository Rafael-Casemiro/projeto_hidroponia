import json
import os
try:
    import os.path
except ImportError:
    # Em MicroPython, pode ser necessário usar uos.path
    pass

# ==========================================
# FUNÇÕES AUXILIARES DE CAMINHO (Compatível com MicroPython e CPython)
# ==========================================

def _dirname(path):
    """Extrai o diretório de um caminho (compatível com ambos os ambientes)."""
    if '/' in path:
        return path.rsplit('/', 1)[0]
    return ''

def _exists(path):
    """Verifica se um arquivo/diretório existe."""
    try:
        stat = os.stat(path)
        # No MicroPython, os.stat retorna uma tupla onde o índice 0 é o modo
        # Se for um diretório, o bit 0x4000 estará definido
        return True
    except OSError:
        return False

def _isdir(path):
    """Verifica se um caminho é um diretório."""
    try:
        stat = os.stat(path)
        # Em MicroPython, stat[0] é o modo; 0x4000 indica diretório
        # No CPython, podemos usar stat.S_ISDIR
        return (stat[0] & 0x4000) != 0
    except OSError:
        return False

# ==========================================
# CAMINHOS DOS ARQUIVOS NO LITTLEFS
# ==========================================
ARQUIVO_USUARIOS = '/data/users.json'
ARQUIVO_CULTIVO = '/data/cultivo.json'

# ==========================================
# ESTADOS DE SEGURANÇA (PADRÃO DE FÁBRICA)
# ==========================================
# Se os arquivos sumirem ou corromperem, o sistema recria usando estes dados:

USUARIOS_PADRAO = {
    "admin": {
        "senha": "123",
        "nivel": "admin",
        "nome": "Administrador"
    },
    "banca": {
        "senha": "tcc",
        "nivel": "visualizador",
        "nome": "Banca Avaliadora"
    }
}

CULTIVO_PADRAO = {
    "modo_operacao": "MANUAL",
    "setpoints": {
        "ph_min": 5.5,
        "ph_max": 6.5,
        "ce_alvo": 2.0,
        "intervalo_bomba": 15
    },
    "hardware_status": {
        "bomba_ph_up": "INATIVO",
        "bomba_ph_down": "INATIVO",
        "motobomba": "ATIVO",
        "valvula": "INATIVO"
    }
}

# ==========================================
# FUNÇÕES NUCLEARES DE LEITURA E ESCRITA
# ==========================================

def _ler_json_seguro(caminho, dados_padrao):
    """
    Tenta ler um arquivo JSON. Se falhar (não existe ou corrompido),
    recria o arquivo com os dados padrão de fábrica.
    """
    caminho_real = _map_path(caminho)
    try:
        with open(caminho_real, 'r') as arquivo:
            conteudo = arquivo.read()
            return json.loads(conteudo)
            
    except OSError:
        # Erro comum se o arquivo ainda não existir no LittleFS
        print(f"[STORAGE] Arquivo {caminho} não encontrado. Criando padrão...")
        _salvar_json_seguro(caminho, dados_padrao)
        return dados_padrao
        
    except ValueError:
        # Erro se o arquivo existir, mas estiver corrompido (JSON inválido)
        print(f"[STORAGE] Arquivo {caminho} corrompido. Restaurando fábrica...")
        _salvar_json_seguro(caminho, dados_padrao)
        return dados_padrao

def _salvar_json_seguro(caminho, dados):
    """
    Grava um dicionário Python no formato JSON dentro do LittleFS.
    """
    caminho_real = _map_path(caminho)
    # Assegura que a pasta exista (funciona no Windows/CPython). Em MicroPython,
    # a chamada pode lançar OSError se o sistema de arquivos não suportar.
    pasta = _dirname(caminho_real)
    if pasta:
        try:
            if not _exists(pasta):
                os.makedirs(pasta)
        except Exception:
            # Ignore: em MicroPython pode não ser necessário/criará erro diferente.
            pass

    try:
        with open(caminho_real, 'w') as arquivo:
            arquivo.write(json.dumps(dados))
        return True
    except OSError as e:
        print(f"[STORAGE] Erro crítico ao gravar {caminho_real}: {e}")
        return False


def _map_path(caminho):
    """
    Mapeia caminhos absolutos usados no ESP32 (ex: '/data/...') para o
    ambiente local de desenvolvimento. No MicroPython, usa o caminho absoluto diretamente.
    """
    import sys
    if sys.implementation.name == 'micropython':
        return caminho
        
    try:
        import os
        if caminho.startswith('/data/') and 'data' in os.listdir('.'):
            return caminho.replace('/data/', 'data/')
    except Exception:
        pass
    return caminho

# ==========================================
# INTERFACES DE ACESSO (usadas por sensors.py e mqtt_client.py)
# ==========================================

def obter_usuarios():
    return _ler_json_seguro(ARQUIVO_USUARIOS, USUARIOS_PADRAO)

def obter_dados_cultivo():
    return _ler_json_seguro(ARQUIVO_CULTIVO, CULTIVO_PADRAO)

def atualizar_setpoints(novo_ph_min, novo_ph_max, novo_ce_alvo, novo_intervalo_bomba=None):
    dados = obter_dados_cultivo()
    setpoints = dados["setpoints"]
    novos = {
        "ph_min": float(novo_ph_min),
        "ph_max": float(novo_ph_max),
        "ce_alvo": float(novo_ce_alvo),
    }
    if novo_intervalo_bomba is not None:
        novos["intervalo_bomba"] = int(novo_intervalo_bomba)

    # As configs retidas no broker chegam de novo a cada reconexão MQTT:
    # sem esta checagem, cada reconexão regravava o arquivo na flash.
    if all(setpoints.get(chave) == valor for chave, valor in novos.items()):
        return True
    setpoints.update(novos)
    return _salvar_json_seguro(ARQUIVO_CULTIVO, dados)

def alterar_modo_operacao(modo):
    if modo not in ["AUTOMATICO", "MANUAL"]:
        return False

    dados = obter_dados_cultivo()
    if dados.get("modo_operacao") == modo:
        return True
    dados["modo_operacao"] = modo
    return _salvar_json_seguro(ARQUIVO_CULTIVO, dados)

def atualizar_estado_rele(nome_rele, estado):
    """Atualiza o estado de um relé específico no cultivo.json"""
    dados = obter_dados_cultivo()
    if "hardware_status" not in dados:
        dados["hardware_status"] = {}
    
    # Converter booleano para string ATIVO/INATIVO
    estado_str = "ATIVO" if (estado == True or estado == "ATIVO") else "INATIVO"
    dados["hardware_status"][nome_rele] = estado_str
    
    return _salvar_json_seguro(ARQUIVO_CULTIVO, dados)