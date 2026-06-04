# ======================================================
# IMPORTACIONES
# ======================================================

from machine import Pin, ADC, PWM  # Importa clases para manejar pines digitales, entradas analógicas y PWM del ESP32
import network                      # Módulo para controlar el WiFi del ESP32
import time                         # Módulo para manejar tiempos, pausas y marcas de tiempo
import socket                       # Módulo para crear el servidor web TCP en el ESP32
import dht                          # Módulo para leer el sensor de temperatura/humedad DHT11 o DHT22

try:
    import urequests as requests    # Intenta importar urequests (versión MicroPython para HTTP)
except:
    import requests                 # Si falla, importa requests estándar (para entornos de escritorio/test)

# ======================================================
# CONFIGURACIÓN DEL SISTEMA
# ======================================================

NODO_ID = "nevera01"               # Nombre identificador de este nodo (puede haber varios en la red)

# Activa o desactiva el envío de mensajes por Telegram
TELEGRAM_ENABLED = True            # True = intentar enviar mensajes; False = desactivado por completo

BOT_TOKEN = "8714231259:AAEH3_ta40FIvVWB31YBrHk4R9MOPOKTWHo"  # Token del bot de Telegram (lo da BotFather)
CHAT_ID = "8889804535"             # ID del chat o grupo donde se envían las notificaciones

# Tipo de sensor DHT conectado físicamente al ESP32
TIPO_DHT = "DHT22"                 # Puede ser "DHT11" o "DHT22" según el sensor instalado

# ======================================================
# DEFINICIÓN DE PINES ESP32
# ======================================================

PIN_DHT = 4                        # GPIO4: pin de datos del sensor DHT
PIN_LDR = 34                       # GPIO34: pin analógico para el sensor de luz (LDR/fotorresistencia)
PIN_PUERTA = 18                    # GPIO18: pin digital para detectar si la puerta está abierta o cerrada
PIN_ENERGIA = 19                   # GPIO19: pin digital para detectar si hay energía eléctrica o hay falla
PIN_BUZZER = 27                    # GPIO27: pin para el buzzer de alarma sonora
PIN_LED_AMARILLO = 26              # GPIO26: pin para el LED amarillo (estado de alerta)
PIN_LED_ROJO = 25                  # GPIO25: pin para el LED rojo (estado crítico)
PIN_RELE = 23                      # GPIO23: pin para el relé (activa dispositivos externos, p.ej. compresor)
PIN_SERVO = 13                     # GPIO13: pin para el servomotor (bloqueo físico de puerta)

# ======================================================
# RANGOS DE OPERACIÓN PARA NEVERA HOSPITALARIA
# ======================================================

TEMP_MIN = 2.0                     # Temperatura mínima aceptable en °C (bajo esto hay riesgo de congelación)
TEMP_MAX = 8.0                     # Temperatura máxima aceptable en °C (sobre esto empieza el riesgo)
TEMP_CRITICA = 12.0                # Temperatura en °C donde el riesgo es máximo/crítico (medicamentos en peligro)
HUM_MIN = 40.0                     # Humedad relativa mínima aceptable en %
HUM_MAX = 70.0                     # Humedad relativa máxima aceptable en %
LDR_UMBRAL = 2500                  # Valor ADC a partir del cual se considera que hay demasiada luz en la nevera

# ======================================================
# INTERVALOS DE TIEMPO (en segundos)
# ======================================================

INTERVALO_LECTURA = 3              # Cada cuántos segundos se leen los sensores y se actualizan actuadores
INTERVALO_TELEGRAM = 5             # Cada cuántos segundos se consultan nuevos comandos en Telegram
INTERVALO_RESUMEN_ALERTA = 120     # Cada cuántos segundos se reenvía resumen si el estado sigue en ALERTA/CRITICO
INTERVALO_ERROR_DHT = 60           # Cada cuántos segundos se avisa por Telegram si el sensor DHT no responde

# ======================================================
# INICIALIZACIÓN DE HARDWARE
# ======================================================

# Crea el objeto del sensor DHT según el tipo configurado
if TIPO_DHT.upper() == "DHT22":
    sensor_dht = dht.DHT22(Pin(PIN_DHT))   # Inicializa sensor DHT22 en el pin definido
else:
    sensor_dht = dht.DHT11(Pin(PIN_DHT))   # Inicializa sensor DHT11 si no es DHT22

ldr = ADC(Pin(PIN_LDR))            # Crea objeto ADC para leer el sensor de luz analógico
ldr.atten(ADC.ATTN_11DB)           # Configura atenuación 11dB → rango de lectura 0–3.3V (0–4095 en 12 bits)

