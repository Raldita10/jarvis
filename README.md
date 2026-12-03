# J.A.R.V.I.S.

Asistente personal estilo Jarvis que corre en tu propia PC: conversa contigo, te escucha
por voz y sigue tus partidas de ajedrez en vivo con la cámara para entrenarte.

> **Juego limpio:** usa los consejos de Stockfish para practicar, estudiar y analizar.
> Usarlos en partidas contra otras personas o en partidas con rating es hacer trampa.

## Cómo funciona

```
Cámara (navegador hoy, Oakley Meta HSTN después)
        │  video en vivo (JPEG ~6 por segundo, WebSocket)
        ▼
Servidor Jarvis en tu PC (Python)
  ├─ lectura del tablero  → detecta cada jugada nueva
  ├─ Stockfish            → mejor jugada en ~0.3 s
  ├─ Ollama (IA local)    → conversación y explicaciones
  └─ bot de Telegram      → chatear con Jarvis desde cualquier lado
        │
        ▼
Respuesta hablada en el navegador (y luego en los lentes)
```

La lectura del tablero no necesita entrenar ningún modelo. Parte de una posición conocida,
endereza la imagen del tablero con las 4 esquinas que marcas una vez, espera a que tu mano
salga de la imagen y mira qué casillas cambiaron. La jugada legal que explica ese cambio es
la que se jugó (incluye capturas, enroques y al paso).

## Instalación en Windows

1. **Python 3.12**: descárgalo de <https://www.python.org/downloads/> y marca
   "Add Python to PATH" al instalar.
2. **Stockfish**: descarga la versión para Windows de <https://stockfishchess.org/download/>
   y descomprímela, por ejemplo en `C:\jarvis\stockfish\`.
3. **Ollama**: instálalo desde <https://ollama.com/download> y en una terminal ejecuta:
   ```
   ollama pull qwen3:8b
   ```
   Con tu RTX 3060 este modelo responde en uno o dos segundos.
4. **Configuración**: en la carpeta `server`, copia `.env.example` como `.env` y pon la ruta
   de `stockfish.exe` que descargaste.
5. **Arrancar**: doble clic en `server\start.bat`. La primera vez tarda unos minutos porque
   instala todo. Cuando veas `Uvicorn running on http://0.0.0.0:8000`, Jarvis está vivo.

## Probarlo

**Con la webcam de la PC:** abre <http://localhost:8000>, pulsa "Cámara", luego
"Calibrar tablero" y toca las 4 esquinas del tablero en orden a1, h1, h8, a8. Pon las piezas
en la posición inicial, aparta la mano y juega. Jarvis te dice la mejor jugada en voz alta
cuando es tu turno.

**Con el iPhone:** el navegador del iPhone solo da acceso a la cámara en páginas `https`.
La forma gratis es un túnel de Cloudflare:

1. Descarga `cloudflared` para Windows de
   <https://developers.cloudflare.com/cloudflare-one/connections/connect-networks/downloads/>.
2. Pon una clave larga en `ACCESS_KEY` dentro de `.env` y reinicia Jarvis.
3. Ejecuta `cloudflared tunnel --url http://localhost:8000`. Te da una dirección
   `https://...trycloudflare.com`.
4. En el iPhone abre esa dirección agregando `?key=TU_CLAVE` al final.

Consejo: apoya el celular en algo fijo, mirando el tablero desde arriba o en diagonal. Si la
cámara se mueve, vuelve a calibrar.

**Telegram (opcional):** crea un bot con @BotFather, pon el token en `TELEGRAM_TOKEN`,
arranca Jarvis y escríbele `/start`. Te responderá con tu id; ponlo en
`TELEGRAM_ALLOWED_USER_ID` y reinicia. Comandos: `/tablero`, `/fen <FEN>`, `/nueva`, o
simplemente escríbele.

## Expedientes de pacientes

Abre <http://localhost:8000/pacientes> (o el botón 🩺 Pacientes en la página principal).

1. **Pega la papelería** (historia clínica, nota de evolución, laboratorios…) y pulsa
   "Organizar y guardar". Jarvis la reparte en secciones: motivo de consulta, padecimiento
   actual, antecedentes, alergias, signos vitales, exploración física, laboratorios,
   diagnósticos, evolución, plan, pronóstico y pendientes.
2. Puedes pegar **varios pacientes juntos** si cada uno empieza con `Cama N`, por ejemplo
   `Cama 1: María López, 54 años, femenino`.
3. Las notas nuevas de la misma cama o el mismo nombre se **unen al mismo expediente**: la
   evolución se va acumulando por fecha y el plan/diagnóstico muestran lo más reciente. La
   papelería original siempre se guarda tal cual.
4. **Busca** por nombre (sin importar acentos ni mayúsculas), por registro o expediente
   (`555123`, `555-123`, `registro 555123`) o por cama (`7` o `cama 7`).
5. Desde la ficha puedes corregir datos, editar secciones, copiar todo el expediente en texto,
   dar de alta o borrar.

Funciona mejor si el texto trae encabezados (`Motivo de consulta:`, `Dx:`, `Plan:`…). Si Ollama
está prendido (`PACIENTES_IA=1`), el modelo local también ordena textos sin encabezados; si no
responde, se usan las reglas. **Todo se queda en tu PC** (`server/data/pacientes.db`, fuera de
git); no se manda nada a internet. Si abres Jarvis desde fuera con el túnel, usa `ACCESS_KEY`.

## Pruebas

```
cd server
.venv\Scripts\python -m pip install pytest
.venv\Scripts\python -m pytest
```

Las pruebas dibujan tableros en perspectiva y verifican que se detecten aperturas, capturas,
enroque y captura al paso, y que el servidor devuelva la sugerencia de Stockfish.

## Limitaciones de esta versión

- La partida debe empezar en la posición inicial (o reiniciarse con un FEN). Si Jarvis se
  pierde, usa "Deshacer" o "Partida nueva".
- Las coronaciones se toman como dama.
- La voz usa el reconocimiento y la síntesis del navegador.

## Lo que sigue

1. **App de iPhone para los Oakley Meta HSTN** con el Wearables Device Access Toolkit de
   Meta: manda el video de los lentes a este servidor y reproduce la voz de Jarvis en sus
   bocinas. Se compila gratis con GitHub Actions y se instala con Sideloadly o AltStore.
2. **Voz local** en la PC (Whisper para entender, una voz sintética para hablar) para que
   todo funcione igual en los lentes.
3. Más habilidades para Jarvis: recordatorios, clima, música, notas.
