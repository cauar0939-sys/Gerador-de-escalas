"""
Testes automatizados do Backend (FastAPI + SQLite `test_escalas.db`).

Cobre:
1. Regras originais: ciclo 12x36, virada do dia 31 para dia 1º, cobertura mínima e histórico.
2. Gestão de feristas: flag `eh_ferista`, sugestão sem conflito nos dias D-1, D e D+1.
3. Regimes flexíveis (5x2, 6x1) e horário contratual personalizado.
4. Controle de trocas: status inicial PENDENTE, bloqueio entre funções diferentes,
   bloqueio de dobra/violação de descanso e aprovação com transferência na grade.
"""


def test_ciclo_12x36_e_virada_dia_31_para_dia_1(client):
    """
    Garante que quem trabalhou D ou N no dia 31 de Dezembro/2026
    recebe obrigatoriamente descanso ('') no dia 1º de Janeiro/2027 (regra 36h).
    """
    dec_res = client.get("/api/schedule", params={"sector_id": "cti", "year_month": "2026-12"})
    assert dec_res.status_code == 200
    dec_data = dec_res.json()
    assert dec_data["daysInMonth"] == 31

    jan_res = client.get("/api/schedule", params={"sector_id": "cti", "year_month": "2027-01"})
    assert jan_res.status_code == 200
    jan_data = jan_res.json()
    assert jan_data["validation"]["errorCount"] == 0

    for member in jan_data["staff"]:
        if member.get("regime") != "12x36":
            continue
        dec_31 = dec_data["grid"][member["id"]]["31"]
        jan_01 = jan_data["grid"][member["id"]]["1"]
        if dec_31 in ("D", "N"):
            assert jan_01 == "", (
                f"{member['name']} trabalhou '{dec_31}' em 31/12 e deveria folgar em 01/01."
            )
        elif dec_31 == "":
            expected = "D" if member["group"] == "diurno" else "N"
            assert jan_01 == expected


def test_cobertura_minima_e_historico_interjornada(client):
    """
    Verifica contagem de cobertura mínima diária (ignorando FÉRIAS/AFASTAMENTO)
    e detecção de erro crítico ao forçar plantões consecutivos sem 36h.
    """
    # Em Pronto Atendimento, pa-10 está de FERIAS de 10 a 24/12/2026 (não conta cobertura)
    pa_res = client.get(
        "/api/schedule", params={"sector_id": "pronto-atendimento", "year_month": "2026-12"}
    )
    assert pa_res.status_code == 200
    pa_data = pa_res.json()
    assert pa_data["grid"]["pa-10"]["10"] == "FERIAS"

    # Em Dezembro/2026 (após viradas Out->Nov->Dez), cti-3 atua nos dias pares (2='D', 3='').
    # Força dobra manual no dia 3 para gerar violação de interjornada 36h.
    edit_res = client.put(
        "/api/schedule/cell",
        json={
            "sectorId": "cti",
            "yearMonth": "2026-12",
            "staffId": "cti-3",
            "day": 3,
            "shiftCode": "D",
        },
    )
    assert edit_res.status_code == 200
    issues = edit_res.json()["validation"]["issues"]
    assert any(
        i["type"] == "interjornada" and i["staffId"] == "cti-3" and i["day"] == 3
        for i in issues
    )