puerta = Pin(PIN_PUERTA, Pin.IN, Pin.PULL_UP)      # Pin de entrada con resistencia pull-up para el sensor de puerta
energia = Pin(PIN_ENERGIA, Pin.IN, Pin.PULL_UP)    # Pin de entrada con resistencia pull-up para detectar falla eléctrica
led_amarillo = Pin(PIN_LED_AMARILLO, Pin.OUT)       # Pin de salida para el LED amarillo
led_rojo = Pin(PIN_LED_ROJO, Pin.OUT)               # Pin de salida para el LED rojo
rele = Pin(PIN_RELE, Pin.OUT)                       # Pin de salida para el relé
buzzer = PWM(Pin(PIN_BUZZER))      # Crea objeto PWM en el pin del buzzer (para controlar frecuencia y volumen)
buzzer.duty(0)                     # Apaga el buzzer al inicio (duty cycle = 0 → sin sonido)
servo = PWM(Pin(PIN_SERVO), freq=50)  # Crea objeto PWM para el servo a 50Hz (frecuencia estándar de servomotores)

# ======================================================
# DICCIONARIO DE ESTADO GLOBAL DEL SISTEMA
# ======================================================

estado = {
    "nodo": NODO_ID,               # Nombre del nodo (nevera01, nevera02, etc.)
    "temperatura": 6.0,            # Temperatura actual leída del sensor (°C), valor inicial seguro
    "humedad": 50.0,               # Humedad relativa actual leída del sensor (%), valor inicial seguro
    "luz": 0,                      # Valor crudo del ADC del sensor de luz (0–4095)
    "puerta": "CERRADA",           # Estado de la puerta: "ABIERTA" o "CERRADA"
    "energia": "NORMAL",           # Estado de energía: "NORMAL" o "FALLA"
    "riesgo": 0.0,                 # Nivel de riesgo calculado por lógica difusa (0.0 = sin riesgo, 1.0 = máximo)
    "estado": "NORMAL",            # Estado general del sistema: "NORMAL", "ALERTA" o "CRITICO"
    "dht_ok": False,               # True si el sensor DHT respondió correctamente en la última lectura
    "ip": "SIN IP"                 # Dirección IP actual del ESP32 en la red WiFi
}

# ======================================================
# DICCIONARIO DE MODO MANUAL DE ACTUADORES
# ======================================================

modo_manual = {
    "rele": "AUTO",                # "AUTO" = controlado por el sistema | "ON"/"OFF" = control manual
    "buzzer": "AUTO",              # "AUTO" = controlado por el sistema | "ON"/"OFF" = control manual
    "led_amarillo": "AUTO",        # "AUTO" = controlado por el sistema | "ON"/"OFF" = control manual
    "led_rojo": "AUTO",            # "AUTO" = controlado por el sistema | "ON"/"OFF" = control manual
    "servo": "AUTO"                # "AUTO" = controlado por el sistema | "LOCK"/"OPEN" = control manual
}

# ======================================================
# VARIABLES GLOBALES DE CONTROL DE TIEMPO Y ESTADO
# ======================================================

ultimo_estado = "SIN DATO"        # Guarda el estado anterior para detectar cambios y enviar alerta
ultima_notificacion = 0           # Timestamp del último mensaje de alerta enviado por Telegram
ultimo_error_dht = 0              # Timestamp de la última vez que se notificó fallo del sensor DHT
ultimo_poll_telegram = 0          # Timestamp de la última vez que se consultaron mensajes de Telegram
telegram_offset = 0               # Offset para la API de Telegram (evita procesar mensajes ya leídos)
web_socket = None                 # Socket del servidor web; None si no está activo

# ======================================================
# FUNCIONES GENERALES
# ======================================================

def obtener_ip():
    """Devuelve la IP actual del ESP32 en la red WiFi, o 'SIN IP' si no está conectado."""
    try:
        wlan = network.WLAN(network.STA_IF)    # Obtiene la interfaz WiFi en modo estación (cliente)
        if wlan.isconnected():                 # Verifica si hay conexión activa
            return wlan.ifconfig()[0]          # Retorna el primer dato: la dirección IP
    except:
        pass                                   # Si algo falla, no interrumpe el programa
    return "SIN IP"                            # Retorna texto por defecto si no hay conexión


def url_encode(texto):
    """
    Codifica un texto para que sea seguro enviarlo en una URL (petición GET a Telegram).
    Reemplaza caracteres especiales, espacios y tildes por sus equivalentes URL.
    """
    repl = {
        " ": "%20",   # Espacio → %20
        "\n": "%0A",  # Salto de línea → %0A
        ":": "%3A",   # Dos puntos → %3A
        "/": "%2F",   # Barra → %2F
        "|": "%7C",   # Barra vertical → %7C
        "á": "a", "é": "e", "í": "i", "ó": "o", "ú": "u",   # Vocales con tilde minúsculas → sin tilde
        "Á": "A", "É": "E", "Í": "I", "Ó": "O", "Ú": "U",   # Vocales con tilde mayúsculas → sin tilde
        "ñ": "n", "Ñ": "N",    # Eñe → n
        "°": "%C2%B0",          # Símbolo de grado → codificación UTF-8
        "%": "%25",             # Porcentaje → %25
        ">": "%3E",             # Mayor que → %3E
        "<": "%3C"              # Menor que → %3C
    }
    salida = ""                                # Cadena de salida vacía
    for c in str(texto):                       # Recorre cada carácter del texto
        salida += repl.get(c, c)               # Reemplaza si está en el mapa, si no deja el carácter tal cual
    return salida                              # Retorna el texto codificado


