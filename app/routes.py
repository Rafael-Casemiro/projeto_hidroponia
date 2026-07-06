import gc
gc.collect()
from microdot import Response
from app import auth
from app import sensors
from app import storage

def registrar_rotas(app):
    """
    Registra todas as rotas da API no servidor Microdot.
    """

    # ==========================================
    # ROTAS DE AUTENTICAÇÃO
    # ==========================================

    @app.route('/api/login', methods=['POST'])
    def api_login(request):
        """Recebe as credenciais do form de login e gera o Cookie de Sessão."""
        dados = request.json or {}
        usuario = dados.get('usuario')
        senha = dados.get('senha')
        
        token = auth.autenticar(usuario, senha)
        
        if token:
            # Login com sucesso! Prepara a resposta JSON
            resposta = Response({"sucesso": True, "mensagem": "Login aprovado", "redirecionar": "/painel_principal.html"})
            
            # O "pulo do gato": Salva o token no celular do usuário como um Cookie HTTP.
            # Nas próximas requisições, o celular envia isso automaticamente.
            resposta.set_cookie('auth_token', token, path='/')
            return resposta
        else:
            return {"sucesso": False, "mensagem": "Usuário ou senha inválidos"}, 401


    @app.route('/api/logout', methods=['POST'])
    def api_logout(request):
        """Encerra a sessão e apaga o token da memória."""
        token = request.cookies.get('auth_token')
        if token:
            auth.encerrar_sessao(token)
            
        resposta = Response({"sucesso": True, "mensagem": "Sessão encerrada"})
        # "Apaga" o cookie definindo uma validade no passado
        resposta.set_cookie('auth_token', '', path='/', max_age=0)
        return resposta

    # ==========================================
    # ROTAS DE TELEMETRIA (Leitura de Dados)
    # ==========================================

    @app.route('/api/sensores', methods=['GET'])
    def api_sensores(request):
        """
        Retorna o valor do pH, CE e Temperatura. 
        Qualquer usuário logado (Admin ou Visualizador) pode acessar.
        """
        # Proteção da Rota: Se não estiver logado, bloqueia!
        if not auth.get_usuario_logado(request):
            return {"erro": "Acesso não autorizado. Faça o login."}, 401
            
        dados_atuais = sensors.obter_todas_leituras()
        return dados_atuais

    @app.route('/api/status_sistema', methods=['GET'])
    def api_status_sistema(request):
        """Retorna os setpoints salvos e o status dos relés."""
        if not auth.get_usuario_logado(request):
            return {"erro": "Não autorizado"}, 401
            
        try:
            import time
            status = {
                "configuracoes": storage.obter_dados_cultivo(),
                "reles": sensors.obter_estado_reles(),
                "timestamp_servidor": time.time()
            }
            return status
        except Exception as e:
            print(f"[API] Erro no status_sistema: {e}")
            return {"erro": str(e)}, 500

    # ==========================================
    @app.route('/api/debug_file', methods=['GET'])
    def api_debug_file(request):
        try:
            with open('/data/cultivo.json', 'r') as f:
                return {"raw": f.read()}
        except Exception as e:
            return {"erro": str(e)}

    # ==========================================
    # ROTAS DE CONTROLE E AUTOMAÇÃO (Escrita)
    # ==========================================

    @app.route('/api/atuador', methods=['POST'])
    def api_controlar_atuador(request):
        """
        Liga ou desliga uma bomba/válvula específica.
        PROTEÇÃO MÁXIMA: Apenas o Nível Admin pode acessar!
        """
        if not auth.tem_permissao_admin(request):
            return {"erro": "Acesso Negado. Operação restrita a Administradores do sistema."}, 403
            
        dados = request.json or {}
        nome_rele = dados.get('rele')
        comando_ligar = dados.get('ligar') # Boolean: True ou False
        
        sucesso, msg = sensors.acionar_rele(nome_rele, comando_ligar)
        
        if sucesso:
            return {"sucesso": True, "mensagem": msg}
        else:
            return {"sucesso": False, "erro": msg}, 400


    @app.route('/api/setpoints', methods=['POST'])
    def api_salvar_setpoints(request):
        """Atualiza a faixa de pH e CE ideais da estufa."""
        if not auth.tem_permissao_admin(request):
            return {"erro": "Acesso Negado. Operação restrita a Administradores."}, 403
            
        dados = request.json or {}
        try:
            ph_min = float(dados.get('ph_min'))
            ph_max = float(dados.get('ph_max'))
            ce_alvo = float(dados.get('ce_alvo'))
            intervalo_bomba = dados.get('intervalo_bomba')
            
            if storage.atualizar_setpoints(ph_min, ph_max, ce_alvo, intervalo_bomba):
                print(f"[API] Setpoints salvos no disco: pH {ph_min} a {ph_max}, CE: {ce_alvo}, Intervalo Bomba: {intervalo_bomba}min")
                return {"sucesso": True, "mensagem": "Parâmetros de cultivo atualizados e salvos na memória Flash."}
            else:
                return {"sucesso": False, "erro": "Falha ao gravar no LittleFS."}, 500
        except Exception as e:
            print("Erro ao salvar setpoints:", e)
            return {"sucesso": False, "erro": f"Erro interno: {e}"}, 500

    @app.route('/api/modo_operacao', methods=['POST'])
    def api_modo_operacao(request):
        """Alterna entre modo MANUAL e AUTOMATICO."""
        if not auth.tem_permissao_admin(request):
            return {"erro": "Acesso Negado. Operação restrita a Administradores."}, 403
        dados = request.json or {}
        modo = dados.get('modo', '').upper()
        if storage.alterar_modo_operacao(modo):
            print(f"[API] Modo de operação alterado para: {modo}")
            return {"sucesso": True, "mensagem": f"Modo alterado para {modo}"}
        return {"sucesso": False, "erro": "Modo inválido. Use AUTOMATICO ou MANUAL."}, 400

    @app.route('/api/historico', methods=['GET'])
    def api_historico(request):
        """Retorna o histórico de leituras (dados vindos de sensors.py)."""
        if not auth.get_usuario_logado(request):
            return {"erro": "Não autorizado"}, 401
            
        # Agora delegamos a geração dos dados para o arquivo de sensores,
        # mantendo a consistência com a leitura em tempo real.
        dados_historicos = sensors.obter_historico_leituras(12)
        return {"dados": dados_historicos}