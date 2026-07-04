import os
from pathlib import Path
from typing import Any, Dict

import yaml
from dotenv import dotenv_values
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware

BASE_DIR = Path(__file__).parent
APP_ENV = os.environ.get("APP_ENV", "development")

# The five keys this service manages.
MANAGED_KEYS = {"port", "workers", "debug", "log_level", "api_key"}

# Known aliases: raw source key (case-insensitive, prefix already stripped
# if it had one) -> canonical key.
ALIASES = {
    "num_workers": "workers",
}

app = FastAPI()

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["GET", "OPTIONS"],
    allow_headers=["*"],
)

# ---- Layer 1: hardcoded defaults ---------------------------------------
DEFAULTS: Dict[str, Any] = {
    "port": 8000,
    "workers": 1,
    "debug": False,
    "log_level": "info",
    "api_key": "default-secret-000",
}


def _normalize_key(raw_key: str) -> str:
    """Strip an APP_ prefix (case-insensitive), lowercase, and resolve aliases."""
    key = raw_key.strip()
    if key.upper().startswith("APP_"):
        key = key[4:]
    key = key.lower()
    return ALIASES.get(key, key)


def _load_yaml_layer() -> Dict[str, Any]:
    path = BASE_DIR / f"config.{APP_ENV}.yaml"
    if not path.exists():
        return {}
    with open(path, "r") as f:
        data = yaml.safe_load(f) or {}
    result = {}
    for k, v in data.items():
        result[_normalize_key(k)] = v
    return result


def _load_dotenv_layer() -> Dict[str, Any]:
    path = BASE_DIR / ".env"
    if not path.exists():
        return {}
    raw = dotenv_values(str(path))
    result = {}
    for k, v in raw.items():
        if v is None:
            continue
        result[_normalize_key(k)] = v
    return result


def _load_os_env_layer() -> Dict[str, Any]:
    result = {}
    for k, v in os.environ.items():
        if k.upper().startswith("APP_"):
            result[_normalize_key(k)] = v
        elif k.upper() in ("NUM_WORKERS",):
            result[_normalize_key(k)] = v
    return result


def _coerce(key: str, value: Any) -> Any:
    if key in ("port", "workers"):
        try:
            return int(value)
        except (TypeError, ValueError):
            return value
    if key == "debug":
        if isinstance(value, bool):
            return value
        return str(value).strip().lower() in ("true", "1", "yes", "on")
    # log_level and everything else -> string
    return str(value)


@app.get("/effective-config")
async def effective_config(request: Request):
    config: Dict[str, Any] = {}
    config.update(DEFAULTS)
    config.update(_load_yaml_layer())
    config.update(_load_dotenv_layer())
    config.update(_load_os_env_layer())

    # CLI overrides: repeated ?set=key=value query params, highest precedence.
    set_params = request.query_params.getlist("set")
    for item in set_params:
        if "=" not in item:
            continue
        raw_key, raw_value = item.split("=", 1)
        config[_normalize_key(raw_key)] = raw_value

    # Build the response with exactly the five managed keys, type-coerced.
    response = {}
    for key in ("port", "workers", "debug", "log_level", "api_key"):
        response[key] = _coerce(key, config.get(key))

    # Secret masking: never expose the real api_key.
    response["api_key"] = "****"

    return response


@app.get("/")
async def root():
    return {"status": "ok"}
