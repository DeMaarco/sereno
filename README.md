<p align="center"><img src="web/logo.svg" width="160" alt="Sereno"></p>

# Sereno

Asistente de voz en español que funciona en tu propio PC con Windows. Usa un modelo local (qwen3.5:9b con Ollama), así
que tus datos no salen del ordenador. Solo recurre a Claude cuando hace falta internet, cuando el modelo local falla o
mientras juegas, para dejarle la GPU al juego.

El nombre viene del sereno, que vigilaba el barrio por la noche, guardaba las llaves y cantaba la hora y el tiempo. Se le
llama diciendo «Jarvis».

## Qué hace

- **Briefing de buenos días:** el tiempo, la agenda de hoy por horas, lo que se quedó pendiente ayer y el correo importante.
- **Correo de Gmail en solo lectura:** primero dice lo que importa y del resto solo da la cuenta. Detecta los rechazos
  aunque vengan disfrazados («sin embargo…», «no disponemos de vacantes») y lleva el seguimiento de tus candidaturas.
  Usa IMAP con `BODY.PEEK`, así que no marca nada como leído.
- **Modo partida:** detecta el juego, libera la VRAM, se guarda los avisos hasta que acabas y te resume la sesión por voz.
- **Música y vídeo:** pone en Spotify una canción, un artista o una lista tuya por su nombre, y el último vídeo de un
  canal de YouTube.
- **El PC:** volumen, ventanas, notificaciones de Windows, recordatorios, apagado programado y búsqueda de archivos.
- **Panel web y tablet:** botones, estado y conversación desde el móvil o una tablet de la red local, protegidos con PIN.

## Cómo funciona

```
micrófono ─▶ Vosk (palabra de activación) ─▶ faster-whisper (transcripción)
                                                   │
                                                   ▼
               reglas ◀──── cerebro ────▶ qwen3.5:9b en Ollama (local)
                                │            └─▶ Claude (internet, fallos o partida en curso)
                                ▼
                    herramientas (correo, música, agenda, PC…)
                                │
                                ▼
                       Kokoro (voz) + panel web
```

El modelo responde en JSON con un esquema fijo de herramientas, y el panel ejecuta cada acción. Cuando el modelo se
equivoca de forma conocida, unas reglas le corrigen (por ejemplo, un rechazo leído como «informativo»).

## Medido, no supuesto

Un benchmark propio pasa 117 órdenes reales de voz por el modelo, tres veces cada una:

| Modelo | Acierta la herramienta | Mediana | VRAM |
| --- | --- | --- | --- |
| qwen3.5:9b | 95 % (111/117) | 1,07 s | 5,5 GB |

También se mide cuántos FPS le quita a un juego tener el asistente encendido. Además hay unos 140 tests unitarios:

```
python -m unittest discover -s tests
```

## Puesta en marcha

1. Python 3.12 y `pip install -r requirements.txt`.
2. [Ollama](https://ollama.com) con `ollama pull qwen3.5:9b`.
3. Los modelos en `models/`: `vosk-model-small-es-0.42`, `whisper` y `kokoro`.
4. Copia `panel-config.example.json` a `panel-config.json` y cambia el PIN.
5. Opcional: el [Claude Code CLI](https://claude.com/claude-code) para las consultas a internet, y una contraseña de
   aplicación de Google en `data/correo.json` (`{"usuario": ..., "clave_app": ...}`) para el correo.
6. `Iniciar panel.bat` y abre `http://localhost:8800`.

Todo lo personal (`data/`, `panel-config.json`, los modelos) se queda fuera del repositorio.
