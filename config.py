from pathlib import Path
import os

BASE_DIR = Path(__file__).resolve().parent

def load_env():
    env_file = BASE_DIR / ".env"
    if not env_file.exists():
        return

    for line in env_file.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue

        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip())

load_env()

KADO_API_URL = os.getenv(
    "KADO_API_URL",
    "https://api.kado.so/v1/chat/completions"
)
KADO_API_KEY = os.getenv("KADO_API_KEY", "")
KADO_MODEL = os.getenv("KADO_MODEL", "kado")
