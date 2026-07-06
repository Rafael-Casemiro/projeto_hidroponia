import time
import machine

class ADS1115:
    def __init__(self, i2c, address=0x48):
        self.i2c = i2c
        self.address = address
        self.temp2 = bytearray(2)

    def _write_register(self, reg, value):
        self.temp2[0] = (value >> 8) & 0xFF
        self.temp2[1] = value & 0xFF
        self.i2c.writeto_mem(self.address, reg, self.temp2)

    def _read_register(self, reg):
        self.i2c.readfrom_mem_into(self.address, reg, self.temp2)
        return (self.temp2[0] << 8) | self.temp2[1]

    def raw_to_v(self, raw):
        # Ganho configurado para ler até 4.096V
        return raw * (4.096 / 32767.0)

    def read(self, channel1=0):
        # Configurações padrão para leitura única
        config = 0x0003 | 0x0100 
        
        # Define o ganho (4.096V)
        config |= 0x0200
        
        # Define o pino de leitura (A0 a A3)
        if channel1 == 0: config |= 0x4000
        elif channel1 == 1: config |= 0x5000
        elif channel1 == 2: config |= 0x6000
        elif channel1 == 3: config |= 0x7000

        # Inicia a conversão
        config |= 0x8000
        self._write_register(0x01, config)

        # Tempo de conversão síncrono padrão
        time.sleep_ms(15)

        # Retorna o resultado
        res = self._read_register(0x00)
        if res > 32767:
            res -= 65536
        return res