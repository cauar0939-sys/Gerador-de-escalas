"""
Módulo de carregamento e validação de configurações (`config.ini`) para o
sistema local de gestão de escalas hospitalares (FastAPI + SQLite).

Utiliza exclusivamente a biblioteca padrão do Python (`configparser`,
`dataclasses`, `pathlib`, `os`) para garantir portabilidade total, inclusive
em empacotamentos `.exe` (PyInstaller) e execuções em rede Windows (UNC).
"""

from __future__ import annotations

import configparser
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, Optional, Union

DeploymentMode = Literal["SERVIDOR", "PORTATIL"]

DEFAULT_CONFIG_FILENAME = "config.ini"
ENV_DB_PATH_VAR = "ESCALAS_DB_PATH"

DEFAULT_CONFIG_CONTENT = """\
# ==============================================================================
# Arquivo de Configuração — Sistema de Gestão de Escalas Hospitalares
# ==============================================================================
# Este arquivo controla parâmetros de rede, banco de dados SQLite e modo de
# implantação (servidor dedicado da TI ou execução portátil em pasta de rede).
# Caso seja removido, o sistema recriará este arquivo com os valores padrão.

[SERVIDOR]
# Endereço de escuta HTTP (0.0.0.0 permite acesso pela rede local do hospital)
host = 0.0.0.0
# Porta TCP do servidor FastAPI/Uvicorn
port = 8000
# Quando True, abre o navegador automaticamente ao iniciar (recomendado em modo PORTATIL)
open_browser = False

[BANCO_DADOS]
# Caminho do banco SQLite. Aceita caminho relativo local ou caminho de rede UNC
# no Windows (ex: \\\\servidor\\pasta\\escalas.db). Pode ser sobrescrito pela
# variável de ambiente ESCALAS_DB_PATH.
db_path = dados/escalas.db
# Ativa o modo Write-Ahead Logging (WAL) no SQLite para melhor concorrência de leitura
wal_mode = True

[IMPLANTACAO]
# Modo de operação:
#   SERVIDOR -> Execução contínua 24/7 na infraestrutura de TI com acesso simultâneo
#   PORTATIL -> Execução sob demanda (ex: .exe em pasta compartilhada da rede)
modo = SERVIDOR
# Quando True, ativa trava exclusiva de escrita via arquivo .lock (útil em rede SMB/UNC)
enable_file_lock = False
# Tempo limite (em minutos) para considerar uma trava .lock abandonada/expirada
lock_timeout_minutes = 60
"""


@dataclass(frozen=True)
class ServidorConfig:
    """Parâmetros da seção `[SERVIDOR]`."""

    host: str = "0.0.0.0"
    port: int = 8000
    open_browser: bool = False


@dataclass(frozen=True)
class BancoDadosConfig:
    """Parâmetros da seção `[BANCO_DADOS]`."""

    db_path: str = "dados/escalas.db"
    wal_mode: bool = True
    from_env_override: bool = False

    def resolve_path(self, base_dir: Optional[Union[str, Path]] = None) -> Path:
        """
        Resolve o caminho final do arquivo SQLite preservando caminhos UNC
        do Windows (`\\\\servidor\\compartilhamento\\...`) e caminhos absolutos.
        Caminhos relativos são resolvidos a partir de `base_dir` (ou CWD).
        """
        raw = self.db_path.strip()
        if raw.startswith("\\\\") or raw.startswith("//"):
            return Path(raw)

        candidate = Path(raw)
        if candidate.is_absolute():
            return candidate

        root = Path(base_dir) if base_dir is not None else Path.cwd()
        return (root / candidate).resolve()


@dataclass(frozen=True)
class ImplantacaoConfig:
    """Parâmetros da seção `[IMPLANTACAO]`."""

    modo: DeploymentMode = "SERVIDOR"
    enable_file_lock: bool = False
    lock_timeout_minutes: int = 60


@dataclass(frozen=True)
class Config:
    """Objeto raiz tipado contendo todas as configurações carregadas."""

    servidor: ServidorConfig
    banco_dados: BancoDadosConfig
    implantacao: ImplantacaoConfig
    config_file: Path


