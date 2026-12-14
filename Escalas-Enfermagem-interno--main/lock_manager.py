"""
Gerenciador de trava exclusiva de escrita via arquivo (`escalas.lock`) para
bancos SQLite hospedados em pastas compartilhadas de rede Windows (SMB/UNC).

Objetivo:
- No modo `SERVIDOR` (`enable_file_lock = False`), permite escrita livre
  sem criar arquivo `.lock`, pois o servidor FastAPI centraliza o acesso.
- No modo `PORTATIL` (`enable_file_lock = True`), garante que apenas uma
  instância do executável tenha permissão de escrita por vez, colocando as
  demais em modo `SOMENTE_LEITURA` e bloqueando mutações HTTP (423 Locked).
"""

from __future__ import annotations

import atexit
import getpass
import json
import logging
import os
import signal
import socket
import tempfile
import threading
import uuid
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Dict, Literal, Optional, Set, Union

logger = logging.getLogger(__name__)

LockMode = Literal["ESCRITA", "SOMENTE_LEITURA"]
WRITE_HTTP_METHODS: Set[str] = {"POST", "PUT", "DELETE", "PATCH"}
LOCK_FILENAME = "escalas.lock"


@dataclass(frozen=True)
class LockOwnerInfo:
    """Metadados gravados dentro do arquivo `escalas.lock`."""

    usuario: str
    maquina: str
    pid: int
    timestamp: str

    def format_since_hhmm(self) -> str:
        """Extrai horário legível (HH:MM) a partir do timestamp ISO 8601."""
        try:
            dt = datetime.fromisoformat(self.timestamp)
            return dt.strftime("%H:%M")
        except ValueError:
            return self.timestamp

    def format_message(self) -> str:
        """Mensagem amigável exibida aos usuários em modo somente leitura."""
        hora = self.format_since_hhmm()
        return f"Em edição por {self.usuario} no computador {self.maquina} desde {hora}"


@dataclass(frozen=True)
class LockStatus:
    """Resultado consolidado da tentativa de aquisição ou consulta da trava."""

    mode: LockMode
    lock_file: Optional[Path]
    holder: Optional[LockOwnerInfo]
    message: str
    expired_previous_lock: bool = False
    permission_error: bool = False

    @property
    def is_read_only(self) -> bool:
        return self.mode == "SOMENTE_LEITURA"

    def to_dict(self) -> Dict[str, Any]:
        """Serialização segura para respostas JSON da API."""
        return {
            "mode": self.mode,
            "readOnly": self.is_read_only,
            "lockFile": str(self.lock_file) if self.lock_file else None,
            "holder": asdict(self.holder) if self.holder else None,
            "message": self.message,
            "expiredPreviousLock": self.expired_previous_lock,
            "permissionError": self.permission_error,
        }


def _safe_get_user() -> str:
    """Obtém o usuário do sistema operacional sem falhar em ambientes restritos."""
    try:
        user = getpass.getuser()
        if user and user.strip():
            return user.strip()
    except Exception:
        pass
    return os.environ.get("USERNAME") or os.environ.get("USER") or "desconhecido"


def _safe_get_hostname() -> str:
    """Obtém o hostname da estação de trabalho com fallback seguro."""
    try:
        host = socket.gethostname()
        if host and host.strip():
            return host.strip()
    except Exception:
        pass
    return os.environ.get("COMPUTERNAME") or os.environ.get("HOSTNAME") or "estacao-local"


def _now_local_iso() -> str:
    """Retorna timestamp ISO 8601 com fuso horário local e precisão de segundos."""
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def _is_lock_expired(timestamp_str: str, timeout_minutes: int) -> bool:
    """
    Avalia se o timestamp da trava ultrapassou `lock_timeout_minutes`.
    Timestamps inválidos ou corrompidos são tratados como expirados para
    evitar travamento permanente do sistema.
    """
    try:
        lock_dt = datetime.fromisoformat(timestamp_str)
    except (TypeError, ValueError):
        return True

    now = datetime.now(lock_dt.tzinfo) if lock_dt.tzinfo is not None else datetime.now()
    elapsed = now - lock_dt
    return elapsed > timedelta(minutes=max(1, timeout_minutes))