def mover_servo(angulo):
    """
    Mueve el servomotor al ángulo indicado (0° a 180°).
    Calcula el duty cycle equivalente para el SG90:
      - 0°   → duty ≈ 26
      - 180° → duty ≈ 128
    """
    duty = int(26 + (angulo / 180) * 102)   # Fórmula de conversión ángulo → duty (rango 26–128 en PWM 50Hz)
    servo.duty(duty)                         # Aplica el duty cycle calculado al servo


def sonar(freq=1200, t=0.10):
    """
    Hace sonar el buzzer a una frecuencia dada durante un tiempo en segundos.
    Parámetros:
      freq: frecuencia en Hz (1200 = tono medio, 2000 = tono agudo)
      t: duración en segundos
    """
    buzzer.freq(freq)      # Establece la frecuencia del tono
    buzzer.duty(512)       # Activa el buzzer al 50% de duty cycle (512 de 1023 → volumen medio)
    time.sleep(t)          # Espera el tiempo indicado manteniendo el sonido
    buzzer.duty(0)         # Apaga el buzzer al terminar


def apagar_actuadores():
    """Apaga todos los actuadores físicos. Se llama al iniciar o al hacer reset del sistema."""
    led_amarillo.value(0)  # Apaga LED amarillo
    led_rojo.value(0)      # Apaga LED rojo
    rele.value(0)          # Desactiva el relé
    buzzer.duty(0)         # Silencia el buzzer
    mover_servo(0)         # Mueve el servo a posición 0° (desbloqueado/abierto)

# ======================================================
# TELEGRAM - VERIFICACIÓN Y ENVÍO
# ======================================================

def telegram_configurado():
    """
    Verifica si Telegram está correctamente configurado.
    Retorna True solo si:
      - TELEGRAM_ENABLED es True
      - El BOT_TOKEN no es el valor de ejemplo por defecto
      - El CHAT_ID no es el valor de ejemplo por defecto
    """
    return TELEGRAM_ENABLED and BOT_TOKEN != "8714231259:AAEH3_ta40FIvVWB31YBrHk4R9MOPOKTWHo" and CHAT_ID != "8889804535"


def enviar_telegram(msg):
    """
    Envía un mensaje de texto al chat de Telegram configurado.
    Retorna True si el envío fue exitoso, False si hubo error o Telegram no está configurado.
    """
    if not telegram_configurado():    # Si no está configurado, no intenta enviar
        return False
    try:
        # Construye la URL de la API de Telegram con el mensaje codificado para URL
        url = "https://api.telegram.org/bot{}/sendMessage?chat_id={}&text={}".format(
            BOT_TOKEN, CHAT_ID, url_encode(msg)
        )
        r = requests.get(url)                  # Realiza la petición HTTP GET a la API de Telegram
        print("Telegram:", r.status_code)      # Imprime el código de respuesta HTTP (200 = éxito)
        r.close()                              # Cierra la conexión para liberar memoria
        return True                            # Retorna True si no hubo excepciones
    except Exception as e:
        print("Error Telegram:", e)            # Imprime el error en consola si algo falla
        return False                           # Retorna False en caso de error


def texto_estado():
    """Construye y retorna un string con el resumen completo del estado actual del sistema."""
    return (
        "SDH-Nevera01 | Estado actual\n"
        "Nodo: {}\nIP ESP32: {}\nEstado: {}\nTemperatura: {} C\nHumedad: {} %\n"
        "Luz: {}\nPuerta: {}\nEnergia: {}\nRiesgo: {}\nDHT: {}"
    ).format(
        estado["nodo"],                             # Nombre del nodo
        estado["ip"],                               # IP del ESP32
        estado["estado"],                           # Estado general (NORMAL/ALERTA/CRITICO)
        estado["temperatura"],                      # Temperatura actual
        estado["humedad"],                          # Humedad actual
        estado["luz"],                              # Valor de luz del LDR
        estado["puerta"],                           # Estado de la puerta
        estado["energia"],                          # Estado de energía
        estado["riesgo"],                           # Nivel de riesgo calculado
        "OK" if estado["dht_ok"] else "SIN LECTURA"  # Estado del sensor DHT
    )


