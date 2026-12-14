"""
Ponto de entrada da aplicação FastAPI — EscalaEnf.

Serve tanto a API REST (persistência em SQLite via `config.ini` + `paths.py`,
geração 12x36, validação em tempo real, trava de rede `escalas.lock` e
exportações XLSX/CSV/JSON) quanto o front-end leve em HTML5 + CSS3 + JS puro
na rota raiz `/`.
"""

import time
from contextlib import asynccontextmanager, contextmanager
from typing import Iterator

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles

from app.database import (
    COLOR_PRESETS,
    create_tables,
    get_active_config,
    get_connection,
    get_db_path,
    seed_initial_data,
)
from lock_manager import FileLockManager, LOCK_FILENAME, ReadOnlyLockMiddleware
from paths import get_public_dir
from app.schemas import (
    CellUpdatePayload,
    HolidayCreatePayload,
    ScheduleGeneratePayload,
    SectorUpdatePayload,
    ShiftCodeCreatePayload,
    StaffCreatePayload,
    StaffUpdatePayload,
    TrocaCreatePayload,
    VacationCreatePayload,
)
from app.services.exporters import (
    generate_csv_export,
    generate_json_export,
    generate_xlsx_export,
)
from app.services.schedule_engine import (
    TrocaValidationError,
    approve_troca,
    build_schedule_payload,
    compute_member_month_row,
    count_pending_trocas,
    create_troca,
    ensure_month_generated,
    enumerate_year_months_between,
    fetch_holidays_for_month,
    fetch_institution,
    fetch_month_grid,
    fetch_sector,
    fetch_sector_staff,
    fetch_sectors,
    fetch_shift_dictionary,
    find_available_feristas,
    get_days_in_month,
    get_previous_year_month,
    initialize_default_schedules,
    list_trocas,
    regenerate_sector_month,
    reject_troca,
    to_iso_date,
)

PUBLIC_DIR = get_public_dir()

_initial_cfg = get_active_config()
lock_manager = FileLockManager(
    db_path=get_db_path(),
    enable_file_lock=_initial_cfg.implantacao.enable_file_lock,
    lock_timeout_minutes=_initial_cfg.implantacao.lock_timeout_minutes,
)


@contextmanager
def db_session() -> Iterator:
    """Abre e fecha com segurança a conexão SQLite a cada requisição."""
    conn = get_connection()
    try:
        yield conn
    finally:
        conn.close()


@asynccontextmanager
async def lifespan(app_instance: FastAPI):
    """
    Executado na inicialização e encerramento do servidor FastAPI:
    1. Carrega configuração ativa (`config.ini` / `ESCALAS_DB_PATH`) e adquire
       a trava exclusiva de escrita (`escalas.lock`) quando habilitada.
    2. Em modo ESCRITA, cria as tabelas, realiza o seed inicial se o banco
       estiver vazio e materializa as escalas de Outubro a Dezembro/2026.
    3. No encerramento, libera a trava pertencente à sessão atual.
    """
    cfg = get_active_config()
    db_path = get_db_path()
    lock_manager.db_path = db_path
    lock_manager.lock_file = db_path.parent / LOCK_FILENAME
    lock_manager.enable_file_lock = bool(cfg.implantacao.enable_file_lock)
    lock_manager.lock_timeout_minutes = max(1, int(cfg.implantacao.lock_timeout_minutes))

    lock_status = lock_manager.acquire_lock()
    app_instance.state.lock_manager = lock_manager

    if not lock_status.is_read_only:
        with db_session() as conn:
            create_tables(conn)
            seeded = seed_initial_data(conn)
            if seeded:
                initialize_default_schedules(conn)
    try:
        yield
    finally:
        lock_manager.release_lock()


app = FastAPI(
    title="EscalaEnf API",
    description="Backend FastAPI + SQLite para gestão e impressão de escalas de enfermagem.",
    version="1.0.0",
    lifespan=lifespan,
)

# Bloqueia mutações HTTP (423 Locked) quando em modo SOMENTE_LEITURA (trava de rede)
app.add_middleware(ReadOnlyLockMiddleware, lock_manager=lock_manager)
app.state.lock_manager = lock_manager