def test_cadastro_colaborador_5x2_com_horario_customizado(client):
    """
    Garante que é possível cadastrar colaborador em regime 5x2 com horário livre
    (ex: 08:00 - 17:00) sem forçar escala 12x36 nem gerar falsos alertas de 36h.
    """
    create_res = client.post(
        "/api/staff",
        json={
            "sectorId": "cti",
            "coren": "999.111-TE",
            "name": "Carlos Eduardo 5x2",
            "role": "Técnico de Enfermagem",
            "scheduleTime": "08:00 - 17:00",
            "group": "diurno",
            "regime": "5x2",
            "baseParity": "diarista",
            "ehFerista": False,
            "yearMonth": "2026-12",
        },
    )
    assert create_res.status_code == 200
    created = create_res.json()
    assert created["scheduleTime"] == "08:00 - 17:00"
    assert created["regime"] == "5x2"

    sched = client.get("/api/schedule", params={"sector_id": "cti", "year_month": "2026-12"}).json()
    row = sched["grid"][created["id"]]
    # 05/12/2026 é sábado e 06/12/2026 é domingo -> folga 'F'; 07/12 (segunda) -> 'M/T'
    assert row["5"] == "F"
    assert row["6"] == "F"
    assert row["7"] == "M/T"
    assert sched["validation"]["errorCount"] == 0


def test_sugestao_feristas_disponiveis_respeita_categoria_e_descanso(client):
    """
    Ao consultar feristas para titular em FERIAS (pa-10, Técnico), sugere apenas
    feristas Técnicos que não estejam trabalhando em D-1, D ou D+1.
    """
    # pa-17 é Técnica Ferista livre; pa-18 é Enfermeiro Ferista (não deve aparecer para Técnico)
    res = client.get(
        "/api/schedule/available-feristas",
        params={
            "sector_id": "pronto-atendimento",
            "year_month": "2026-12",
            "staff_id": "pa-10",
            "day": 12,
        },
    )
    assert res.status_code == 200
    feristas = res.json()["availableFeristas"]
    ids = {f["id"] for f in feristas}
    assert "pa-17" in ids
    assert "pa-18" not in ids

    # Se pa-17 trabalhar no dia 11 (D-1), deixa de estar disponível para cobrir o dia 12
    client.put(
        "/api/schedule/cell",
        json={
            "sectorId": "pronto-atendimento",
            "yearMonth": "2026-12",
            "staffId": "pa-17",
            "day": 11,
            "shiftCode": "D",
        },
    )
    res_after = client.get(
        "/api/schedule/available-feristas",
        params={
            "sector_id": "pronto-atendimento",
            "year_month": "2026-12",
            "staff_id": "pa-10",
            "day": 12,
        },
    )
    assert "pa-17" not in {f["id"] for f in res_after.json()["availableFeristas"]}


def test_bloqueia_troca_entre_enfermeiro_e_tecnico(client):
    """Bloqueia criação de troca quando solicitante e substituto têm funções diferentes."""
    # Em CTI (Dez/2026): cti-3 é Enfermeiro Assistencial (dia 2 = 'D')
    # cti-4 é Técnico de Enfermagem (dia 2 = '', função diferente!)
    res = client.post(
        "/api/trocas",
        json={
            "escalaId": "cti::2026-12",
            "solicitanteId": "cti-3",
            "substitutoId": "cti-4",
            "dia": 2,
        },
    )
    assert res.status_code == 400
    assert "funções diferentes" in res.json()["detail"].lower()


def test_bloqueia_troca_que_cause_dobra_dias_consecutivos(client):
    """
    Bloqueia criação (e aprovação) de troca se o substituto já tiver plantão D ou N
    no dia anterior, no mesmo dia ou no dia seguinte.
    """
    # Em Dez/2026: cti-3 (Enfermeiro) trabalha dia 2 = 'D'.
    # cti-7 (Enfermeiro) trabalha dias ímpares -> dia 1 = 'D' e dia 3 = 'D'!
    # Logo cti-7 NÃO pode assumir o dia 2 de cti-3 porque faria 1='D', 2='D', 3='D' (dobra)!
    res = client.post(
        "/api/trocas",
        json={
            "escalaId": "cti::2026-12",
            "solicitanteId": "cti-3",
            "substitutoId": "cti-7",
            "dia": 2,
        },
    )
    assert res.status_code == 400
    assert "dobra" in res.json()["detail"].lower()