def aplicar_comando(texto):
    """
    Interpreta un comando recibido por Telegram y ejecuta la acción correspondiente.
    Retorna un string con la respuesta a enviar de vuelta al usuario.
    """
    texto = texto.strip().lower()   # Elimina espacios al inicio/fin y convierte a minúsculas

    # Comandos de ayuda: muestra lista de comandos disponibles
    if texto in ["/start", "/ayuda", "ayuda"]:
        return (
            "SDH-Nevera01 | Comandos\n"
            "/estado\n/reset\n/auto\n"
            "/activar rele on\n/activar rele off\n"
            "/activar buzzer on\n/activar buzzer off\n"
            "/activar servo lock\n/activar servo open\n"
            "/activar led_rojo on\n/activar led_rojo off\n"
            "/activar led_amarillo on\n/activar led_amarillo off"
        )

    # Comando /estado: retorna el texto completo con todos los valores actuales
    if texto == "/estado":
        return texto_estado()

    # Comando /reset: vuelve todos los actuadores a modo AUTO y los apaga
    if texto == "/reset":
        for k in modo_manual:
            modo_manual[k] = "AUTO"   # Restablece cada actuador a modo automático
        apagar_actuadores()           # Apaga físicamente todos los actuadores
        return "Reset aplicado. Sistema en modo automatico."

    # Comando /auto: pone todos los actuadores en modo automático (sin apagarlos físicamente)
    if texto == "/auto":
        for k in modo_manual:
            modo_manual[k] = "AUTO"   # Restablece cada actuador a modo automático
        return "Modo automatico activado."

    # Comando /activar <actuador> <valor>: controla manualmente un actuador específico
    if texto.startswith("/activar"):
        p = texto.split()             # Divide el comando en partes: ["/activar", "rele", "on"]
        if len(p) < 3:                # Si faltan partes, informa el formato correcto
            return "Formato: /activar rele on"

        actuador = p[1]               # Nombre del actuador (p.ej. "rele", "buzzer")
        valor = p[2].upper()          # Valor a aplicar en mayúsculas (ON, OFF, LOCK, OPEN, AUTO)

        # Mapa de alias → clave interna en modo_manual
        mapa = {
            "rele": "rele", "relay": "rele",                    # Alias para el relé
            "buzzer": "buzzer",                                  # Buzzer
            "servo": "servo",                                    # Servomotor
            "led_rojo": "led_rojo", "rojo": "led_rojo",          # LED rojo
            "led_amarillo": "led_amarillo", "amarillo": "led_amarillo"  # LED amarillo
        }

        if actuador not in mapa:                                 # Si el actuador no existe, informa error
            return "Actuador no reconocido."

        if valor not in ["ON", "OFF", "AUTO", "LOCK", "OPEN"]:  # Si el valor no es válido, informa error
            return "Valor no valido. Use ON, OFF, AUTO, LOCK u OPEN."

        modo_manual[mapa[actuador]] = valor   # Aplica el valor al actuador en el diccionario
        aplicar_manual()                      # Ejecuta físicamente el cambio en el hardware
        return "Comando aplicado: {} = {}".format(mapa[actuador], valor)

    # Si el texto no coincide con ningún comando conocido
    return "Comando no reconocido. Use /ayuda."


def consultar_telegram():
    """
    Consulta los mensajes nuevos recibidos en el bot de Telegram (polling).
    Procesa cada mensaje, ejecuta el comando y responde al remitente.
    Usa 'telegram_offset' para no procesar mensajes ya leídos.
    """
    global telegram_offset                      # Necesita modificar la variable global de offset
    if not telegram_configurado():              # Si Telegram no está configurado, sale sin hacer nada
        return
    try:
        # Construye URL para obtener actualizaciones nuevas (a partir del offset actual)
        url = "https://api.telegram.org/bot{}/getUpdates?timeout=1&offset={}".format(BOT_TOKEN, telegram_offset)
        r = requests.get(url)       # Realiza la petición HTTP GET
        data = r.json()             # Convierte la respuesta JSON a diccionario Python
        r.close()                   # Cierra la conexión

        if not data.get("ok"):      # Si la respuesta indica error, sale
            return

        for up in data.get("result", []):              # Itera cada actualización recibida
            telegram_offset = up["update_id"] + 1      # Avanza el offset para no releer este mensaje
            msg = up.get("message", {})                # Extrae el objeto mensaje
            chat = msg.get("chat", {})                 # Extrae el objeto chat (contiene el ID del remitente)

            if str(chat.get("id", "")) != str(CHAT_ID):   # Solo procesa mensajes del chat autorizado
                continue                                    # Ignora mensajes de otros chats

            respuesta = aplicar_comando(msg.get("text", ""))  # Interpreta el texto del mensaje como comando
            enviar_telegram(respuesta)                         # Envía la respuesta de vuelta por Telegram

    except Exception as e:
        print("Error consultando Telegram:", e)   # Imprime cualquier error en consola

# ======================================================
# SENSORES Y LÓGICA DIFUSA
# ======================================================

