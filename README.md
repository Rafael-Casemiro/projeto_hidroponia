# HydroPrecision

Sistema de automação e monitoramento remoto para uma horta hidropônica. Um
ESP32 lê os sensores da solução nutritiva, aciona bombas e válvula
automaticamente e se comunica com um backend na nuvem, que alimenta um painel
web para acompanhar as leituras e controlar a placa de qualquer lugar.

A automação roda **na própria placa**: se a internet ou o servidor caírem, o
cultivo continua sendo controlado normalmente.

## Arquitetura

```
┌──────────────┐  wss (TLS persistente)  ┌───────────────────┐   HTTPS   ┌──────────────┐
│ ESP32        │ ──────────────────────► │ Backend FastAPI   │ ◄──────── │ Painel web   │
│ MicroPython  │   telemetria, estado    │ (Render)          │  REST+JWT │ (HTML/JS)    │
│ sensores e   │ ◄────────────────────── │                   │           │              │
│ relés        │   comandos, config      └─────────┬─────────┘           └──────────────┘
└──────────────┘                                   │
                                          PostgreSQL (Supabase)
```

| Parte | Pasta | Tecnologia |
|---|---|---|
| Firmware | [`firmware/`](firmware/) | MicroPython 1.27 no ESP32 |
| Backend | [`backend/`](backend/) | Python, FastAPI, SQLAlchemy, PostgreSQL |
| Frontend | [`frontend/`](frontend/) | HTML, CSS e JavaScript sem framework |

## Hardware

| Componente | Função | Pino (GPIO) |
|---|---|---|
| Sensor de pH (analógico) | Acidez da solução | 34 (ADC) |
| Sensor de TDS (analógico) | Condutividade/sólidos dissolvidos | 35 (ADC) |
| Relé do TDS | Liga o sensor de TDS só durante a leitura | 21 |
| DS18B20 (OneWire) | Temperatura da água | 4 |
| Boia de nível | Nível do reservatório | 27 |
| Relé da motobomba | Circulação da solução | 25 |
| Relé da válvula solenoide | Reposição de água | 26 |
| Relé da bomba dosadora pH+ | Eleva o pH | 32 |
| Relé da bomba dosadora pH− | Reduz o pH | 13 |

Os relés são acionados em nível baixo (`0` = ligado).

## Funcionalidades

**Monitoramento**
- pH a cada 5 minutos (com o sensor de TDS desligado, para não interferir).
- TDS, condutividade elétrica (CE) e temperatura a cada minuto, com
  compensação de temperatura e calibração por faixas.
- Nível do reservatório em tempo real.
- Telemetria enviada ao backend a cada minuto e guardada no histórico.
- Sem servidor (Wi-Fi ou backend fora), a placa guarda até 50 leituras
  (~1 h) e envia todas ao reconectar; o backend grava cada uma no horário em
  que foi feita. Leituras guardadas se perdem se a placa reiniciar.

**Automação (modo AUTOMÁTICO)**
- Válvula solenoide abre quando o nível está baixo e fecha quando normaliza,
  ficando aberta no máximo 2 min por vez; se o nível não normalizar nesse
  prazo, ela só reabre depois que a boia indicar nível normal de novo.
- Motobomba liga por 5 minutos a cada intervalo configurado (padrão: 15 min).
- Após cada leitura de pH fora da faixa configurada, a bomba dosadora
  correspondente é acionada (pH+ por 2 s, pH− por 1 s) — só se o nível de
  água estiver OK.

**Controle remoto (painel)**
- Acionamento manual dos relés (permitido só no modo MANUAL; no AUTOMÁTICO a
  automação é dona dos relés). Cada atuador ligado pelo painel desliga sozinho
  após um tempo máximo (dosadoras 10 s, válvula 2 min, motobomba 5 min),
  contado na própria placa: vale mesmo se o Wi-Fi ou o servidor caírem.
- Histórico de acionamentos dos atuadores (automação, painel e limites de
  segurança), na tela Histórico.