class FileLockManager:
    """
    Gerencia o ciclo de vida de `escalas.lock` no mesmo diretório de `escalas.db`.

    Uso típico no startup do FastAPI:
        lock_manager = FileLockManager(
            db_path=db_path,
            enable_file_lock=cfg.implantacao.enable_file_lock,
            lock_timeout_minutes=cfg.implantacao.lock_timeout_minutes,
        )
        status = lock_manager.acquire_lock()
    """

    def __init__(
        self,
        db_path: Union[str, Path],
        enable_file_lock: bool = False,
        lock_timeout_minutes: int = 60,
        register_cleanup_hooks: bool = True,
    ) -> None:
        self.db_path = Path(db_path)
        self.lock_file = self.db_path.parent / LOCK_FILENAME
        self.enable_file_lock = bool(enable_file_lock)
        self.lock_timeout_minutes = max(1, int(lock_timeout_minutes))

        self.usuario = _safe_get_user()
        self.maquina = _safe_get_hostname()
        self.pid = os.getpid()

        self._mutex = threading.RLock()
        self._hooks_registered = False
        self._previous_sigint: Any = None
        self._previous_sigterm: Any = None

        self._status = LockStatus(
            mode="ESCRITA",
            lock_file=self.lock_file if self.enable_file_lock else None,
            holder=None,
            message="Aguardando inicialização da trava.",
        )

        if register_cleanup_hooks:
            self._register_exit_handlers()

    @property
    def status(self) -> LockStatus:
        """Retorna o estado atual da trava de forma thread-safe."""
        with self._mutex:
            return self._status

    @property
    def is_read_only(self) -> bool:
        """Indica se a instância atual está restrita a SOMENTE_LEITURA."""
        with self._mutex:
            return self._status.is_read_only

    def _is_owned_by_current_session(self, info: LockOwnerInfo) -> bool:
        return info.maquina == self.maquina and info.pid == self.pid

    def _read_lock_file(self) -> Optional[LockOwnerInfo]:
        """
        Lê e interpreta `escalas.lock`.
        Retorna `None` se o arquivo não existir ou estiver corrompido/ilegível.
        Lança `PermissionError` ou `OSError` se houver falha de rede/acesso.
        """
        if not self.lock_file.exists():
            return None

        raw_text = self.lock_file.read_text(encoding="utf-8")
        try:
            data = json.loads(raw_text)
        except json.JSONDecodeError:
            logger.warning("Arquivo de trava '%s' corrompido; será substituído.", self.lock_file)
            return None

        if not isinstance(data, dict):
            return None

        try:
            return LockOwnerInfo(
                usuario=str(data.get("usuario", "")).strip() or "desconhecido",
                maquina=str(data.get("maquina", "")).strip() or "desconhecida",
                pid=int(data["pid"]),
                timestamp=str(data.get("timestamp", "")).strip(),
            )
        except (KeyError, TypeError, ValueError):
            return None

    def _write_lock_atomically(self, owner: LockOwnerInfo) -> None:
        """
        Grava `escalas.lock` de forma atômica usando arquivo temporário no mesmo
        diretório seguido de `os.replace`, evitando arquivos truncados na rede.
        """
        parent_dir = self.lock_file.parent
        parent_dir.mkdir(parents=True, exist_ok=True)

        payload = json.dumps(asdict(owner), ensure_ascii=False, indent=2)
        tmp_path: Optional[Path] = None
        try:
            fd, raw_tmp = tempfile.mkstemp(
                prefix=".escalas_lock_",
                suffix=f".{uuid.uuid4().hex[:6]}.tmp",
                dir=str(parent_dir),
            )
            tmp_path = Path(raw_tmp)
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                handle.write(payload)
                handle.flush()
                os.fsync(handle.fileno())

            os.replace(tmp_path, self.lock_file)
            tmp_path = None
        finally:
            if tmp_path is not None and tmp_path.exists():
                try:
                    tmp_path.unlink(missing_ok=True)
                except OSError:
                    pass

    def acquire_lock(self) -> LockStatus:
        """
        Tenta adquirir exclusividade de escrita conforme as regras do modo:
        - `enable_file_lock = False`: retorna `ESCRITA` imediatamente sem `.lock`.
        - `enable_file_lock = True`: avalia `escalas.lock` existente, timeout
          e grava trava atômica ou entra em `SOMENTE_LEITURA`.
        """
        with self._mutex:
            if not self.enable_file_lock:
                self._status = LockStatus(
                    mode="ESCRITA",
                    lock_file=None,
                    holder=None,
                    message="Modo SERVIDOR ativo: trava de arquivo desabilitada (ESCRITA).",
                )
                return self._status

            try:
                existing = self._read_lock_file()
            except (PermissionError, OSError) as exc:
                msg = (
                    f"Não foi possível acessar '{self.lock_file}' na rede "
                    f"({exc}). Sistema iniciado em modo SOMENTE_LEITURA."
                )
                logger.warning(msg)
                self._status = LockStatus(
                    mode="SOMENTE_LEITURA",
                    lock_file=self.lock_file,
                    holder=None,
                    message=msg,
                    permission_error=True,
                )
                return self._status

            expired = False
            if existing is not None and not self._is_owned_by_current_session(existing):
                if not _is_lock_expired(existing.timestamp, self.lock_timeout_minutes):
                    msg = existing.format_message()
                    self._status = LockStatus(
                        mode="SOMENTE_LEITURA",
                        lock_file=self.lock_file,
                        holder=existing,
                        message=msg,
                    )
                    return self._status
                expired = True
                logger.info(
                    "Trava anterior de %s (%s) expirada (> %d min); assumindo escrita.",
                    existing.usuario,
                    existing.maquina,
                    self.lock_timeout_minutes,
                )

            current_owner = LockOwnerInfo(
                usuario=self.usuario,
                maquina=self.maquina,
                pid=self.pid,
                timestamp=_now_local_iso(),
            )

            try:
                self._write_lock_atomically(current_owner)
            except (PermissionError, OSError) as exc:
                msg = (
                    f"Sem permissão de escrita para criar '{self.lock_file}' "
                    f"({exc}). Sistema iniciado em modo SOMENTE_LEITURA."
                )
                logger.warning(msg)
                self._status = LockStatus(
                    mode="SOMENTE_LEITURA",
                    lock_file=self.lock_file,
                    holder=existing,
                    message=msg,
                    permission_error=True,
                )
                return self._status

            msg = (
                "Trava anterior expirada foi substituída. Acesso exclusivo de ESCRITA ativo."
                if expired
                else "Acesso exclusivo de ESCRITA adquirido com sucesso."
            )
            self._status = LockStatus(
                mode="ESCRITA",
                lock_file=self.lock_file,
                holder=current_owner,
                message=msg,
                expired_previous_lock=expired,
            )
            return self._status

    def release_lock(self) -> bool:
        """
        Remove `escalas.lock` com segurança somente se a trava pertencer à
        sessão atual (`maquina` e `pid` correspondentes).
        Retorna `True` se removeu o arquivo, `False` caso contrário.
        """
        with self._mutex:
            if not self.enable_file_lock:
                return False

            try:
                existing = self._read_lock_file()
                if existing is None:
                    return False

                if not self._is_owned_by_current_session(existing):
                    logger.debug(
                        "Trava '%s' pertence a outra sessão (%s / PID %d); preservada.",
                        self.lock_file,
                        existing.maquina,
                        existing.pid,
                    )
                    return False

                self.lock_file.unlink(missing_ok=True)
                return True
            except (PermissionError, OSError) as exc:
                logger.warning(
                    "Falha ao remover trava '%s' durante encerramento: %s",
                    self.lock_file,
                    exc,
                )
                return False

    def _register_exit_handlers(self) -> None:
        """Registra `atexit` e sinais `SIGINT`/`SIGTERM` para limpeza automática."""
        if self._hooks_registered:
            return
        self._hooks_registered = True

        atexit.register(self.release_lock)

        # Registro de sinais só é permitido na thread principal do processo
        if threading.current_thread() is not threading.main_thread():
            return

        for sig_name in ("SIGINT", "SIGTERM"):
            sig = getattr(signal, sig_name, None)
            if sig is None:
                continue
            try:
                previous_handler = signal.getsignal(sig)
                if sig_name == "SIGINT":
                    self._previous_sigint = previous_handler
                else:
                    self._previous_sigterm = previous_handler

                def _make_handler(prev: Any) -> Callable[[int, Any], None]:
                    def _handler(signum: int, frame: Any) -> None:
                        try:
                            self.release_lock()
                        finally:
                            if callable(prev):
                                prev(signum, frame)
                            elif prev == signal.SIG_DFL:
                                signal.signal(signum, signal.SIG_DFL)
                                os.kill(os.getpid(), signum)

                    return _handler

                signal.signal(sig, _make_handler(previous_handler))
            except (OSError, ValueError, RuntimeError):
                # Ignora silenciosamente se o runtime impedir alteração de sinais
                pass


