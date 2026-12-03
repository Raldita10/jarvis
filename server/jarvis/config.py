"""Configuración leída de variables de entorno o del archivo .env."""
import os
from pathlib import Path

ENV_FILE = Path(__file__).resolve().parent.parent / ".env"
if ENV_FILE.exists():
    for line in ENV_FILE.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip())

STOCKFISH_PATH = os.environ.get("STOCKFISH_PATH", "stockfish")
STOCKFISH_TIME = float(os.environ.get("STOCKFISH_TIME", "0.3"))
OLLAMA_URL = os.environ.get("OLLAMA_URL", "http://localhost:11434")
OLLAMA_MODEL = os.environ.get("OLLAMA_MODEL", "qwen3:8b")
TELEGRAM_TOKEN = os.environ.get("TELEGRAM_TOKEN", "")
TELEGRAM_ALLOWED_USER_ID = int(os.environ.get("TELEGRAM_ALLOWED_USER_ID", "0") or 0)
HOST = os.environ.get("HOST", "0.0.0.0")
PORT = int(os.environ.get("PORT", "8000"))
# Clave para usar Jarvis desde fuera de tu PC: abre la página con ?key=<clave>
ACCESS_KEY = os.environ.get("ACCESS_KEY", "")

# Expedientes de pacientes (se guardan solo en tu PC)
PACIENTES_DB = os.environ.get("PACIENTES_DB") or (str(Path(__file__).resolve().parent.parent / "data" / "pacientes.db"))
# 1 = usar Ollama para ordenar textos sin encabezados claros; 0 = solo reglas
PACIENTES_IA = os.environ.get("PACIENTES_IA", "1") not in ("0", "false", "no", "")