def leer_sensores():
    """
    Lee todos los sensores físicos y actualiza el diccionario 'estado'.
    Si el DHT falla, marca dht_ok = False sin interrumpir el programa.
    """
    try:
        sensor_dht.measure()                          # Dispara la medición del sensor DHT
        estado["temperatura"] = float(sensor_dht.temperature())  # Guarda temperatura como float
        estado["humedad"] = float(sensor_dht.humidity())         # Guarda humedad como float
        estado["dht_ok"] = True                       # Marca lectura como exitosa
    except Exception as e:
        print("Error leyendo DHT:", e)                # Imprime el error en consola
        estado["dht_ok"] = False                      # Marca lectura como fallida

    try:
        estado["luz"] = int(ldr.read())               # Lee el valor ADC del sensor de luz (0–4095)
    except:
        estado["luz"] = 0                             # Si falla, deja luz en 0

    # Lee el pin de la puerta: 0 = activado (puerta abierta, pull-up), 1 = inactivo (puerta cerrada)
    estado["puerta"] = "ABIERTA" if puerta.value() == 0 else "CERRADA"

    # Lee el pin de energía: 0 = sin energía (falla), 1 = con energía (normal)
    estado["energia"] = "FALLA" if energia.value() == 0 else "NORMAL"

    estado["ip"] = obtener_ip()                       # Actualiza la IP (puede cambiar si el WiFi reconecta)


def mu_temp_alta(t):
    """
    Función de membresía difusa para 'temperatura alta'.
    Retorna un valor entre 0.0 (sin riesgo) y 1.0 (riesgo máximo).
      - Si t <= TEMP_MAX (8°C): sin riesgo → 0.0
      - Si t >= TEMP_CRITICA (12°C): riesgo máximo → 1.0
      - Entre 8°C y 12°C: riesgo proporcional (interpolación lineal)
    """
    if t <= TEMP_MAX:       # Temperatura dentro del rango aceptable
        return 0.0
    if t >= TEMP_CRITICA:   # Temperatura en zona crítica
        return 1.0
    return (t - TEMP_MAX) / (TEMP_CRITICA - TEMP_MAX)   # Riesgo parcial proporcional


def mu_temp_baja(t):
    """
    Función de membresía difusa para 'temperatura baja'.
    Retorna un valor entre 0.0 (sin riesgo) y 1.0 (riesgo máximo).
      - Si t >= TEMP_MIN (2°C): sin riesgo → 0.0
      - Si t <= 0°C: riesgo máximo → 1.0
      - Entre 0°C y 2°C: riesgo proporcional
    """
    if t >= TEMP_MIN:   # Temperatura dentro del rango aceptable
        return 0.0
    if t <= 0:          # Temperatura en o bajo cero (congelación)
        return 1.0
    return (TEMP_MIN - t) / TEMP_MIN   # Riesgo parcial proporcional


def calcular_riesgo():
    """
    Calcula el nivel de riesgo global usando lógica difusa combinando todos los factores.
    Actualiza estado["riesgo"] (0.0–1.0) y estado["estado"] (NORMAL/ALERTA/CRITICO).

    Pesos por factor:
      - Temperatura alta: 55% del riesgo máximo
      - Temperatura baja: 35%
      - Humedad fuera de rango: +18%
      - Puerta abierta: +25%
      - Falla de energía: +45%
      - Exceso de luz: +12%
      - Sensor DHT sin lectura: +10%
    """
    t = estado["temperatura"]      # Temperatura actual
    h = estado["humedad"]          # Humedad actual
    riesgo = 0.0                   # Inicia el riesgo acumulado en cero

    riesgo += mu_temp_alta(t) * 0.55   # Suma contribución de temperatura alta (max 0.55)
    riesgo += mu_temp_baja(t) * 0.35   # Suma contribución de temperatura baja (max 0.35)

    if h < HUM_MIN or h > HUM_MAX:    # Si la humedad está fuera del rango aceptable
        riesgo += 0.18                 # Suma penalización de humedad

    if estado["puerta"] == "ABIERTA": # Si la puerta está abierta
        riesgo += 0.25                 # Suma penalización por puerta abierta

    if estado["energia"] == "FALLA":  # Si hay falla de energía eléctrica
        riesgo += 0.45                 # Suma la penalización más alta (falla crítica)

    if estado["luz"] > LDR_UMBRAL:    # Si hay demasiada luz dentro (nevera abierta o falla de cierre)
        riesgo += 0.12                 # Suma penalización por luz

    if not estado["dht_ok"]:          # Si el sensor DHT no pudo leer
        riesgo += 0.10                 # Suma penalización por sensor sin datos

    # Limita el riesgo máximo a 1.0 y lo redondea a 2 decimales
    estado["riesgo"] = round(min(riesgo, 1.0), 2)

    # Determina el estado global según el nivel de riesgo
    if estado["riesgo"] >= 0.70:
        estado["estado"] = "CRITICO"   # Riesgo alto: situación crítica, acción inmediata
    elif estado["riesgo"] >= 0.40:
        estado["estado"] = "ALERTA"    # Riesgo medio: situación de alerta, vigilar
    else:
        estado["estado"] = "NORMAL"    # Riesgo bajo: todo en orden