- Visualizadores veem o modo, os atuadores e os setpoints, mas os controles
  ficam desabilitados para eles (e o backend recusa as alterações).
- Troca de modo e ajuste dos setpoints (pH mínimo/máximo, CE alvo, intervalo
  da bomba), aplicados na placa na hora.
- Estado real dos relés e indicação online/offline da placa.
- Contas de usuário, várias placas por conta e convite de visualizadores.

## Comunicação placa ↔ nuvem

A placa mantém **uma única conexão WebSocket segura** com o backend
(`wss://<backend>/ws/dispositivo`), autenticada pelo `device_id` e
`device_secret` gerados no cadastro, enviados nos cabeçalhos do handshake.

Mensagens são objetos JSON com um campo `tipo`:

| Direção | `tipo` | Conteúdo |
|---|---|---|
| placa → backend | `telemetria` | `ph`, `ce`, `tds`, `temperatura`, `nivel` |
| placa → backend | `estado` | `modo`, estado de cada relé e `origem` da última mudança |
| placa → backend | `ping` | a cada 30 s (o backend responde `pong`) |
| backend → placa | `setpoints` | logo após conectar e quando o painel altera |
| backend → placa | `modo_operacao` | logo após conectar e quando o painel altera |
| backend → placa | `rele` | comando manual do painel |

Ao conectar, a placa sempre recebe a configuração atual guardada no banco, de
modo que mudanças feitas com ela offline são aplicadas assim que volta.

Com a placa desconectada, um comando de relé é recusado (HTTP 503, nada é
registrado). Setpoints e modo são salvos mesmo assim e chegam à placa quando
ela reconectar.

> **Histórico:** a comunicação era feita por MQTT (HiveMQ Cloud) e foi
> substituída por WebSocket, porque o plano gratuito do HiveMQ exigia criar a
> credencial de cada placa manualmente no console do broker. Depois da
> validação em hardware (23/11/2026), o MQTT foi removido do projeto.

## Cadastro de uma placa

1. No painel, **Adicionar dispositivo** e dar um nome à placa.
2. A tela mostra o arquivo `device_config.py` já preenchido (`DEVICE_ID`,
   `DEVICE_SECRET`, `SERVIDOR_HOST`, `SERVIDOR_PORTA`). O secret aparece
   **uma única vez** — o backend guarda apenas o hash dele.
3. Salvar o conteúdo em `firmware/device_config.py` e gravar o firmware
   (ver abaixo). A placa conecta sozinha e aparece online no painel.

Não há nenhum cadastro fora do painel.

## Robustez do firmware

O ESP32 tem pouca RAM e o handshake TLS precisa de um bloco grande e contíguo
de memória. Por isso o firmware:

- conecta à nuvem logo no boot, antes de carregar sensores e drivers, quando o
  heap ainda não está fragmentado;
- usa um cliente WebSocket escrito à mão sobre o socket TLS em modo
  não-bloqueante, com prazo controlado para cada mensagem (nesta build,
  `settimeout()` não é respeitado em escritas — uma conexão morta travava o
  sistema por mais de 40 s);
- nunca trava a automação esperando a rede: todas as esperas são
  assíncronas, e nenhuma reconexão é iniciada durante uma dose de pH;
- reconecta com intervalos progressivos (5 s até 5 min), supervisiona o
  Wi-Fi e só reinicia a placa por falha de memória no handshake ou após 1 h
  sem nuvem — e nunca no meio de uma dose ou de um ciclo da bomba;
- guarda só a leitura mais recente enquanto está offline (memória limitada);
- registra periodicamente o heap do MicroPython e do ESP-IDF (`[MEM]` no log
  serial), para acompanhar fragmentação e vazamentos;
- tem watchdog de 40 s.

## Estrutura do repositório