def ensure_config_file(config_path: Union[str, Path] = DEFAULT_CONFIG_FILENAME) -> Path:
    """
    Garante que o arquivo `config.ini` exista no caminho informado.
    Caso não exista na primeira execução, cria os diretórios pai (se necessário)
    e grava o arquivo padrão em UTF-8.
    """
    path = Path(config_path)
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(DEFAULT_CONFIG_CONTENT, encoding="utf-8")
    return path


def _parse_mode(raw_mode: str) -> DeploymentMode:
    """Valida e normaliza o modo de implantação (`SERVIDOR` ou `PORTATIL`)."""
    normalized = raw_mode.strip().upper()
    if normalized not in ("SERVIDOR", "PORTATIL"):
        raise ValueError(
            f"Valor inválido para [IMPLANTACAO].modo: '{raw_mode}'. "
            "Valores permitidos: SERVIDOR ou PORTATIL."
        )
    return normalized  # type: ignore[return-value]


def load_config(config_path: Union[str, Path] = DEFAULT_CONFIG_FILENAME) -> Config:
    """
    Carrega e valida o arquivo `config.ini`, aplicando fallbacks seguros e
    respeitando a sobrescrita de `db_path` pela variável `ESCALAS_DB_PATH`.
    """
    resolved_ini = ensure_config_file(config_path)

    # interpolation=None evita conflitos caso caminhos/strings possuam '%'
    parser = configparser.ConfigParser(interpolation=None)
    parser.read(resolved_ini, encoding="utf-8")

    # 1. Seção [SERVIDOR]
    host = parser.get("SERVIDOR", "host", fallback="0.0.0.0").strip() or "0.0.0.0"
    port = parser.getint("SERVIDOR", "port", fallback=8000)
    if not (1 <= port <= 65535):
        raise ValueError(f"Porta inválida em [SERVIDOR].port: {port} (esperado 1..65535).")
    open_browser = parser.getboolean("SERVIDOR", "open_browser", fallback=False)

    servidor_cfg = ServidorConfig(
        host=host,
        port=port,
        open_browser=open_browser,
    )

    # 2. Seção [BANCO_DADOS] (com prioridade para a variável de ambiente ESCALAS_DB_PATH)
    ini_db_path = parser.get("BANCO_DADOS", "db_path", fallback="dados/escalas.db").strip()
    env_db_path = os.environ.get(ENV_DB_PATH_VAR, "").strip()
    effective_db_path = env_db_path or ini_db_path or "dados/escalas.db"
    wal_mode = parser.getboolean("BANCO_DADOS", "wal_mode", fallback=True)

    banco_cfg = BancoDadosConfig(
        db_path=effective_db_path,
        wal_mode=wal_mode,
        from_env_override=bool(env_db_path),
    )

    # 3. Seção [IMPLANTACAO]
    raw_mode = parser.get("IMPLANTACAO", "modo", fallback="SERVIDOR")
    modo = _parse_mode(raw_mode)
    enable_file_lock = parser.getboolean("IMPLANTACAO", "enable_file_lock", fallback=False)
    lock_timeout_minutes = parser.getint("IMPLANTACAO", "lock_timeout_minutes", fallback=60)
    if lock_timeout_minutes < 1:
        raise ValueError(
            f"Valor inválido para [IMPLANTACAO].lock_timeout_minutes: {lock_timeout_minutes} "
            "(deve ser >= 1 minuto)."
        )

    implantacao_cfg = ImplantacaoConfig(
        modo=modo,
        enable_file_lock=enable_file_lock,
        lock_timeout_minutes=lock_timeout_minutes,
    )

    return Config(
        servidor=servidor_cfg,
        banco_dados=banco_cfg,
        implantacao=implantacao_cfg,
        config_file=resolved_ini.resolve(),
    )


# Instância pronta para importação direta (ex: `from config_loader import get_config`)
def get_config(config_path: Union[str, Path] = DEFAULT_CONFIG_FILENAME) -> Config:
    """Atalho explícito para carregar a configuração ativa do sistema."""
    return load_config(config_path)