# ======================================================
# CONTROL DE ACTUADORES
# ======================================================

def aplicar_automatico():
    """
    Controla los actuadores físicos de forma automática según el estado calculado.
    Solo aplica si los actuadores están en modo AUTO (no manual).
    """
    if estado["estado"] == "NORMAL":
        led_amarillo.value(0)   # Apaga LED amarillo
        led_rojo.value(0)       # Apaga LED rojo
        rele.value(0)           # Desactiva el relé (compresor u otro dispositivo)
        buzzer.duty(0)          # Silencia el buzzer
        mover_servo(0)          # Servo en posición 0° (sin restricción)

    elif estado["estado"] == "ALERTA":
        led_amarillo.value(1)   # Enciende LED amarillo
        led_rojo.value(0)       # Apaga LED rojo
        rele.value(1)           # Activa el relé (refuerza enfriamiento u otra acción)
        mover_servo(45)         # Mueve servo a 45° (posición de precaución)
        sonar(1200, 0.07)       # Emite un pitido corto a 1200 Hz

    elif estado["estado"] == "CRITICO":
        led_amarillo.value(0)   # Apaga LED amarillo
        led_rojo.value(1)       # Enciende LED rojo
        rele.value(1)           # Activa el relé
        mover_servo(90)         # Mueve servo a 90° (posición de bloqueo)
        sonar(2000, 0.12)       # Emite un pitido más largo y agudo a 2000 Hz


def aplicar_manual():
    """
    Aplica los valores manuales sobre los actuadores cuyos modos no sean "AUTO".
    Si un actuador está en "AUTO", esta función no lo toca (lo deja al control automático).
    """
    if modo_manual["rele"] != "AUTO":
        # Activa relé si el modo es ON, lo desactiva en cualquier otro caso
        rele.value(1 if modo_manual["rele"] == "ON" else 0)

    if modo_manual["buzzer"] != "AUTO":
        if modo_manual["buzzer"] == "ON":
            buzzer.freq(1500)      # Establece frecuencia de 1500 Hz para el buzzer
            buzzer.duty(512)       # Activa el buzzer al 50% de duty cycle
        else:
            buzzer.duty(0)         # Apaga el buzzer

    if modo_manual["led_amarillo"] != "AUTO":
        # Enciende LED amarillo si el modo es ON, apaga en caso contrario
        led_amarillo.value(1 if modo_manual["led_amarillo"] == "ON" else 0)

    if modo_manual["led_rojo"] != "AUTO":
        # Enciende LED rojo si el modo es ON, apaga en caso contrario
        led_rojo.value(1 if modo_manual["led_rojo"] == "ON" else 0)

    if modo_manual["servo"] != "AUTO":
        # LOCK u ON = 90° (bloqueado), cualquier otro valor = 0° (abierto)
        mover_servo(90 if modo_manual["servo"] in ["LOCK", "ON"] else 0)

# ======================================================
# SERVIDOR WEB EMBEBIDO EN EL ESP32
# ======================================================

def iniciar_web():
    """
    Crea y configura el servidor web TCP en el puerto 80.
    Permite acceder al dashboard desde cualquier navegador en la red local.
    """
    global web_socket           # Necesita modificar la variable global del socket
    try:
        addr = socket.getaddrinfo("0.0.0.0", 80)[0][-1]   # Obtiene la dirección del servidor (0.0.0.0 = todas las interfaces)
        web_socket = socket.socket()                        # Crea el socket TCP
        web_socket.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)  # Permite reusar el puerto si el ESP32 reinicia
        web_socket.bind(addr)                              # Asocia el socket a la dirección y puerto 80
        web_socket.listen(1)                               # Pone el socket a escuchar (máx 1 conexión en cola)
        web_socket.settimeout(0.1)                         # Timeout corto para no bloquear el loop principal
        print("Página ESP32:", "http://" + obtener_ip())   # Imprime la URL de acceso
    except Exception as e:
        print("No se pudo iniciar web embebida:", e)       # Imprime error si el servidor no pudo iniciar
        web_socket = None                                   # Deja el socket como None para deshabilitarlo