class ReadOnlyLockMiddleware:
    """
    Middleware ASGI compatível com FastAPI/Starlette que bloqueia qualquer
    requisição de escrita (`POST`, `PUT`, `DELETE`, `PATCH`) com HTTP 423 Locked
    quando a instância atual estiver operando em modo `SOMENTE_LEITURA`.

    Exemplo de registro no FastAPI:
        app.add_middleware(ReadOnlyLockMiddleware, lock_manager=lock_manager)
    """

    def __init__(self, app: Any, lock_manager: FileLockManager) -> None:
        self.app = app
        self.lock_manager = lock_manager

    async def __call__(self, scope: Dict[str, Any], receive: Any, send: Any) -> None:
        if scope.get("type") == "http":
            method = str(scope.get("method", "GET")).upper()
            if method in WRITE_HTTP_METHODS and self.lock_manager.is_read_only:
                status = self.lock_manager.status
                body = json.dumps(
                    {
                        "detail": f"Sistema em modo somente leitura. {status.message}",
                        "code": "DATABASE_LOCKED_READ_ONLY",
                        "mode": status.mode,
                        "holder": asdict(status.holder) if status.holder else None,
                    },
                    ensure_ascii=False,
                ).encode("utf-8")

                await send(
                    {
                        "type": "http.response.start",
                        "status": 423,
                        "headers": [
                            (b"content-type", b"application/json; charset=utf-8"),
                            (b"content-length", str(len(body)).encode("ascii")),
                        ],
                    }
                )
                await send(
                    {
                        "type": "http.response.body",
                        "body": body,
                        "more_body": False,
                    }
                )
                return

        await self.app(scope, receive, send)
