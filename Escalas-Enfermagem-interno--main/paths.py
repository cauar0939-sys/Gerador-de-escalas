"""
Módulo centralizado de resolução de caminhos (`paths.py`) para sistema FastAPI + SQLite.

Garante compatibilidade total entre:
1. Ambiente de desenvolvimento (execução direta via `python main.py` / `uvicorn`).
2. Ambiente empacotado em executável único (`.exe`) via `PyInstaller --onefile`.

Separação arquitetural de diretórios:
- `RESOURCE_DIR`: Recursos embutidos e somente leitura (`public/`).
  No modo `--onefile`, aponta para o diretório temporário `sys._MEIPASS`.
- `BASE_DIR`: Diretório externo e gravável ao lado do executável ou raiz do projeto
  (`config.ini`, `dados/escalas.db`, `backups/`). Nunca aponta para `_MEIPASS`.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path


def is_frozen() -> bool:
    """Indica se a aplicação está rodando a partir de um executável PyInstaller."""
    return bool(getattr(sys, "frozen", False))


def _resolve_resource_dir() -> Path:
    """
    Resolve o diretório de recursos somente leitura (`public/`).
    Em PyInstaller `--onefile`, utiliza `sys._MEIPASS`.
    """
    if is_frozen():
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            return Path(meipass).resolve()
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def _resolve_base_dir() -> Path:
    """
    Resolve o diretório base gravável para arquivos persistentes e configurações.
    Em executáveis PyInstaller, aponta sempre para a pasta real do `.exe`,
    jamais para o diretório temporário `_MEIPASS`.
    """
    if is_frozen():
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


# Constantes globais prontas para importação direta
RESOURCE_DIR: Path = _resolve_resource_dir()
BASE_DIR: Path = _resolve_base_dir()


def _is_unc_path(raw_path: str) -> bool:
    """Verifica se a string representa um caminho de rede UNC (ex: `\\\\servidor\\pasta\\...`)."""
    return raw_path.startswith("\\\\") or raw_path.startswith("//")


def get_public_dir() -> Path:
    """Retorna o diretório dos arquivos públicos HTML/CSS/JS embutidos (`RESOURCE_DIR/public`)."""
    return RESOURCE_DIR / "public"


def get_config_path() -> Path:
    """Retorna o caminho externo e gravável do arquivo `config.ini` (`BASE_DIR/config.ini`)."""
    return BASE_DIR / "config.ini"


def get_backups_dir() -> Path:
    """Retorna o diretório de backups garantindo sua existência (`BASE_DIR/backups`)."""
    backups_dir = BASE_DIR / "backups"
    backups_dir.mkdir(parents=True, exist_ok=True)
    return backups_dir


def resolve_db_path(configured_path: str) -> Path:
    """
    Resolve o caminho do banco SQLite a partir do valor configurado:
    - Caminhos de rede UNC (`\\\\servidor\\pasta\\escalas.db`): mantidos intactos.
    - Caminhos absolutos locais (`C:\\dados\\escalas.db` ou `/var/dados/escalas.db`): mantidos intactos.
    - Caminhos relativos (`dados/escalas.db`): resolvidos a partir de `BASE_DIR`.

    Garante que o diretório pai exista (`mkdir(parents=True, exist_ok=True)`).
    """
    raw = configured_path.strip()
    if not raw:
        raise ValueError("O caminho do banco de dados (`configured_path`) não pode ser vazio.")

    if _is_unc_path(raw):
        db_path = Path(raw)
        # Em Windows, garante criação de subpastas internas dentro do compartilhamento UNC
        if os.name == "nt" and db_path.parent != db_path:
            db_path.parent.mkdir(parents=True, exist_ok=True)
        return db_path

    candidate = Path(raw)
    db_path = candidate if candidate.is_absolute() else (BASE_DIR / candidate).resolve()
    db_path.parent.mkdir(parents=True, exist_ok=True)
    return db_path