def html():
    """
    Genera y retorna la página HTML completa del dashboard con los valores actuales.
    Incluye: estado visual con color, métricas, información del sistema y botones de control.
    La página se auto-refresca cada 5 segundos con <meta http-equiv='refresh' content='5'>.
    """
    # Selecciona el color del banner según el estado actual
    color = "#1e8e3e"                              # Verde para NORMAL
    if estado["estado"] == "ALERTA": color = "#f9ab00"    # Amarillo para ALERTA
    if estado["estado"] == "CRITICO": color = "#d93025"   # Rojo para CRITICO

    # Retorna el HTML completo con los valores del estado interpolados con %
    return """<!DOCTYPE html><html><head><meta charset='UTF-8'><meta http-equiv='refresh' content='5'>
<title>SDH Nevera01</title><style>
body{font-family:Arial;background:#eef3f8;margin:0;color:#1f2933}header{background:#0b5394;color:white;padding:22px}main{max-width:900px;margin:25px auto}.card{background:white;border-radius:14px;padding:18px;margin:12px;box-shadow:0 4px 14px #bbb}.estado{background:%s;color:white;padding:15px;border-radius:10px;font-weight:bold;font-size:24px;text-align:center}.grid{display:grid;grid-template-columns:repeat(2,1fr);gap:12px}.btn{display:inline-block;background:#0b5394;color:white;padding:12px 18px;border-radius:8px;text-decoration:none;margin:4px}
</style></head><body><header><h1>SDH-Nevera01 - ESP32 Autónomo</h1><p>Dashboard embebido directamente en ESP32</p></header><main>
<div class='card estado'>%s</div><div class='grid'>
<div class='card'><b>Temperatura</b><h2>%s C</h2></div><div class='card'><b>Humedad</b><h2>%s %%</h2></div>
<div class='card'><b>Luz</b><h2>%s</h2></div><div class='card'><b>Riesgo</b><h2>%s</h2></div></div>
<div class='card'><h2>Estado operativo</h2><p><b>Nodo:</b> %s</p><p><b>IP:</b> %s</p><p><b>Puerta:</b> %s</p><p><b>Energía:</b> %s</p><p><b>DHT:</b> %s</p></div>
<div class='card'><h2>Controles</h2><a class='btn' href='/rele/on'>Relé ON</a><a class='btn' href='/rele/off'>Relé OFF</a><a class='btn' href='/buzzer/on'>Buzzer ON</a><a class='btn' href='/buzzer/off'>Buzzer OFF</a><a class='btn' href='/servo/lock'>Servo LOCK</a><a class='btn' href='/servo/open'>Servo OPEN</a><a class='btn' href='/auto'>Auto</a><a class='btn' href='/reset'>Reset</a></div>
</main></body></html>""" % (
        color,                                           # Color del banner de estado
        estado["estado"],                                # Texto del estado (NORMAL/ALERTA/CRITICO)
        estado["temperatura"],                           # Temperatura actual
        estado["humedad"],                               # Humedad actual
        estado["luz"],                                   # Valor de luz
        estado["riesgo"],                                # Nivel de riesgo
        estado["nodo"],                                  # Nombre del nodo
        estado["ip"],                                    # IP del ESP32
        estado["puerta"],                                # Estado de la puerta
        estado["energia"],                               # Estado de energía
        "OK" if estado["dht_ok"] else "SIN LECTURA"     # Estado del sensor DHT
    )


def atender_web():
    """
    Atiende una petición HTTP entrante si hay un cliente conectado.
    Detecta la ruta solicitada (p.ej. /rele/on) y aplica el comando correspondiente.
    Luego envía la página HTML actualizada al navegador.
    Usa timeout corto (0.1s) para no bloquear el loop principal.
    """
    if web_socket is None:   # Si el servidor web no está activo, sale inmediatamente
        return
    try:
        conn, addr = web_socket.accept()    # Acepta la conexión entrante (bloquea hasta timeout)
        req = conn.recv(1024).decode()      # Lee los primeros 1024 bytes de la petición HTTP y decodifica a string

        # Analiza la URL solicitada y aplica el comando correspondiente
        if "GET /rele/on" in req: modo_manual["rele"] = "ON"           # Activa el relé manualmente
        elif "GET /rele/off" in req: modo_manual["rele"] = "OFF"        # Desactiva el relé manualmente
        elif "GET /buzzer/on" in req: modo_manual["buzzer"] = "ON"      # Activa el buzzer manualmente
        elif "GET /buzzer/off" in req: modo_manual["buzzer"] = "OFF"    # Desactiva el buzzer manualmente
        elif "GET /servo/lock" in req: modo_manual["servo"] = "LOCK"    # Bloquea el servo manualmente
        elif "GET /servo/open" in req: modo_manual["servo"] = "OPEN"    # Abre el servo manualmente
        elif "GET /auto" in req:
            for k in modo_manual: modo_manual[k] = "AUTO"              # Pone todos en modo automático
        elif "GET /reset" in req:
            for k in modo_manual: modo_manual[k] = "AUTO"              # Restablece todos a automático
            apagar_actuadores()                                          # Apaga físicamente todos los actuadores

        aplicar_manual()    # Aplica los cambios de modo manual al hardware

        # Envía la cabecera HTTP de respuesta exitosa
        conn.send("HTTP/1.1 200 OK\r\nContent-Type: text/html\r\nConnection: close\r\n\r\n")
        conn.sendall(html())    # Envía el HTML completo del dashboard al navegador
        conn.close()            # Cierra la conexión con el cliente

    except OSError:
        pass                    # El timeout de accept() lanza OSError; se ignora para no bloquear el loop
    except Exception as e:
        print("Error web:", e)  # Imprime cualquier otro error en consola