# Monta os arquivos estáticos (CSS3 e JS puro) a partir de `public/`
app.mount("/static", StaticFiles(directory=str(PUBLIC_DIR)), name="static")


# ============================================================================
# 1. ROTA PRINCIPAL (FRONT-END HTML5 LEVE)
# ============================================================================

@app.get("/", include_in_schema=False)
def serve_frontend() -> FileResponse:
    """Entrega o arquivo HTML5 principal do sistema a partir de `public/`."""
    return FileResponse(PUBLIC_DIR / "index.html")


@app.get("/api/lock-status")
def get_lock_status() -> dict:
    """Retorna o estado atual da trava de escrita (`ESCRITA` ou `SOMENTE_LEITURA`)."""
    return lock_manager.status.to_dict()


# ============================================================================
# 2. BOOTSTRAP INICIAL E DADOS INSTITUCIONAIS
# ============================================================================

@app.get("/api/bootstrap")
def get_bootstrap_data() -> dict:
    """
    Retorna os dados mestres necessários ao carregar a página:
    instituição, mês padrão, lista de setores, dicionário de siglas e paleta de cores.
    """
    with db_session() as conn:
        inst = fetch_institution(conn)
        return {
            "institution": {
                "name": inst["name"],
                "subtitle": inst["subtitle"],
                "documentTitle": inst["documentTitle"],
            },
            "defaultYearMonth": inst["defaultYearMonth"],
            "sectors": fetch_sectors(conn),
            "shiftDictionary": fetch_shift_dictionary(conn),
            "colorPresets": COLOR_PRESETS,
        }


# ============================================================================
# 3. ESCALA MENSAL, GERAÇÃO AUTOMÁTICA E EDIÇÃO DE CÉLULAS
# ============================================================================

@app.get("/api/schedule")
def get_schedule(
    sector_id: str = Query(..., description="ID do setor hospitalar"),
    year_month: str = Query(..., pattern=r"^\d{4}-\d{2}$", description="Mês/Ano YYYY-MM"),
) -> dict:
    """
    Retorna a escala completa de um setor e mês, incluindo validação em tempo real.
    Se o mês ainda não existir no banco, gera automaticamente respeitando a virada 12x36.
    """
    with db_session() as conn:
        if not fetch_sector(conn, sector_id):
            raise HTTPException(status_code=404, detail="Setor não encontrado.")
        return build_schedule_payload(conn, sector_id, year_month)


@app.post("/api/schedule/generate")
def post_generate_schedule(payload: ScheduleGeneratePayload) -> dict:
    """Força a regeneração automática da escala de um setor/mês no banco."""
    with db_session() as conn:
        if not fetch_sector(conn, payload.sectorId):
            raise HTTPException(status_code=404, detail="Setor não encontrado.")
        regenerate_sector_month(conn, payload.sectorId, payload.yearMonth)
        return build_schedule_payload(conn, payload.sectorId, payload.yearMonth)


@app.put("/api/schedule/cell")
def put_update_cell(payload: CellUpdatePayload) -> dict:
    """
    Atualiza o código de turno de uma célula individual ou de um intervalo
    de férias (quando `rangeEnd` é informado) e retorna a escala revalidada.
    """
    with db_session() as conn:
        if not fetch_sector(conn, payload.sectorId):
            raise HTTPException(status_code=404, detail="Setor não encontrado.")

        ensure_month_generated(conn, payload.sectorId, payload.yearMonth)
        days_in_month = get_days_in_month(payload.yearMonth)
        end_day = payload.rangeEnd if (payload.rangeEnd and payload.rangeEnd >= payload.day) else payload.day

        if payload.day < 1 or end_day > days_in_month:
            raise HTTPException(status_code=400, detail="Dia fora do intervalo do mês selecionado.")

        # Verifica se o colaborador existe no setor informado
        staff_row = conn.execute(
            "SELECT id FROM staff WHERE id = ? AND sector_id = ?",
            (payload.staffId, payload.sectorId),
        ).fetchone()
        if not staff_row:
            raise HTTPException(status_code=404, detail="Colaborador não encontrado no setor.")

        # Persiste cada dia do intervalo alterado
        for d in range(payload.day, end_day + 1):
            conn.execute(
                """
                INSERT INTO schedule_entries (sector_id, year_month, staff_id, day, shift_code)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(sector_id, year_month, staff_id, day)
                DO UPDATE SET shift_code = excluded.shift_code
                """,
                (payload.sectorId, payload.yearMonth, payload.staffId, d, payload.shiftCode),
            )
        conn.commit()
        return build_schedule_payload(conn, payload.sectorId, payload.yearMonth)


