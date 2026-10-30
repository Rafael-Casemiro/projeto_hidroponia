#!/usr/bin/env bash
# Compila app/ em .mpy e envia para o ESP32.
#
# Uso: ./deploy.sh [porta]     (padrão: u0 = /dev/ttyUSB0; ex: a0, /dev/ttyACM0)
#
# boot.py, main.py, device_config.py e secrets.py continuam .py: o
# MicroPython só executa boot.py/main.py como fonte, e os de configuração
# ficam editáveis. O mpy-cross precisa ser da mesma versão do firmware da
# placa — a importação de teste no final acusa se não for.
set -euo pipefail

PORTA="${1:-u0}"
cd "$(dirname "$0")"

for ferramenta in mpy-cross mpremote; do
    if ! command -v "$ferramenta" >/dev/null; then
        echo "Erro: $ferramenta não encontrado (pip install --user $ferramenta)." >&2
        exit 1
    fi
done

echo "==> Compilando app/ com $(mpy-cross --version)"
rm -rf build
find app -name '*.py' | while read -r f; do
    mkdir -p "build/$(dirname "$f")"
    mpy-cross -o "build/${f%.py}.mpy" "$f"
done

echo "==> Removendo .py antigos de app/ na placa ($PORTA)"
# Se ficassem, o import carregaria o .py em vez do .mpy. Feito na própria
# placa para não falhar quando os arquivos já não existem.
mpremote connect "$PORTA" exec "
import os
def limpar(d):
    try:
        itens = os.listdir(d)
    except OSError:
        return
    for n in itens:
        c = d + '/' + n
        if os.stat(c)[0] & 0x4000:
            limpar(c)
        elif n.endswith('.py'):
            os.remove(c)
            print('  removido', c)
limpar('app')
"

echo "==> Enviando build/app e main.py"
mpremote connect "$PORTA" cp -r build/app : + cp main.py :main.py

echo "==> Conferindo se a placa aceita os .mpy"
mpremote connect "$PORTA" exec "
import sys
print('  firmware:', sys.version)
import app.storage
print('  .mpy compatível')
" || {
    echo "Erro: a placa não carregou os .mpy. Instale o mpy-cross da mesma versão do firmware" >&2
    echo "      (ex: pip install --user 'mpy-cross==1.24.1') e rode de novo." >&2
    exit 1
}

echo "==> Reiniciando a placa (acompanhe o log com: mpremote connect $PORTA repl)"
mpremote connect "$PORTA" reset