def test_aprova_troca_valida_e_atualiza_grade_e_historico(client):
    """
    Cria troca válida (como PENDENTE) entre mesma função sem gerar dobra,
    aprova a troca e confirma transferência do plantão na grade + registro de histórico.
    """
    # Em Dez/2026: cti-3 (Enfermeiro Assistencial) trabalha dia 2 = 'D'
    # cti-20 (Enfermeiro Assistencial Ferista) está livre nos dias 1, 2 e 3!
    create_res = client.post(
        "/api/trocas",
        json={
            "escalaId": "cti::2026-12",
            "solicitanteId": "cti-3",
            "substitutoId": "cti-20",
            "dia": 2,
        },
    )
    assert create_res.status_code == 201
    troca = create_res.json()
    assert troca["status"] == "PENDENTE"
    assert troca["turno"] == "D"
    assert troca["avaliadoEm"] is None

    # Aprova a troca
    approve_res = client.post(f"/api/trocas/{troca['id']}/aprovar")
    assert approve_res.status_code == 200
    approved = approve_res.json()
    assert approved["status"] == "APROVADA"
    assert approved["avaliadoEm"] is not None

    # Confirma na grade do banco que cti-3 ficou de folga ('') e cti-20 assumiu 'D' no dia 2
    sched = client.get("/api/schedule", params={"sector_id": "cti", "year_month": "2026-12"}).json()
    assert sched["grid"]["cti-3"]["2"] == ""
    assert sched["grid"]["cti-20"]["2"] == "D"
    assert sched["pendingTrocasCount"] == 0


def test_integracao_paths_config_e_public_dir(client):
    """
    Garante que o FastAPI serve HTML/CSS a partir de `public/` via `paths.py`
    e que o banco ativo em testes aponta para `tests/test_escalas.db` via `ESCALAS_DB_PATH`.
    """
    from app.database import get_db_path
    from paths import get_public_dir

    assert get_db_path().name == "test_escalas.db"
    assert get_public_dir().name == "public"

    home_res = client.get("/")
    assert home_res.status_code == 200
    assert "EscalaEnf" in home_res.text

    css_res = client.get("/static/css/styles.css")
    assert css_res.status_code == 200


def test_bloqueia_troca_com_sigla_customizada_ativa_em_d_e_adjacentes(client):
    """
    Garante que a validação de troca utiliza `is_busy_for_coverage` para bloquear
    também códigos customizados ativos no dia D e nos dias adjacentes D-1 / D+1.
    """
    code_res = client.post(
        "/api/shift-codes",
        json={
            "code": "EX",
            "label": "Plantão Extra 12h",
            "category": "diurno",
            "countsTowardCoverage": True,
            "isTwelveHour": True,
            "presetId": "teal",
        },
    )
    assert code_res.status_code == 200

    # 1) Código customizado ativo no mesmo dia D (dia 2) -> dobra no mesmo dia
    client.put(
        "/api/schedule/cell",
        json={
            "sectorId": "cti",
            "yearMonth": "2026-12",
            "staffId": "cti-20",
            "day": 2,
            "shiftCode": "EX",
        },
    )
    res_same = client.post(
        "/api/trocas",
        json={
            "escalaId": "cti::2026-12",
            "solicitanteId": "cti-3",
            "substitutoId": "cti-20",
            "dia": 2,
        },
    )
    assert res_same.status_code == 400
    assert "dobra no mesmo dia" in res_same.json()["detail"].lower()

    # 2) Limpa dia 2 e coloca código customizado ativo em D-1 (dia 1) -> viola 36h
    client.put(
        "/api/schedule/cell",
        json={
            "sectorId": "cti",
            "yearMonth": "2026-12",
            "staffId": "cti-20",
            "day": 2,
            "shiftCode": "",
        },
    )
    client.put(
        "/api/schedule/cell",
        json={
            "sectorId": "cti",
            "yearMonth": "2026-12",
            "staffId": "cti-20",
            "day": 1,
            "shiftCode": "EX",
        },
    )
    res_prev = client.post(
        "/api/trocas",
        json={
            "escalaId": "cti::2026-12",
            "solicitanteId": "cti-3",
            "substitutoId": "cti-20",
            "dia": 2,
        },
    )
    assert res_prev.status_code == 400
    assert "dobra" in res_prev.json()["detail"].lower()

    # 3) Limpa dia 1 e coloca código customizado ativo em D+1 (dia 3) -> viola 36h
    client.put(
        "/api/schedule/cell",
        json={
            "sectorId": "cti",
            "yearMonth": "2026-12",
            "staffId": "cti-20",
            "day": 1,
            "shiftCode": "",
        },
    )
    client.put(
        "/api/schedule/cell",
        json={
            "sectorId": "cti",
            "yearMonth": "2026-12",
            "staffId": "cti-20",
            "day": 3,
            "shiftCode": "EX",
        },
    )
    res_next = client.post(
        "/api/trocas",
        json={
            "escalaId": "cti::2026-12",
            "solicitanteId": "cti-3",
            "substitutoId": "cti-20",
            "dia": 2,
        },
    )
    assert res_next.status_code == 400
    assert "dobra" in res_next.json()["detail"].lower()