# ============================================================================
# 4. GESTÃO DE EQUIPE, FÉRIAS E AFASTAMENTOS
# ============================================================================

@app.get("/api/staff")
def get_staff(sector_id: str = Query(...)) -> list:
    """Lista os colaboradores de um setor ordenados por bloco, paridade e função."""
    with db_session() as conn:
        return fetch_sector_staff(conn, sector_id)


@app.post("/api/staff")
def post_create_staff(payload: StaffCreatePayload) -> dict:
    """
    Cadastra um novo colaborador no setor e preenche imediatamente sua linha
    nos meses já materializados do setor (ou no mês ativo informado).
    """
    with db_session() as conn:
        if not fetch_sector(conn, payload.sectorId):
            raise HTTPException(status_code=404, detail="Setor não encontrado.")

        new_id = f"{payload.sectorId}-{int(time.time() * 1000)}"
        parity = "diarista" if payload.group == "lideranca" or payload.regime != "12x36" else payload.baseParity
        eh_ferista_int = 1 if payload.ehFerista else 0

        conn.execute(
            """
            INSERT INTO staff (
                id, sector_id, coren, name, role, schedule_time,
                group_name, base_parity, regime, eh_ferista
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                new_id,
                payload.sectorId,
                payload.coren.strip(),
                payload.name.strip(),
                payload.role,
                payload.scheduleTime.strip(),
                payload.group,
                parity,
                payload.regime,
                eh_ferista_int,
            ),
        )

        # Materializa as células do novo colaborador em todos os meses já abertos do setor
        mat_rows = conn.execute(
            "SELECT year_month FROM generated_months WHERE sector_id = ? ORDER BY year_month ASC",
            (payload.sectorId,),
        ).fetchall()
        target_months = [r["year_month"] for r in mat_rows]
        if payload.yearMonth and payload.yearMonth not in target_months:
            ensure_month_generated(conn, payload.sectorId, payload.yearMonth)
            target_months.append(payload.yearMonth)
            target_months.sort()

        new_member = {
            "id": new_id,
            "sectorId": payload.sectorId,
            "coren": payload.coren.strip(),
            "name": payload.name.strip(),
            "role": payload.role,
            "scheduleTime": payload.scheduleTime.strip(),
            "group": payload.group,
            "baseParity": parity,
            "regime": payload.regime,
            "ehFerista": payload.ehFerista,
            "vacationRanges": [],
        }

        for ym in target_months:
            holiday_days = {h["day"] for h in fetch_holidays_for_month(conn, ym)}
            prev_ym = get_previous_year_month(ym)
            prev_days_count = get_days_in_month(prev_ym)
            prev_grid = fetch_month_grid(conn, payload.sectorId, prev_ym)
            prev_row = prev_grid.get(new_id)
            prev_last = prev_row.get(prev_days_count, "") if prev_row is not None else None

            row_days = compute_member_month_row(new_member, ym, holiday_days, prev_last)
            conn.executemany(
                """
                INSERT OR REPLACE INTO schedule_entries (sector_id, year_month, staff_id, day, shift_code)
                VALUES (?, ?, ?, ?, ?)
                """,
                [(payload.sectorId, ym, new_id, d, code) for d, code in row_days.items()],
            )

        conn.commit()
        return new_member


@app.put("/api/staff/{staff_id}")
def put_update_staff(staff_id: str, payload: StaffUpdatePayload) -> dict:
    """Atualiza os dados cadastrais de um colaborador existente."""
    with db_session() as conn:
        existing = conn.execute("SELECT * FROM staff WHERE id = ?", (staff_id,)).fetchone()
        if not existing:
            raise HTTPException(status_code=404, detail="Colaborador não encontrado.")

        parity = "diarista" if payload.group == "lideranca" or payload.regime != "12x36" else payload.baseParity
        eh_ferista_int = 1 if payload.ehFerista else 0
        conn.execute(
            """
            UPDATE staff
            SET coren = ?, name = ?, role = ?, schedule_time = ?,
                group_name = ?, base_parity = ?, regime = ?, eh_ferista = ?
            WHERE id = ?
            """,
            (
                payload.coren.strip(),
                payload.name.strip(),
                payload.role,
                payload.scheduleTime.strip(),
                payload.group,
                parity,
                payload.regime,
                eh_ferista_int,
                staff_id,
            ),
        )
        conn.commit()
        updated_list = fetch_sector_staff(conn, existing["sector_id"])
        return next(m for m in updated_list if m["id"] == staff_id)


@app.delete("/api/staff/{staff_id}")
def delete_staff(staff_id: str) -> dict:
    """Remove um colaborador e, em cascata, suas férias e marcações na grade."""
    with db_session() as conn:
        existing = conn.execute("SELECT id, name FROM staff WHERE id = ?", (staff_id,)).fetchone()
        if not existing:
            raise HTTPException(status_code=404, detail="Colaborador não encontrado.")
        conn.execute("DELETE FROM staff WHERE id = ?", (staff_id,))
        conn.commit()
        return {"deleted": True, "id": staff_id, "name": existing["name"]}


@app.post("/api/staff/{staff_id}/vacations")
def post_add_vacation(staff_id: str, payload: VacationCreatePayload) -> dict:
    """
    Registra um período de Férias ou Afastamento e aplica imediatamente
    em todos os meses já materializados que cruzem o intervalo informado.
    """
    with db_session() as conn:
        staff_row = conn.execute("SELECT * FROM staff WHERE id = ?", (staff_id,)).fetchone()
        if not staff_row:
            raise HTTPException(status_code=404, detail="Colaborador não encontrado.")

        start_date = payload.startDate
        end_date = payload.endDate if payload.endDate >= start_date else start_date
        vac_id = f"vac-{int(time.time() * 1000)}"

        conn.execute(
            """
            INSERT INTO vacation_ranges (id, staff_id, start_date, end_date, type)
            VALUES (?, ?, ?, ?, ?)
            """,
            (vac_id, staff_id, start_date, end_date, payload.type),
        )

        # Atualiza todos os meses já materializados do setor abrangidos pelo intervalo
        mat_rows = conn.execute(
            "SELECT year_month FROM generated_months WHERE sector_id = ?",
            (staff_row["sector_id"],),
        ).fetchall()
        materialized = {r["year_month"] for r in mat_rows}

        for ym in enumerate_year_months_between(start_date, end_date):
            if ym not in materialized:
                continue
            days_count = get_days_in_month(ym)
            for d in range(1, days_count + 1):
                iso = to_iso_date(ym, d)
                if start_date <= iso <= end_date:
                    conn.execute(
                        """
                        INSERT INTO schedule_entries (sector_id, year_month, staff_id, day, shift_code)
                        VALUES (?, ?, ?, ?, ?)
                        ON CONFLICT(sector_id, year_month, staff_id, day)
                        DO UPDATE SET shift_code = excluded.shift_code
                        """,
                        (staff_row["sector_id"], ym, staff_id, d, payload.type),
                    )

        conn.commit()
        return {
            "id": vac_id,
            "startDate": start_date,
            "endDate": end_date,
            "type": payload.type,
        }


@app.delete("/api/staff/{staff_id}/vacations")
def delete_clear_vacations(staff_id: str) -> dict:
    """
    Limpa todos os períodos de férias/afastamento do colaborador e recalcula
    automaticamente sua linha nos meses já materializados do setor.
    """
    with db_session() as conn:
        staff_row = conn.execute("SELECT * FROM staff WHERE id = ?", (staff_id,)).fetchone()
        if not staff_row:
            raise HTTPException(status_code=404, detail="Colaborador não encontrado.")

        sector_id = staff_row["sector_id"]
        conn.execute("DELETE FROM vacation_ranges WHERE staff_id = ?", (staff_id,))

        member_clean = {
            "id": staff_row["id"],
            "sectorId": sector_id,
            "coren": staff_row["coren"],
            "name": staff_row["name"],
            "role": staff_row["role"],
            "scheduleTime": staff_row["schedule_time"],
            "group": staff_row["group_name"],
            "baseParity": staff_row["base_parity"],
            "regime": staff_row["regime"] if "regime" in staff_row.keys() else "12x36",
            "ehFerista": bool(staff_row["eh_ferista"]) if "eh_ferista" in staff_row.keys() else False,
            "vacationRanges": [],
        }

        mat_rows = conn.execute(
            "SELECT year_month FROM generated_months WHERE sector_id = ? ORDER BY year_month ASC",
            (sector_id,),
        ).fetchall()

        for r in mat_rows:
            ym = r["year_month"]
            holiday_days = {h["day"] for h in fetch_holidays_for_month(conn, ym)}
            prev_ym = get_previous_year_month(ym)
            prev_days_count = get_days_in_month(prev_ym)
            prev_grid = fetch_month_grid(conn, sector_id, prev_ym)
            prev_row = prev_grid.get(staff_id)
            prev_last = prev_row.get(prev_days_count, "") if prev_row is not None else None

            row_days = compute_member_month_row(member_clean, ym, holiday_days, prev_last)
            conn.executemany(
                """
                INSERT OR REPLACE INTO schedule_entries (sector_id, year_month, staff_id, day, shift_code)
                VALUES (?, ?, ?, ?, ?)
                """,
                [(sector_id, ym, staff_id, d, code) for d, code in row_days.items()],
            )

        conn.commit()
        return {"cleared": True, "staffId": staff_id}


# ============================================================================
# 5. REGRAS DO SETOR, FERIADOS E DICIONÁRIO DE SIGLAS
# ============================================================================

@app.put("/api/sectors/{sector_id}")
def put_update_sector(sector_id: str, payload: SectorUpdatePayload) -> dict:
    """Atualiza cobertura mínima (D/N) e nomes/CORENs de assinatura do setor."""
    with db_session() as conn:
        if not fetch_sector(conn, sector_id):
            raise HTTPException(status_code=404, detail="Setor não encontrado.")

        conn.execute(
            """
            UPDATE sectors
            SET min_nurses_day = ?,
                min_techs_day = ?,
                min_nurses_night = ?,
                min_techs_night = ?,
                coordinator_name = ?,
                coordinator_coren = ?,
                manager_name = ?,
                manager_coren = ?
            WHERE id = ?
            """,
            (
                payload.minNursesDay,
                payload.minTechsDay,
                payload.minNursesNight,
                payload.minTechsNight,
                payload.coordinatorName.strip(),
                payload.coordinatorCoren.strip(),
                payload.managerName.strip(),
                payload.managerCoren.strip(),
                sector_id,
            ),
        )
        conn.commit()
        return fetch_sector(conn, sector_id)


@app.get("/api/holidays")
def get_holidays(year_month: str = Query(..., pattern=r"^\d{4}-\d{2}$")) -> list:
    """Retorna os feriados cadastrados para o mês/ano solicitado."""
    with db_session() as conn:
        return fetch_holidays_for_month(conn, year_month)


@app.post("/api/holidays")
def post_add_holiday(payload: HolidayCreatePayload) -> list:
    """Adiciona ou atualiza um feriado em determinado dia do mês."""
    with db_session() as conn:
        days_in_month = get_days_in_month(payload.yearMonth)
        if payload.day < 1 or payload.day > days_in_month:
            raise HTTPException(status_code=400, detail="Dia inválido para o mês selecionado.")

        conn.execute(
            """
            INSERT INTO holidays (year_month, day, name)
            VALUES (?, ?, ?)
            ON CONFLICT(year_month, day)
            DO UPDATE SET name = excluded.name
            """,
            (payload.yearMonth, payload.day, payload.name.strip()),
        )
        conn.commit()
        return fetch_holidays_for_month(conn, payload.yearMonth)


@app.delete("/api/holidays/{year_month}/{day}")
def delete_holiday(year_month: str, day: int) -> list:
    """Remove um feriado do mês/ano informado."""
    with db_session() as conn:
        conn.execute(
            "DELETE FROM holidays WHERE year_month = ? AND day = ?",
            (year_month, day),
        )
        conn.commit()
        return fetch_holidays_for_month(conn, year_month)


@app.get("/api/shift-codes")
def get_shift_codes() -> list:
    """Retorna o dicionário completo de siglas oficiais e personalizadas."""
    with db_session() as conn:
        return fetch_shift_dictionary(conn)


@app.post("/api/shift-codes")
def post_create_shift_code(payload: ShiftCodeCreatePayload) -> dict:
    """Cria uma nova sigla personalizada no dicionário."""
    clean_code = payload.code.strip().upper()
    if not clean_code:
        raise HTTPException(status_code=400, detail="A sigla não pode ser vazia.")

    with db_session() as conn:
        existing = conn.execute(
            "SELECT code FROM shift_codes WHERE UPPER(code) = ?",
            (clean_code,),
        ).fetchone()
        if existing:
            raise HTTPException(
                status_code=409,
                detail=f'A sigla "{clean_code}" já existe no dicionário.',
            )

        preset = next((p for p in COLOR_PRESETS if p["id"] == payload.presetId), COLOR_PRESETS[0])
        max_order_row = conn.execute("SELECT COALESCE(MAX(sort_order), 0) AS m FROM shift_codes").fetchone()
        next_order = (max_order_row["m"] if max_order_row else 0) + 1

        display_code = clean_code[:4] if len(clean_code) > 4 else clean_code
        description = (
            payload.description.strip()
            or "Sigla personalizada cadastrada pela coordenação."
        )

        conn.execute(
            """
            INSERT INTO shift_codes (
                code, display_code, label, description, category,
                counts_toward_coverage, is_twelve_hour, is_strict,
                bg_class, text_class, border_class, swatch_hex, sort_order
            ) VALUES (?, ?, ?, ?, ?, ?, ?, 0, ?, ?, ?, ?, ?)
            """,
            (
                clean_code,
                display_code,
                payload.label.strip(),
                description,
                payload.category,
                1 if payload.countsTowardCoverage else 0,
                1 if payload.isTwelveHour else 0,
                preset["bgClass"],
                preset["textClass"],
                preset["borderClass"],
                preset["swatchHex"],
                next_order,
            ),
        )
        conn.commit()
        return next(d for d in fetch_shift_dictionary(conn) if d["code"] == clean_code)


@app.delete("/api/shift-codes/{code}")
def delete_shift_code(code: str) -> dict:
    """Remove uma sigla personalizada (bloqueia exclusão das 9 siglas oficiais)."""
    with db_session() as conn:
        row = conn.execute(
            "SELECT code, is_strict FROM shift_codes WHERE code = ?",
            (code,),
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Sigla não encontrada.")
        if row["is_strict"]:
            raise HTTPException(
                status_code=400,
                detail="Siglas oficiais do protocolo hospitalar não podem ser removidas.",
            )
        conn.execute("DELETE FROM shift_codes WHERE code = ?", (code,))
        conn.commit()
        return {"deleted": True, "code": code}


# ============================================================================
# 6. EXPORTAÇÕES OFICIAIS (EXCEL .XLSX, CSV E JSON)
# ============================================================================

@app.get("/api/export/xlsx")
def export_xlsx(
    sector_id: str = Query(...),
    year_month: str = Query(..., pattern=r"^\d{4}-\d{2}$"),
) -> Response:
    """Gera e envia o arquivo Excel (.xlsx) formatado pronto para uso ou impressão."""
    with db_session() as conn:
        if not fetch_sector(conn, sector_id):
            raise HTTPException(status_code=404, detail="Setor não encontrado.")
        content = generate_xlsx_export(conn, sector_id, year_month)
        filename = f"escala_{sector_id}_{year_month}.xlsx"
        return Response(
            content=content,
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )


@app.get("/api/export/csv")
def export_csv(
    sector_id: str = Query(...),
    year_month: str = Query(..., pattern=r"^\d{4}-\d{2}$"),
) -> Response:
    """Gera e envia o arquivo CSV UTF-8 com BOM para abertura direta no Excel."""
    with db_session() as conn:
        if not fetch_sector(conn, sector_id):
            raise HTTPException(status_code=404, detail="Setor não encontrado.")
        content = generate_csv_export(conn, sector_id, year_month)
        filename = f"escala_{sector_id}_{year_month}.csv"
        return Response(
            content=content,
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )


@app.get("/api/export/json")
def export_json(
    sector_id: str = Query(...),
    year_month: str = Query(..., pattern=r"^\d{4}-\d{2}$"),
    download: bool = Query(False),
) -> JSONResponse:
    """Retorna o JSON estruturado do mês (para visualização em tela ou download)."""
    with db_session() as conn:
        if not fetch_sector(conn, sector_id):
            raise HTTPException(status_code=404, detail="Setor não encontrado.")
        payload = generate_json_export(conn, sector_id, year_month)
        headers = {}
        if download:
            headers["Content-Disposition"] = (
                f'attachment; filename="escala_{sector_id}_{year_month}.json"'
            )
        return JSONResponse(content=payload, headers=headers)


# ============================================================================
# 7. GESTÃO DE FERISTAS DISPONÍVEIS E CONTROLE DE TROCAS DE PLANTÃO
# ============================================================================

@app.get("/api/schedule/available-feristas")
def get_available_feristas(
    sector_id: str = Query(...),
    year_month: str = Query(..., pattern=r"^\d{4}-\d{2}$"),
    staff_id: str = Query(...),
    day: int = Query(..., ge=1, le=31),
) -> dict:
    """
    Sugere colaboradores feristas (`eh_ferista = True`) da mesma categoria do titular
    que não estejam trabalhando no dia anterior, atual ou seguinte.
    """
    with db_session() as conn:
        if not fetch_sector(conn, sector_id):
            raise HTTPException(status_code=404, detail="Setor não encontrado.")
        try:
            return find_available_feristas(conn, sector_id, year_month, staff_id, day)
        except ValueError as exc:
            raise HTTPException(status_code=404, detail=str(exc))


@app.get("/api/trocas")
def get_trocas(escala_id: str = Query(..., pattern=r"^[a-z0-9-]+::\d{4}-\d{2}$")) -> dict:
    """Lista todas as trocas da escala e o total de solicitações pendentes."""
    with db_session() as conn:
        return {
            "trocas": list_trocas(conn, escala_id),
            "pendingCount": count_pending_trocas(conn, escala_id),
        }


@app.post("/api/trocas", status_code=201)
def post_create_troca(payload: TrocaCreatePayload) -> dict:
    """
    Registra uma nova solicitação de troca de plantão sempre com status PENDENTE.
    Bloqueia funções diferentes ou dobras/violação de descanso do substituto.
    """
    with db_session() as conn:
        try:
            return create_troca(
                conn,
                escala_id=payload.escalaId,
                solicitante_id=payload.solicitanteId,
                substituto_id=payload.substitutoId,
                dia=payload.dia,
                turno_informado=payload.turno,
            )
        except TrocaValidationError as exc:
            raise HTTPException(status_code=400, detail=str(exc))


@app.post("/api/trocas/{troca_id}/aprovar")
def post_approve_troca(troca_id: int) -> dict:
    """
    Aprova uma troca pendente após revalidar função e ausência de dobra,
    atualizando automaticamente a grade e gravando o histórico.
    """
    with db_session() as conn:
        try:
            return approve_troca(conn, troca_id)
        except LookupError as exc:
            raise HTTPException(status_code=404, detail=str(exc))
        except TrocaValidationError as exc:
            raise HTTPException(status_code=400, detail=str(exc))


@app.post("/api/trocas/{troca_id}/recusar")
def post_reject_troca(troca_id: int) -> dict:
    """Recusa uma solicitação de troca pendente sem alterar a grade."""
    with db_session() as conn:
        try:
            return reject_troca(conn, troca_id)
        except LookupError as exc:
            raise HTTPException(status_code=404, detail=str(exc))
        except TrocaValidationError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