# ======================================================
# NOTIFICACIONES AUTOMÁTICAS POR TELEGRAM
# ======================================================

def notificar():
    """
    Envía notificaciones automáticas por Telegram cuando:
      1. El estado del sistema cambia (NORMAL → ALERTA, ALERTA → CRITICO, etc.)
      2. El sistema sigue en ALERTA o CRITICO y han pasado INTERVALO_RESUMEN_ALERTA segundos
      3. El sensor DHT lleva más de INTERVALO_ERROR_DHT segundos sin responder
    """
    global ultimo_estado, ultima_notificacion, ultimo_error_dht  # Modifica variables globales de control

    ahora = time.time()   # Obtiene el timestamp actual en segundos

    # Caso 1: El estado cambió respecto al anterior
    if estado["estado"] != ultimo_estado:
        enviar_telegram(
            "ALERTA SDH-Nevera01\nCambio: {} -> {}\nTemperatura: {} C\nHumedad: {} %\nPuerta: {}\nEnergia: {}\nRiesgo: {}\nIP: {}".format(
                ultimo_estado,           # Estado anterior
                estado["estado"],        # Estado nuevo
                estado["temperatura"],   # Temperatura actual
                estado["humedad"],       # Humedad actual
                estado["puerta"],        # Estado de la puerta
                estado["energia"],       # Estado de energía
                estado["riesgo"],        # Nivel de riesgo
                estado["ip"]             # IP del ESP32
            )
        )
        ultimo_estado = estado["estado"]   # Actualiza el estado anterior para la próxima comparación
        ultima_notificacion = ahora         # Registra el tiempo de la última notificación

    # Caso 2: Sigue en ALERTA o CRITICO y ha pasado el intervalo de resumen
    elif estado["estado"] in ["ALERTA", "CRITICO"] and ahora - ultima_notificacion > INTERVALO_RESUMEN_ALERTA:
        enviar_telegram(texto_estado())     # Envía resumen completo del estado actual
        ultima_notificacion = ahora         # Actualiza el tiempo de la última notificación

    # Caso 3: El sensor DHT lleva demasiado tiempo sin leer y no se ha notificado recientemente
    if not estado["dht_ok"] and ahora - ultimo_error_dht > INTERVALO_ERROR_DHT:
        enviar_telegram("AVISO SDH-Nevera01\nSensor DHT sin lectura. Revisar tipo DHT, DATA GPIO4, VCC, GND y pull-up.")
        ultimo_error_dht = ahora            # Actualiza el tiempo del último aviso de error DHT

# ======================================================
# ARRANQUE DEL SISTEMA
# ======================================================

print("Iniciando SDH-Nevera01 - ESP32 autónomo")   # Mensaje de inicio en consola serial

estado["ip"] = obtener_ip()    # Obtiene y guarda la IP actual del ESP32
apagar_actuadores()            # Apaga todos los actuadores para empezar desde un estado seguro
iniciar_web()                  # Inicia el servidor web en el puerto 80

# Si Telegram está configurado, envía un mensaje de arranque con la IP
if telegram_configurado():
    enviar_telegram("SDH-Nevera01 iniciado. IP ESP32: " + estado["ip"])
else:
    print("Telegram desactivado o sin configurar.")   # Informa en consola si Telegram no está listo

# ======================================================
# LOOP PRINCIPAL (se ejecuta indefinidamente)
# ======================================================

while True:
    leer_sensores()        # Lee todos los sensores y actualiza el diccionario 'estado'
    calcular_riesgo()      # Calcula el riesgo difuso y determina el estado global
    aplicar_automatico()   # Controla actuadores en modo automático según el estado
    aplicar_manual()       # Aplica cualquier comando manual pendiente sobre los actuadores
    print(estado)          # Imprime el estado completo en consola serial (útil para depuración)
    notificar()            # Envía alertas por Telegram si corresponde

    # Consulta mensajes nuevos en Telegram cada INTERVALO_TELEGRAM segundos
    if time.time() - ultimo_poll_telegram > INTERVALO_TELEGRAM:
        ultimo_poll_telegram = time.time()   # Actualiza el timestamp de la última consulta
        consultar_telegram()                  # Consulta y procesa comandos recibidos en Telegram

    # Mini-loop de atención web durante INTERVALO_LECTURA segundos
    # Permite atender peticiones HTTP sin dejar de verificar continuamente
    inicio = time.time()                              # Guarda el tiempo de inicio del mini-loop
    while time.time() - inicio < INTERVALO_LECTURA:   # Repite durante 3 segundos (INTERVALO_LECTURA)
        atender_web()                                  # Atiende una petición web si hay alguna
        time.sleep(0.05)                               # Espera 50ms antes de volver a intentar (evita saturar el CPU)