```
backend/
  app/
    main.py              aplicação FastAPI e startup
    routers/auth.py      cadastro, login e /me (JWT)
    routers/devices.py   placas, membros, comandos, leituras, configuração
    routers/dispositivo_ws.py  canal WebSocket das placas
    conexoes.py          conexões abertas das placas (envio de comandos)
    processamento.py     gravação de telemetria/estado e leitura da config
    models.py, schemas.py, security.py, deps.py, config.py, database.py
  tests/                 testes pytest
  Procfile               comando de start no Render
firmware/
  boot.py                conexão Wi-Fi
  main.py                conecta à nuvem e inicia o sistema
  app/nuvem.py           cliente WebSocket e política de reconexão
  app/sensors.py         leituras, automação e acionamento dos relés
  app/storage.py         configuração local (data/cultivo.json)
  app/drivers/           drivers de pH e TDS/temperatura
  deploy.sh              compila app/ em .mpy e grava na placa
  device_config.py.example, secrets.py.example
frontend/
  tela_login.html, painel_principal.html, painel_controle.html,
  historico.html, painel_perfil.html, tela_adicionar_dispositivo.html
  config.js              endereço do backend
  api.js, ui.js, css/
```

## Como executar

### Backend

```bash
cd backend
python -m venv .venv
.venv/Scripts/activate        # Linux: source .venv/bin/activate
pip install -r requirements.txt
```

Crie `backend/.env` a partir de `backend/.env.example`:

| Variável | Descrição |
|---|---|
| `DATABASE_URL` | URL do PostgreSQL (`postgresql+psycopg://...`) |
| `JWT_SECRET` | segredo para assinar os tokens de login |
| `JWT_EXPIRE_MINUTES` | validade do token (padrão 1440) |
| `CORS_ORIGINS` | origens do frontend, separadas por vírgula |

```bash
uvicorn app.main:app --reload    # desenvolvimento
python -m pytest -q              # testes
```

No Render, o serviço usa o [`Procfile`](backend/Procfile) (um único processo
uvicorn — necessário porque as conexões das placas ficam na memória do
processo).

### Frontend

São páginas estáticas: basta servir a pasta `frontend/` em qualquer
hospedagem estática. O endereço do backend fica em
[`frontend/config.js`](frontend/config.js), e a origem do frontend precisa
estar em `CORS_ORIGINS` no backend.

### Firmware

Requer [`mpy-cross`](https://pypi.org/project/mpy-cross/) da **mesma versão
do MicroPython da placa** e [`mpremote`](https://pypi.org/project/mpremote/):

```bash
pip install mpremote "mpy-cross==1.27.0"
```

1. `firmware/secrets.py` (a partir de `secrets.py.example`) com o SSID e a
   senha do Wi-Fi.
2. `firmware/device_config.py` com o conteúdo mostrado no cadastro da placa.
3. Copie `boot.py`, `secrets.py`, `device_config.py`, `data/` e `lib/` para
   a placa uma vez (`mpremote connect <porta> cp ...`).
4. Grave o restante com o script, que compila `app/` em `.mpy`, remove
   `.py` antigos, envia e reinicia a placa:

```bash
cd firmware
./deploy.sh u0        # porta: u0 = /dev/ttyUSB0, a0 = /dev/ttyACM0, COM4 no Windows
mpremote connect u0 repl   # log serial (Ctrl+] para sair)
```

## Limitações conhecidas

- **Uma instância do backend.** As conexões das placas ficam na memória do
  processo; escalar horizontalmente exigiria um intermediário entre
  instâncias (ex.: Redis pub/sub).
- **Plano gratuito do Render.** Com uma placa conectada o serviço fica ativo
  o mês todo (~744 das 750 h gratuitas mensais), e um redeploy derruba as
  conexões (as placas reconectam sozinhas).
- **Certificado do servidor não verificado pela placa.** O firmware usa TLS,
  mas não valida a cadeia de certificados (embarcar a CA raiz custa RAM).
- **Credenciais gravadas manualmente.** O `device_config.py` precisa ser
  copiado para a placa no cadastro; um portal Wi-Fi de configuração no
  primeiro boot seria uma melhoria futura.
