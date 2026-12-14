"""
Configuração e fixtures compartilhadas da suíte de testes automatizados.

Garante isolamento total utilizando o banco temporário `tests/test_escalas.db`
(via variável de ambiente `ESCALAS_DB_PATH`), sem nunca alterar `dados/escalas.db`.
"""

import os
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT_DIR = Path(__file__).resolve().parent.parent
TEST_DB_PATH = Path(__file__).resolve().parent / "test_escalas.db"

# Garante que a raiz do projeto esteja no sys.path e aponta o banco para test_escalas.db
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))
os.environ["ESCALAS_DB_PATH"] = str(TEST_DB_PATH)


def _cleanup_test_db() -> None:
    """Remove o banco de teste, arquivos WAL/SHM e eventual trava residual."""
    for suffix in ("", "-wal", "-shm"):
        candidate = Path(f"{TEST_DB_PATH}{suffix}")
        if candidate.exists():
            candidate.unlink()
    lock_candidate = TEST_DB_PATH.parent / "escalas.lock"
    if lock_candidate.exists():
        lock_candidate.unlink()


@pytest.fixture()
def client():
    """
    Fornece um TestClient FastAPI conectado a um banco `test_escalas.db` limpo
    e recém-inicializado a cada teste.
    """
    _cleanup_test_db()
    os.environ["ESCALAS_DB_PATH"] = str(TEST_DB_PATH)

    from app.main import app

    with TestClient(app) as test_client:
        yield test_client

    _cleanup_test_db()


def _find_free_port() -> int:
    """Encontra uma porta TCP livre em localhost para o servidor E2E."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


@pytest.fixture()
def live_server_url():
    """
    Sobe uma instância real do Uvicorn apontando para `test_escalas.db`
    para validação ponta a ponta via Playwright no navegador.
    """
    _cleanup_test_db()
    port = _find_free_port()
    env = os.environ.copy()
    env["ESCALAS_DB_PATH"] = str(TEST_DB_PATH)

    proc = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "uvicorn",
            "app.main:app",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
        ],
        cwd=str(ROOT_DIR),
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )

    base_url = f"http://127.0.0.1:{port}"
    deadline = time.time() + 15
    ready = False
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(f"{base_url}/api/bootstrap", timeout=1) as resp:
                if resp.status == 200:
                    ready = True
                    break
        except Exception:
            time.sleep(0.25)

    if not ready:
        proc.terminate()
        stdout, stderr = proc.communicate(timeout=5)
        raise RuntimeError(
            f"Servidor Uvicorn de teste não respondeu.\nSTDOUT:\n{stdout.decode(errors='ignore')}\nSTDERR:\n{stderr.decode(errors='ignore')}"
        )

    try:
        yield base_url
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=5)
        if proc.stdout:
            proc.stdout.close()
        if proc.stderr:
            proc.stderr.close()
        _cleanup_test_db()