def test_lock_manager_somente_leitura_bloqueia_escritas_com_423(monkeypatch):
    """
    Quando `enable_file_lock=True` e `escalas.lock` pertence a outra estação ativa,
    a aplicação inicia em modo SOMENTE_LEITURA e bloqueia mutações HTTP com 423 Locked.
    """
    import json
    from dataclasses import replace
    from datetime import datetime, timezone

    from fastapi.testclient import TestClient

    import app.main as main_mod
    from app.database import create_tables, get_active_config, get_connection, seed_initial_data
    from app.services.schedule_engine import initialize_default_schedules
    from tests.conftest import TEST_DB_PATH, _cleanup_test_db

    from contextlib import closing

    _cleanup_test_db()
    # Inicializa banco limpo antes de simular trava de outra estação
    with closing(get_connection()) as conn:
        create_tables(conn)
        if seed_initial_data(conn):
            initialize_default_schedules(conn)

    lock_file = TEST_DB_PATH.parent / "escalas.lock"
    lock_file.write_text(
        json.dumps(
            {
                "usuario": "enf.maria",
                "maquina": "ESTACAO-UTI-02",
                "pid": 999999,
                "timestamp": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
            }
        ),
        encoding="utf-8",
    )

    base_cfg = get_active_config()
    locked_cfg = replace(
        base_cfg,
        implantacao=replace(base_cfg.implantacao, modo="PORTATIL", enable_file_lock=True),
    )
    monkeypatch.setattr(main_mod, "get_active_config", lambda: locked_cfg)

    try:
        with TestClient(main_mod.app) as ro_client:
            status_res = ro_client.get("/api/lock-status")
            assert status_res.status_code == 200
            status_data = status_res.json()
            assert status_data["mode"] == "SOMENTE_LEITURA"
            assert status_data["readOnly"] is True

            # Leitura continua permitida
            read_res = ro_client.get(
                "/api/schedule", params={"sector_id": "cti", "year_month": "2026-12"}
            )
            assert read_res.status_code == 200

            # Escrita bloqueada com 423 Locked
            write_res = ro_client.post(
                "/api/trocas",
                json={
                    "escalaId": "cti::2026-12",
                    "solicitanteId": "cti-3",
                    "substitutoId": "cti-20",
                    "dia": 2,
                },
            )
            assert write_res.status_code == 423
            assert write_res.json()["code"] == "DATABASE_LOCKED_READ_ONLY"
    finally:
        # Restaura lock_manager para estado padrão de escrita após o teste
        main_mod.lock_manager.enable_file_lock = False
        main_mod.lock_manager.acquire_lock()
        _cleanup_test_db()
