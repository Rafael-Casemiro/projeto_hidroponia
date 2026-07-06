import os

ARQUIVO_LOG = '/data/historico.csv'
TAMANHO_BUFFER = 1 # Reduzido para gravar instantaneamente no disco

# A nossa "lista de espera" na memória RAM
buffer_leituras = []

def _map_path(caminho):
    """Mapeia o caminho para desenvolvimento local se necessário."""
    try:
        # Se existir a pasta 'data' localmente, usa ela
        import os
        if caminho.startswith('/data/') and 'data' in os.listdir('.'):
            return caminho.replace('/data/', 'data/')
    except:
        pass
    return caminho

def iniciar_logger():
    """Cria o arquivo e o cabeçalho se ele ainda não existir"""
    import time
    caminho_real = _map_path(ARQUIVO_LOG)
    
    # Aguarda um pouco para o sistema de arquivos estabilizar após boot
    time.sleep(0.5)
    
    try:
        # Verifica se arquivo existe
        try:
            os.stat(caminho_real)
            # Arquivo existe, tudo certo
            return True
        except OSError:
            # Arquivo não existe, criar
            print(f"[LOGGER] Criando arquivo de histórico: {caminho_real}")
            directorio = caminho_real.rsplit('/', 1)[0]
            
            # Garante que diretório existe
            try:
                os.stat(directorio)
            except OSError:
                try:
                    os.makedirs(directorio)
                except:
                    pass
            
            # Cria arquivo com cabeçalho
            with open(caminho_real, 'w') as f:
                f.write("data_hora,ph,ce,temperatura,nivel\n")
            print(f"[LOGGER] Arquivo criado com sucesso")
            return True
            
    except Exception as e:
        print(f"[LOGGER] ⚠️ Não foi possível inicializar logger: {e}")
        print("[LOGGER] Sistema continuará funcionando sem arquivo de histórico")
        return False

def registrar_leitura(data_hora, ph, ce, temperatura, nivel=0.0):
    """Adiciona a leitura na fila. Se a fila encher, descarrega no disco."""
    global buffer_leituras
    
    # Formata a linha no padrão CSV
    linha = f"{data_hora},{ph},{ce},{temperatura},{nivel}\n"
    buffer_leituras.append(linha)
    
    # Se o buffer chegou no limite, salva tudo de uma vez (protege a memória flash)
    if len(buffer_leituras) >= TAMANHO_BUFFER:
        _salvar_no_disco()

def _salvar_no_disco():
    """Abre o arquivo no modo 'a' (append) para adicionar no final sem apagar o resto"""
    global buffer_leituras
    caminho_real = _map_path(ARQUIVO_LOG)
    
    if not buffer_leituras:
        return
        
    try:
        with open(caminho_real, 'a') as f:
            for linha in buffer_leituras:
                f.write(linha)
                
        # Limpa o buffer depois de salvar
        buffer_leituras.clear()
        print("[LOGGER] Lote de dados salvo no histórico com sucesso.")
    except Exception as e:
        # Em caso de erro I/O, apenas registra aviso e continua
        # O buffer será mantido na memória e tentado novamente depois
        print(f"[LOGGER] ⚠️ Erro ao gravar histórico: {e}")
        # NÃO limpa buffer - tentará novamente quando o arquivo ficar acessível
        # Limita buffer para não consumir muita RAM
        if len(buffer_leituras) > 100:
            buffer_leituras.clear()
            print("[LOGGER] Buffer limpo (limite excedido)")

def ler_ultimas_linhas(quantidade=50):
    """
    Lê as últimas linhas do CSV de forma eficiente (Reverse Stream),
    evitando carregar o arquivo inteiro na RAM.
    """
    caminho_real = _map_path(ARQUIVO_LOG)
    historico = []
    
    try:
        tamanho_arquivo = os.stat(caminho_real)[6]
        if tamanho_arquivo == 0:
            return []

        with open(caminho_real, 'rb') as f:
            # Buffer para armazenar o que foi lido
            buffer = b""
            # Posição atual de leitura (de trás para frente)
            pos = tamanho_arquivo
            # Quantidade de quebras de linha encontradas
            linhas_encontradas = 0
            
            # Lê em pedaços de 1024 bytes (ou o que restar do arquivo)
            while pos > 0 and linhas_encontradas <= quantidade:
                tamanho_leitura = min(pos, 1024)
                pos -= tamanho_leitura
                f.seek(pos)
                chunk = f.read(tamanho_leitura)
                buffer = chunk + buffer
                linhas_encontradas = buffer.count(b"\n")
            
            # Decodifica e separa as linhas
            linhas_texto = buffer.decode('utf-8').splitlines()
            
            # Se a primeira linha for o cabeçalho, removemos
            if len(linhas_texto) > 0 and "data_hora" in linhas_texto[0]:
                linhas_texto = linhas_texto[1:]
            
            # Pega as últimas N linhas desejadas
            ultimas = linhas_texto[-quantidade:]
            
            for l in ultimas:
                partes = l.strip().split(',')
                if len(partes) < 4:
                    continue
                try:
                    item = {
                        "data": partes[0],
                        "ph": float(partes[1]),
                        "ce": float(partes[2]),
                        "temp": float(partes[3]),
                        "nivel": float(partes[4]) if len(partes) >= 5 else 0.0,
                        "bomba": "LIGADA"
                    }
                    historico.append(item)
                except (ValueError, IndexError):
                    continue
        
        # Inverte para as mais recentes aparecerem no topo
        historico.reverse()
        return historico
    except Exception as e:
        print(f"[LOGGER] Erro na leitura eficiente: {e}")
        return []