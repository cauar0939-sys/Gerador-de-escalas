"""
Motor de Escala 12x36, Calendário e Validador Operacional (Backend).

Toda a regra de negócio antes presente no protótipo React (`App.tsx`) fica
centralizada aqui em Python para garantir consistência única para todos os
usuários da rede interna:
- Geração determinística de escalas (Liderança diarista + Assistencial 12x36)
- Continuidade automática na virada do mês (último dia do mês anterior -> dia 1º)
- Preservação de férias e afastamentos programados
- Auditoria em tempo real: interjornada 36h, presença de enfermeiro e cobertura mínima
"""

import calendar
import datetime
import sqlite3
from typing import Dict, List, Optional, Tuple

WEEKDAY_INITIALS = ("D", "S", "T", "Q", "Q", "S", "S")
MONTH_NAMES = (
    "Janeiro",
    "Fevereiro",
    "Março",
    "Abril",
    "Maio",
    "Junho",
    "Julho",
    "Agosto",
    "Setembro",
    "Outubro",
    "Novembro",
    "Dezembro",
)

GROUP_ORDER = {"lideranca": 0, "diurno": 1, "noturno": 2}
PARITY_ORDER = {"diarista": 0, "impar": 1, "par": 2}
ROLE_ORDER = {
    "Enfermeiro RT": 0,
    "Coordenador": 1,
    "Enfermeiro Assistencial": 2,
    "Técnico de Enfermagem": 3,
}


# ============================================================================
# 1. FUNÇÕES AUXILIARES DE CALENDÁRIO
# ============================================================================

def parse_year_month(year_month: str) -> Tuple[int, int]:
    """Extrai (ano, mês) de uma string no formato YYYY-MM."""
    year_str, month_str = year_month.split("-")
    return int(year_str), int(month_str)


def format_year_month(year: int, month: int) -> str:
    """Formata (ano, mês) para YYYY-MM."""
    return f"{year:04d}-{month:02d}"


def get_days_in_month(year_month: str) -> int:
    """Retorna a quantidade exata de dias do mês (28, 29, 30 ou 31)."""
    year, month = parse_year_month(year_month)
    return calendar.monthrange(year, month)[1]


def get_weekday_index(year_month: str, day: int) -> int:
    """
    Retorna o índice do dia da semana compatível com o calendário da tabela:
    0 = Domingo, 1 = Segunda, ..., 6 = Sábado.
    """
    year, month = parse_year_month(year_month)
    # Em Python, weekday() retorna 0=Seg ... 5=Sáb, 6=Dom. Somando 1 mod 7 alinhamos Dom=0.
    return (datetime.date(year, month, day).weekday() + 1) % 7


def get_previous_year_month(year_month: str) -> str:
    """Calcula o mês anterior no formato YYYY-MM."""
    year, month = parse_year_month(year_month)
    if month == 1:
        return format_year_month(year - 1, 12)
    return format_year_month(year, month - 1)


def get_next_year_month(year_month: str) -> str:
    """Calcula o próximo mês no formato YYYY-MM."""
    year, month = parse_year_month(year_month)
    if month == 12:
        return format_year_month(year + 1, 1)
    return format_year_month(year, month + 1)


def to_iso_date(year_month: str, day: int) -> str:
    """Monta a data ISO YYYY-MM-DD para comparação com períodos de férias."""
    return f"{year_month}-{day:02d}"


def format_month_year_label(year_month: str) -> str:
    """Formata YYYY-MM para exibição amigável em português (ex: Dezembro / 2026)."""
    year, month = parse_year_month(year_month)
    return f"{MONTH_NAMES[month - 1]} / {year}"


def enumerate_year_months_between(start_date: str, end_date: str) -> List[str]:
    """Lista todos os meses YYYY-MM tocados por um intervalo de datas ISO."""
    start_ym = start_date[:7]
    end_ym = end_date[:7]
    if not start_ym or not end_ym or start_ym > end_ym:
        return []
    months: List[str] = []
    cursor = start_ym
    for _ in range(36):
        if cursor > end_ym:
            break
        months.append(cursor)
        cursor = get_next_year_month(cursor)
    return months


# ============================================================================
# 2. CONSULTAS ESTRUTURADAS NO BANCO SQLITE
# ============================================================================

def fetch_institution(conn: sqlite3.Connection) -> dict:
    """Busca os dados institucionais e o mês padrão do sistema."""
    row = conn.execute(
        "SELECT name, subtitle, document_title, default_year_month FROM institution_config WHERE id = 1"
    ).fetchone()
    if not row:
        return {
            "name": "Hospital",
            "subtitle": "Enfermagem",
            "documentTitle": "ESCALA DE TRABALHO MENSAL - ENFERMAGEM",
            "defaultYearMonth": "2026-12",
        }
    return {
        "name": row["name"],
        "subtitle": row["subtitle"],
        "documentTitle": row["document_title"],
        "defaultYearMonth": row["default_year_month"],
    }


def _row_to_sector(row: sqlite3.Row) -> dict:
    """Converte uma linha da tabela `sectors` para o formato camelCase do schema."""
    return {
        "id": row["id"],
        "name": row["name"],
        "dividerLabel": row["divider_label"],
        "minNursesDay": row["min_nurses_day"],
        "minTechsDay": row["min_techs_day"],
        "minNursesNight": row["min_nurses_night"],
        "minTechsNight": row["min_techs_night"],
        "coordinatorName": row["coordinator_name"],
        "coordinatorCoren": row["coordinator_coren"],
        "managerName": row["manager_name"],
        "managerCoren": row["manager_coren"],
    }


def fetch_sectors(conn: sqlite3.Connection) -> List[dict]:
    """Retorna todos os setores cadastrados na ordem institucional."""
    rows = conn.execute("SELECT * FROM sectors ORDER BY sort_order ASC, name ASC").fetchall()
    return [_row_to_sector(r) for r in rows]


def fetch_sector(conn: sqlite3.Connection, sector_id: str) -> Optional[dict]:
    """Retorna um único setor pelo seu ID."""
    row = conn.execute("SELECT * FROM sectors WHERE id = ?", (sector_id,)).fetchone()
    return _row_to_sector(row) if row else None


def fetch_shift_dictionary(conn: sqlite3.Connection) -> List[dict]:
    """Retorna todas as siglas oficiais e personalizadas ordenadas."""
    rows = conn.execute("SELECT * FROM shift_codes ORDER BY sort_order ASC, code ASC").fetchall()
    return [
        {
            "code": r["code"],
            "displayCode": r["display_code"],
            "label": r["label"],
            "description": r["description"],
            "category": r["category"],
            "countsTowardCoverage": bool(r["counts_toward_coverage"]),
            "isTwelveHour": bool(r["is_twelve_hour"]),
            "isStrict": bool(r["is_strict"]),
            "bgClass": r["bg_class"],
            "textClass": r["text_class"],
            "borderClass": r["border_class"],
            "swatchHex": r["swatch_hex"],
        }
        for r in rows
    ]


def fetch_holidays_for_month(conn: sqlite3.Connection, year_month: str) -> List[dict]:
    """Lista os feriados cadastrados para o mês/ano informado."""
    rows = conn.execute(
        "SELECT day, name FROM holidays WHERE year_month = ? ORDER BY day ASC",
        (year_month,),
    ).fetchall()
    return [{"day": r["day"], "name": r["name"]} for r in rows]


def fetch_sector_staff(conn: sqlite3.Connection, sector_id: str) -> List[dict]:
    """
    Carrega os colaboradores de um setor com seus períodos de férias/afastamento
    e aplica a ordenação oficial: Liderança -> Diurno -> Noturno, Ímpar -> Par,
    e hierarquia de função.
    """
    staff_rows = conn.execute(
        "SELECT rowid, * FROM staff WHERE sector_id = ? ORDER BY rowid ASC",
        (sector_id,),
    ).fetchall()

    vac_rows = conn.execute(
        """
        SELECT vr.*
        FROM vacation_ranges vr
        JOIN staff s ON s.id = vr.staff_id
        WHERE s.sector_id = ?
        ORDER BY vr.start_date ASC
        """,
        (sector_id,),
    ).fetchall()

    vac_by_staff: Dict[str, List[dict]] = {}
    for vr in vac_rows:
        vac_by_staff.setdefault(vr["staff_id"], []).append(
            {
                "id": vr["id"],
                "startDate": vr["start_date"],
                "endDate": vr["end_date"],
                "type": vr["type"],
            }
        )

    staff_list = [
        {
            "id": r["id"],
            "sectorId": r["sector_id"],
            "coren": r["coren"],
            "name": r["name"],
            "role": r["role"],
            "scheduleTime": r["schedule_time"],
            "group": r["group_name"],
            "baseParity": r["base_parity"],
            "regime": r["regime"] if "regime" in r.keys() else ("diarista" if r["group_name"] == "lideranca" else "12x36"),
            "ehFerista": bool(r["eh_ferista"]) if "eh_ferista" in r.keys() else False,
            "vacationRanges": vac_by_staff.get(r["id"], []),
            "_rowid": r["rowid"],
        }
        for r in staff_rows
    ]

    # Ordenação oficial: Liderança (0) -> Assistencial Titular (1) -> Equipe Volante / Feristas (2)
    staff_list.sort(
        key=lambda m: (
            0 if m["group"] == "lideranca" else (2 if m["ehFerista"] else 1),
            GROUP_ORDER.get(m["group"], 99),
            PARITY_ORDER.get(m["baseParity"], 99),
            ROLE_ORDER.get(m["role"], 99),
            m["_rowid"],
        )
    )
    for m in staff_list:
        m.pop("_rowid", None)

    return staff_list


def fetch_month_grid(
    conn: sqlite3.Connection, sector_id: str, year_month: str
) -> Dict[str, Dict[int, str]]:
    """Retorna a matriz {staff_id: {day_int: shift_code}} persistida no banco."""
    rows = conn.execute(
        """
        SELECT staff_id, day, shift_code
        FROM schedule_entries
        WHERE sector_id = ? AND year_month = ?
        """,
        (sector_id, year_month),
    ).fetchall()
    grid: Dict[str, Dict[int, str]] = {}
    for r in rows:
        grid.setdefault(r["staff_id"], {})[int(r["day"])] = r["shift_code"]
    return grid


# ============================================================================
# 3. MOTOR DETERMINÍSTICO DE GERAÇÃO DE ESCALA (VIRADA DE MÊS 12x36)
# ============================================================================

def compute_member_month_row(
    member: dict,
    year_month: str,
    holiday_days: set,
    prev_last_shift: Optional[str],
) -> Dict[int, str]:
    """
    Calcula os códigos diários (1..days_in_month) para um colaborador:
    1. Férias/afastamentos cadastrados têm prioridade absoluta.
    2. Regime `volante` (típico de feristas): inicia com células vazias ('') para
       ficar disponível sob demanda na cobertura de titulares.
    3. Regime `diarista` (Liderança): M/T (seg-sex), M (sáb), F (dom) e FF (feriado).
    4. Regime `5x2`: M/T (seg-sex), F (sáb e dom) e FF (feriado).
    5. Regime `6x1`: M/T (seg-sáb), F (dom) e FF (feriado).
    6. Regime `12x36`: consulta o último dia do mês anterior; se trabalhou D ou N,
       o dia 1º é obrigatoriamente '' (descanso 36h), invertendo a paridade no mês.
    """
    days_count = get_days_in_month(year_month)
    row: Dict[int, str] = {}

    default_regime = "diarista" if member["group"] == "lideranca" else "12x36"
    regime = member.get("regime") or default_regime

    # Determina se o plantonista 12x36 trabalha no dia 1º com base na virada do mês anterior
    works_on_day_one = member["baseParity"] == "impar"
    if regime == "12x36" and member["group"] != "lideranca" and prev_last_shift is not None:
        if prev_last_shift in ("D", "N"):
            works_on_day_one = False
        elif prev_last_shift == "":
            works_on_day_one = True

    for day in range(1, days_count + 1):
        date_iso = to_iso_date(year_month, day)

        # Verifica se a data cai em algum período de férias ou afastamento
        active_vacation = next(
            (
                vr
                for vr in member.get("vacationRanges", [])
                if vr["startDate"] <= date_iso <= vr["endDate"]
            ),
            None,
        )
        if active_vacation:
            row[day] = active_vacation["type"]
            continue

        if regime == "volante":
            row[day] = ""
            continue

        weekday = get_weekday_index(year_month, day)

        if regime == "5x2":
            if day in holiday_days:
                row[day] = "FF"
            elif weekday in (0, 6):
                row[day] = "F"
            else:
                row[day] = "M/T"
        elif regime == "6x1":
            if day in holiday_days:
                row[day] = "FF"
            elif weekday == 0:
                row[day] = "F"
            else:
                row[day] = "M/T"
        elif regime == "diarista" or member["group"] == "lideranca":
            if day in holiday_days:
                row[day] = "FF"
            elif weekday == 0:
                row[day] = "F"
            elif weekday == 6:
                row[day] = "M"
            else:
                row[day] = "M/T"
        else:
            shift_symbol = "D" if member["group"] == "diurno" else "N"
            is_odd_day = day % 2 == 1
            should_work = is_odd_day if works_on_day_one else (not is_odd_day)
            row[day] = shift_symbol if should_work else ""

    return row


def save_month_grid(
    conn: sqlite3.Connection,
    sector_id: str,
    year_month: str,
    grid: Dict[str, Dict[int, str]],
) -> None:
    """Grava (substituindo) todas as células de um setor/mês no banco SQLite."""
    conn.execute(
        "DELETE FROM schedule_entries WHERE sector_id = ? AND year_month = ?",
        (sector_id, year_month),
    )

    entries = [
        (sector_id, year_month, staff_id, day, code)
        for staff_id, days_map in grid.items()
        for day, code in days_map.items()
    ]
    conn.executemany(
        """
        INSERT INTO schedule_entries (sector_id, year_month, staff_id, day, shift_code)
        VALUES (?, ?, ?, ?, ?)
        """,
        entries,
    )
    conn.execute(
        """
        INSERT OR IGNORE INTO generated_months (sector_id, year_month)
        VALUES (?, ?)
        """,
        (sector_id, year_month),
    )
    conn.commit()


def ensure_month_generated(
    conn: sqlite3.Connection,
    sector_id: str,
    year_month: str,
    recursion_depth: int = 0,
) -> None:
    """
    Garante que o par (sector_id, year_month) já esteja materializado no SQLite.
    Caso o usuário navegue para um mês futuro ainda não aberto, gera primeiro
    os meses anteriores (até 3 passos) para preservar a virada 12x36.
    """
    exists = conn.execute(
        "SELECT 1 FROM generated_months WHERE sector_id = ? AND year_month = ?",
        (sector_id, year_month),
    ).fetchone()
    if exists:
        return

    prev_ym = get_previous_year_month(year_month)
    if recursion_depth < 3 and prev_ym >= "2026-10":
        ensure_month_generated(conn, sector_id, prev_ym, recursion_depth + 1)

    regenerate_sector_month(conn, sector_id, year_month)


def regenerate_sector_month(
    conn: sqlite3.Connection, sector_id: str, year_month: str
) -> Dict[str, Dict[int, str]]:
    """Recalcula e persiste a escala determinística completa de um setor/mês."""
    staff_list = fetch_sector_staff(conn, sector_id)
    holiday_days = {h["day"] for h in fetch_holidays_for_month(conn, year_month)}

    prev_ym = get_previous_year_month(year_month)
    prev_days_count = get_days_in_month(prev_ym)
    prev_grid = fetch_month_grid(conn, sector_id, prev_ym)

    next_grid: Dict[str, Dict[int, str]] = {}
    for member in staff_list:
        prev_row = prev_grid.get(member["id"])
        prev_last_shift = prev_row.get(prev_days_count, "") if prev_row is not None else None
        next_grid[member["id"]] = compute_member_month_row(
            member, year_month, holiday_days, prev_last_shift
        )

    save_month_grid(conn, sector_id, year_month, next_grid)
    return next_grid


def initialize_default_schedules(conn: sqlite3.Connection) -> None:
    """
    Materializa Outubro, Novembro e Dezembro de 2026 para todos os 5 setores
    logo após o seed inicial do banco, garantindo histórico imediato de virada.
    """
    sectors = fetch_sectors(conn)
    for sec in sectors:
        for ym in ("2026-10", "2026-11", "2026-12"):
            ensure_month_generated(conn, sec["id"], ym)


# ============================================================================
# 4. VALIDADOR OPERACIONAL EM TEMPO REAL
# ============================================================================

def _get_shift_def_map(shift_dictionary: List[dict]) -> Dict[str, dict]:
    """Cria mapa rápido {code: definição} para consulta O(1)."""
    return {item["code"]: item for item in shift_dictionary}


def _resolve_shift_def(code: str, def_map: Dict[str, dict]) -> dict:
    """Retorna a definição da sigla ou um fallback seguro caso seja desconhecida."""
    if code in def_map:
        return def_map[code]
    return {
        "code": code,
        "displayCode": code or "—",
        "label": code or "Vazio",
        "description": "Sigla personalizada",
        "category": "folga",
        "countsTowardCoverage": False,
        "isTwelveHour": False,
        "isStrict": False,
        "bgClass": "bg-slate-100",
        "textClass": "text-slate-700",
        "borderClass": "border-slate-300",
        "swatchHex": "#475569",
    }


def validate_month_schedule(
    sector: dict,
    year_month: str,
    staff_list: List[dict],
    current_grid: Dict[str, Dict[int, str]],
    prev_grid: Dict[str, Dict[int, str]],
    shift_dictionary: List[dict],
) -> dict:
    """
    Audita a escala mensal e retorna:
    - issues: lista de erros críticos e alertas de déficit
    - cellErrorMap: erros indexados por `staffId::day` para destaque visual
    - dailyCoverage: contagem de Enfermeiros e Técnicos por dia nos turnos D e N
    """
    days_in_month = get_days_in_month(year_month)
    prev_ym = get_previous_year_month(year_month)
    prev_days_count = get_days_in_month(prev_ym)
    prev_label = format_month_year_label(prev_ym)
    def_map = _get_shift_def_map(shift_dictionary)

    issues: List[dict] = []
    cell_error_map: Dict[str, List[str]] = {}
    daily_coverage: Dict[str, dict] = {}

    def add_cell_error(staff_id: str, day_num: int, message: str) -> None:
        key = f"{staff_id}::{day_num}"
        cell_error_map.setdefault(key, []).append(message)

    # 1. Regra de Interjornada 36h (incluindo virada do último dia do mês anterior)
    for member in staff_list:
        row = current_grid.get(member["id"], {})
        prev_row = prev_grid.get(member["id"], {})
        prev_last_code = prev_row.get(prev_days_count, "")
        prev_last_def = _resolve_shift_def(prev_last_code, def_map)

        for d in range(1, days_in_month + 1):
            curr_code = row.get(d, "")
            curr_def = _resolve_shift_def(curr_code, def_map)

            if not curr_def["isTwelveHour"]:
                continue

            if d == 1:
                if prev_last_def["isTwelveHour"]:
                    msg = (
                        f'{member["name"]}: trabalhou "{prev_last_code}" no último dia de '
                        f'{prev_label} e está alocado em "{curr_code}" no dia 01 '
                        f"(viola 36h na virada de mês)."
                    )
                    issues.append(
                        {
                            "id": f"inter-{member['id']}-{d}",
                            "type": "interjornada",
                            "severity": "error",
                            "day": d,
                            "staffId": member["id"],
                            "staffName": member["name"],
                            "shift": None,
                            "message": msg,
                        }
                    )
                    add_cell_error(member["id"], d, msg)
            else:
                prev_day_code = row.get(d - 1, "")
                prev_day_def = _resolve_shift_def(prev_day_code, def_map)
                if prev_day_def["isTwelveHour"]:
                    msg = (
                        f'{member["name"]}: sequência "{prev_day_code}" → "{curr_code}" '
                        f"entre os dias {d - 1:02d} e {d:02d} viola descanso mínimo de 36h."
                    )
                    issues.append(
                        {
                            "id": f"inter-{member['id']}-{d}",
                            "type": "interjornada",
                            "severity": "error",
                            "day": d,
                            "staffId": member["id"],
                            "staffName": member["name"],
                            "shift": None,
                            "message": msg,
                        }
                    )
                    add_cell_error(member["id"], d, msg)

    # 2. Regra de Cobertura Mínima Diária (D e N) — Férias/Afastamentos não contam
    for d in range(1, days_in_month + 1):
        day_nurses = 0
        day_techs = 0
        night_nurses = 0
        night_techs = 0

        for member in staff_list:
            code = current_grid.get(member["id"], {}).get(d, "")
            code_def = _resolve_shift_def(code, def_map)
            if not code_def["countsTowardCoverage"]:
                continue

            is_nurse = member["role"] in (
                "Enfermeiro Assistencial",
                "Coordenador",
                "Enfermeiro RT",
            )

            if code_def["category"] == "diurno" or code == "D":
                if member["role"] == "Enfermeiro Assistencial":
                    day_nurses += 1
                elif not is_nurse:
                    day_techs += 1
            elif code_def["category"] == "noturno" or code == "N":
                if member["role"] == "Enfermeiro Assistencial":
                    night_nurses += 1
                elif not is_nurse:
                    night_techs += 1

        has_day_alert = False
        has_night_alert = False

        if day_nurses < 1:
            has_day_alert = True
            issues.append(
                {
                    "id": f"nurse-d-{d}",
                    "type": "sem_enfermeiro",
                    "severity": "error",
                    "day": d,
                    "staffId": None,
                    "staffName": None,
                    "shift": "D",
                    "message": (
                        f"Dia {d:02d} (Diurno): nenhum Enfermeiro Assistencial ativo escalado."
                    ),
                }
            )
        elif day_nurses < sector["minNursesDay"] or day_techs < sector["minTechsDay"]:
            has_day_alert = True
            issues.append(
                {
                    "id": f"cov-d-{d}",
                    "type": "deficit_cobertura",
                    "severity": "warning",
                    "day": d,
                    "staffId": None,
                    "staffName": None,
                    "shift": "D",
                    "message": (
                        f"Dia {d:02d} (Diurno): cobertura abaixo do mínimo "
                        f"({day_nurses}/{sector['minNursesDay']} Enf, "
                        f"{day_techs}/{sector['minTechsDay']} Téc)."
                    ),
                }
            )

        if night_nurses < 1:
            has_night_alert = True
            issues.append(
                {
                    "id": f"nurse-n-{d}",
                    "type": "sem_enfermeiro",
                    "severity": "error",
                    "day": d,
                    "staffId": None,
                    "staffName": None,
                    "shift": "N",
                    "message": (
                        f"Dia {d:02d} (Noturno): nenhum Enfermeiro Assistencial ativo escalado."
                    ),
                }
            )
        elif night_nurses < sector["minNursesNight"] or night_techs < sector["minTechsNight"]:
            has_night_alert = True
            issues.append(
                {
                    "id": f"cov-n-{d}",
                    "type": "deficit_cobertura",
                    "severity": "warning",
                    "day": d,
                    "staffId": None,
                    "staffName": None,
                    "shift": "N",
                    "message": (
                        f"Dia {d:02d} (Noturno): cobertura abaixo do mínimo "
                        f"({night_nurses}/{sector['minNursesNight']} Enf, "
                        f"{night_techs}/{sector['minTechsNight']} Téc)."
                    ),
                }
            )

        daily_coverage[str(d)] = {
            "dayNurses": day_nurses,
            "dayTechs": day_techs,
            "nightNurses": night_nurses,
            "nightTechs": night_techs,
            "hasDayAlert": has_day_alert,
            "hasNightAlert": has_night_alert,
        }

    error_count = sum(1 for i in issues if i["severity"] == "error")
    warning_count = sum(1 for i in issues if i["severity"] == "warning")

    return {
        "issues": issues,
        "cellErrorMap": cell_error_map,
        "dailyCoverage": daily_coverage,
        "errorCount": error_count,
        "warningCount": warning_count,
    }


def build_schedule_payload(
    conn: sqlite3.Connection, sector_id: str, year_month: str
) -> dict:
    """
    Monta o payload completo consumido pela tela de Escala e pela aba Impressão.
    Garante que o mês e o mês anterior existam antes de validar.
    """
    ensure_month_generated(conn, sector_id, year_month)
    sector = fetch_sector(conn, sector_id)
    if sector is None:
        raise ValueError(f"Setor '{sector_id}' não encontrado.")

    prev_ym = get_previous_year_month(year_month)
    days_in_month = get_days_in_month(year_month)
    prev_days_count = get_days_in_month(prev_ym)

    staff_list = fetch_sector_staff(conn, sector_id)
    holidays = fetch_holidays_for_month(conn, year_month)
    shift_dictionary = fetch_shift_dictionary(conn)

    current_grid = fetch_month_grid(conn, sector_id, year_month)
    prev_grid = fetch_month_grid(conn, sector_id, prev_ym)

    validation = validate_month_schedule(
        sector=sector,
        year_month=year_month,
        staff_list=staff_list,
        current_grid=current_grid,
        prev_grid=prev_grid,
        shift_dictionary=shift_dictionary,
    )

    # Converte chaves de dia para string para aderência estrita ao JSON Schema
    grid_json = {
        staff_id: {str(day): code for day, code in days_map.items()}
        for staff_id, days_map in current_grid.items()
    }
    prev_last_day = {
        member["id"]: prev_grid.get(member["id"], {}).get(prev_days_count, "")
        for member in staff_list
    }

    return {
        "sector": sector,
        "yearMonth": year_month,
        "prevYearMonth": prev_ym,
        "daysInMonth": days_in_month,
        "prevDaysCount": prev_days_count,
        "holidays": holidays,
        "staff": staff_list,
        "grid": grid_json,
        "prevLastDay": prev_last_day,
        "validation": validation,
        "pendingTrocasCount": count_pending_trocas(conn, f"{sector_id}::{year_month}"),
    }


# ============================================================================
# 5. SUGESTÃO DE FERISTAS DISPONÍVEIS PARA COBERTURA DE AUSÊNCIAS
# ============================================================================

def is_busy_for_coverage(code: str, def_map: Dict[str, dict]) -> bool:
    """
    Indica se a sigla impede o ferista/substituto de assumir um plantão naquele dia
    (trabalhando, em férias ou afastado). Apenas '', 'F', 'FF' e folgas não ativas
    são considerados livres.
    """
    if not code or code in ("F", "FF"):
        return False
    if code in ("FERIAS", "AFASTAMENTO", "D", "N", "M/T", "M"):
        return True
    code_def = def_map.get(code)
    if code_def:
        return bool(
            code_def["isTwelveHour"]
            or code_def["countsTowardCoverage"]
            or code_def["category"] in ("lideranca", "diurno", "noturno", "ausencia")
        )
    return True


def _is_active_work_shift(code: str, def_map: Dict[str, dict]) -> bool:
    """
    Indica se a sigla em D-1 ou D+1 representa turno ativo/12h que impede troca
    por risco de dobra ou violação de descanso interjornada.
    Reutiliza `is_busy_for_coverage`, excetuando apenas ausências (FERIAS/AFASTAMENTO).
    """
    if not is_busy_for_coverage(code, def_map):
        return False
    if code in ("FERIAS", "AFASTAMENTO"):
        return False
    code_def = def_map.get(code)
    if code_def and code_def["category"] == "ausencia":
        return False
    return True


_is_busy_for_coverage = is_busy_for_coverage


def find_available_feristas(
    conn: sqlite3.Connection,
    sector_id: str,
    year_month: str,
    target_staff_id: str,
    day: int,
) -> dict:
    """
    Retorna os colaboradores feristas (`eh_ferista = True`) da mesma função do titular
    que não estejam trabalhando nem ausentes no dia anterior, atual ou seguinte.
    """
    ensure_month_generated(conn, sector_id, year_month)
    days_in_month = get_days_in_month(year_month)
    staff_list = fetch_sector_staff(conn, sector_id)
    target = next((m for m in staff_list if m["id"] == target_staff_id), None)
    if not target:
        raise ValueError("Colaborador titular não encontrado no setor.")

    shift_dictionary = fetch_shift_dictionary(conn)
    def_map = _get_shift_def_map(shift_dictionary)

    current_grid = fetch_month_grid(conn, sector_id, year_month)
    prev_ym = get_previous_year_month(year_month)
    prev_days_count = get_days_in_month(prev_ym)
    prev_grid = fetch_month_grid(conn, sector_id, prev_ym)
    next_ym = get_next_year_month(year_month)
    next_grid = fetch_month_grid(conn, sector_id, next_ym)

    suggested_shift = (
        "D" if target["group"] == "diurno" else ("N" if target["group"] == "noturno" else "M/T")
    )

    available = []
    for member in staff_list:
        if not member["ehFerista"]:
            continue
        if member["id"] == target_staff_id:
            continue
        if member["role"] != target["role"]:
            continue

        row = current_grid.get(member["id"], {})
        prev_code = (
            prev_grid.get(member["id"], {}).get(prev_days_count, "")
            if day == 1
            else row.get(day - 1, "")
        )
        curr_code = row.get(day, "")
        next_code = (
            next_grid.get(member["id"], {}).get(1, "")
            if day == days_in_month
            else row.get(day + 1, "")
        )

        if (
            is_busy_for_coverage(prev_code, def_map)
            or is_busy_for_coverage(curr_code, def_map)
            or is_busy_for_coverage(next_code, def_map)
        ):
            continue

        available.append(
            {
                "id": member["id"],
                "coren": member["coren"],
                "name": member["name"],
                "role": member["role"],
                "scheduleTime": member["scheduleTime"],
                "suggestedShift": suggested_shift,
            }
        )

    return {
        "targetStaffId": target_staff_id,
        "targetName": target["name"],
        "targetRole": target["role"],
        "day": day,
        "suggestedShift": suggested_shift,
        "availableFeristas": available,
    }


# ============================================================================
# 6. CONTROLE DE TROCAS DE PLANTÃO (PENDENTE -> APROVADA / RECUSADA)
# ============================================================================

class TrocaValidationError(ValueError):
    """Erro de regra de negócio ao criar ou aprovar uma troca de plantão."""


def _parse_escala_id(escala_id: str) -> Tuple[str, str]:
    """Separa `sectorId::YYYY-MM` em (sector_id, year_month)."""
    if "::" not in escala_id:
        raise TrocaValidationError("Identificador de escala inválido (esperado setor::YYYY-MM).")
    sector_id, year_month = escala_id.split("::", 1)
    return sector_id, year_month


def count_pending_trocas(conn: sqlite3.Connection, escala_id: str) -> int:
    """Retorna quantas trocas aguardam aprovação na escala informada."""
    row = conn.execute(
        "SELECT COUNT(*) AS total FROM trocas_plantao WHERE escala_id = ? AND status = 'PENDENTE'",
        (escala_id,),
    ).fetchone()
    return int(row["total"]) if row else 0


def list_trocas(conn: sqlite3.Connection, escala_id: str) -> List[dict]:
    """Lista todas as trocas da escala ordenando pendentes no topo e depois mais recentes."""
    rows = conn.execute(
        """
        SELECT
            t.*,
            s1.name AS solicitante_nome,
            s1.role AS solicitante_funcao,
            s2.name AS substituto_nome,
            s2.role AS substituto_funcao
        FROM trocas_plantao t
        JOIN staff s1 ON s1.id = t.solicitante_id
        JOIN staff s2 ON s2.id = t.substituto_id
        WHERE t.escala_id = ?
        ORDER BY
            CASE WHEN t.status = 'PENDENTE' THEN 0 ELSE 1 END ASC,
            t.id DESC
        """,
        (escala_id,),
    ).fetchall()

    return [
        {
            "id": r["id"],
            "escalaId": r["escala_id"],
            "solicitanteId": r["solicitante_id"],
            "solicitanteNome": r["solicitante_nome"],
            "solicitanteFuncao": r["solicitante_funcao"],
            "substitutoId": r["substituto_id"],
            "substitutoNome": r["substituto_nome"],
            "substitutoFuncao": r["substituto_funcao"],
            "dia": r["dia"],
            "turno": r["turno"],
            "status": r["status"],
            "criadoEm": r["criado_em"],
            "avaliadoEm": r["avaliado_em"],
        }
        for r in rows
    ]


def validate_troca_rules(
    conn: sqlite3.Connection,
    escala_id: str,
    solicitante_id: str,
    substituto_id: str,
    dia: int,
    turno_informado: Optional[str] = None,
) -> str:
    """
    Valida todas as regras de troca de plantão (executado tanto na criação quanto na aprovação):
    1. Solicitante e substituto devem ser diferentes e pertencer ao setor.
    2. Ambos devem ter exatamente a mesma função (Enfermeiro <-> Enfermeiro, Técnico <-> Técnico).
    3. Solicitante deve estar efetivamente escalado em turno de trabalho no dia informado.
    4. Substituto NÃO pode ter plantão D ou N (nem conflito/ausência) no dia anterior, atual ou seguinte.
    Retorna o código do turno validado a ser transferido.
    """
    sector_id, year_month = _parse_escala_id(escala_id)
    ensure_month_generated(conn, sector_id, year_month)
    days_in_month = get_days_in_month(year_month)

    if dia < 1 or dia > days_in_month:
        raise TrocaValidationError(f"Dia {dia} inválido para a competência {year_month}.")

    if solicitante_id == substituto_id:
        raise TrocaValidationError("Solicitante e substituto devem ser colaboradores diferentes.")

    staff_list = fetch_sector_staff(conn, sector_id)
    staff_map = {m["id"]: m for m in staff_list}
    solicitante = staff_map.get(solicitante_id)
    substituto = staff_map.get(substituto_id)

    if not solicitante or not substituto:
        raise TrocaValidationError("Solicitante ou substituto não pertence a este setor.")

    # Regra 1: bloqueia funções diferentes
    if solicitante["role"] != substituto["role"]:
        raise TrocaValidationError(
            f"Troca bloqueada: funções diferentes ({solicitante['role']} x {substituto['role']}). "
            "Enfermeiro só pode trocar com Enfermeiro e Técnico só com Técnico."
        )

    shift_dictionary = fetch_shift_dictionary(conn)
    def_map = _get_shift_def_map(shift_dictionary)

    current_grid = fetch_month_grid(conn, sector_id, year_month)
    sol_code = current_grid.get(solicitante_id, {}).get(dia, "")
    sol_def = def_map.get(sol_code)

    if (
        not sol_code
        or sol_code in ("F", "FF", "FERIAS", "AFASTAMENTO")
        or (sol_def and sol_def["category"] in ("folga", "ausencia"))
    ):
        raise TrocaValidationError(
            f"{solicitante['name']} não possui plantão ativo para trocar no dia {dia:02d}."
        )

    turno = turno_informado.strip() if turno_informado else sol_code
    if turno != sol_code:
        raise TrocaValidationError(
            f"O turno informado ({turno}) diverge do plantão atual de {solicitante['name']} no dia {dia:02d} ({sol_code})."
        )

    # Regra 2: verifica dobra / violação de descanso para o substituto no dia anterior, mesmo dia e dia seguinte
    prev_ym = get_previous_year_month(year_month)
    prev_days_count = get_days_in_month(prev_ym)
    prev_grid = fetch_month_grid(conn, sector_id, prev_ym)
    next_ym = get_next_year_month(year_month)
    next_grid = fetch_month_grid(conn, sector_id, next_ym)

    sub_row = current_grid.get(substituto_id, {})
    prev_code = (
        prev_grid.get(substituto_id, {}).get(prev_days_count, "")
        if dia == 1
        else sub_row.get(dia - 1, "")
    )
    curr_code = sub_row.get(dia, "")
    next_code = (
        next_grid.get(substituto_id, {}).get(1, "")
        if dia == days_in_month
        else sub_row.get(dia + 1, "")
    )

    curr_def = def_map.get(curr_code)
    if curr_code in ("FERIAS", "AFASTAMENTO") or (
        curr_def and curr_def["category"] == "ausencia"
    ):
        raise TrocaValidationError(
            f"Troca bloqueada: {substituto['name']} está em {curr_code} no dia {dia:02d}."
        )

    if is_busy_for_coverage(curr_code, def_map):
        raise TrocaValidationError(
            f"Troca bloqueada (dobra no mesmo dia): {substituto['name']} já possui '{curr_code}' no dia {dia:02d}."
        )

    if _is_active_work_shift(prev_code, def_map):
        dia_ant_label = f"último dia de {prev_ym}" if dia == 1 else f"dia {dia - 1:02d}"
        raise TrocaValidationError(
            f"Troca bloqueada (dobra / viola 36h): {substituto['name']} já possui plantão '{prev_code}' no {dia_ant_label}."
        )

    if _is_active_work_shift(next_code, def_map):
        dia_seg_label = f"dia 01 de {next_ym}" if dia == days_in_month else f"dia {dia + 1:02d}"
        raise TrocaValidationError(
            f"Troca bloqueada (dobra / viola 36h): {substituto['name']} já possui plantão '{next_code}' no {dia_seg_label}."
        )

    return turno


def create_troca(
    conn: sqlite3.Connection,
    escala_id: str,
    solicitante_id: str,
    substituto_id: str,
    dia: int,
    turno_informado: Optional[str] = None,
) -> dict:
    """Valida as regras e registra uma nova solicitação sempre com status PENDENTE."""
    turno = validate_troca_rules(
        conn, escala_id, solicitante_id, substituto_id, dia, turno_informado
    )
    criado_em = datetime.datetime.now().isoformat(timespec="seconds")
    cursor = conn.execute(
        """
        INSERT INTO trocas_plantao (
            escala_id, solicitante_id, substituto_id, dia, turno, status, criado_em, avaliado_em
        ) VALUES (?, ?, ?, ?, ?, 'PENDENTE', ?, NULL)
        """,
        (escala_id, solicitante_id, substituto_id, dia, turno, criado_em),
    )
    conn.commit()
    new_id = cursor.lastrowid
    return next(t for t in list_trocas(conn, escala_id) if t["id"] == new_id)


def approve_troca(conn: sqlite3.Connection, troca_id: int) -> dict:
    """
    Aprova uma troca PENDENTE após re-validar todas as regras de negócio,
    transfere o turno do solicitante para o substituto na grade e grava o histórico.
    """
    row = conn.execute("SELECT * FROM trocas_plantao WHERE id = ?", (troca_id,)).fetchone()
    if not row:
        raise LookupError("Solicitação de troca não encontrada.")
    if row["status"] != "PENDENTE":
        raise TrocaValidationError(
            f"Esta troca já foi avaliada anteriormente (status atual: {row['status']})."
        )

    turno = validate_troca_rules(
        conn,
        row["escala_id"],
        row["solicitante_id"],
        row["substituto_id"],
        row["dia"],
        row["turno"],
    )

    sector_id, year_month = _parse_escala_id(row["escala_id"])

    # Transfere o plantão: solicitante passa a folga ('') e substituto assume o turno
    conn.execute(
        """
        INSERT INTO schedule_entries (sector_id, year_month, staff_id, day, shift_code)
        VALUES (?, ?, ?, ?, '')
        ON CONFLICT(sector_id, year_month, staff_id, day)
        DO UPDATE SET shift_code = ''
        """,
        (sector_id, year_month, row["solicitante_id"], row["dia"]),
    )
    conn.execute(
        """
        INSERT INTO schedule_entries (sector_id, year_month, staff_id, day, shift_code)
        VALUES (?, ?, ?, ?, ?)
        ON CONFLICT(sector_id, year_month, staff_id, day)
        DO UPDATE SET shift_code = excluded.shift_code
        """,
        (sector_id, year_month, row["substituto_id"], row["dia"], turno),
    )

    avaliado_em = datetime.datetime.now().isoformat(timespec="seconds")
    conn.execute(
        "UPDATE trocas_plantao SET status = 'APROVADA', avaliado_em = ? WHERE id = ?",
        (avaliado_em, troca_id),
    )
    conn.commit()
    return next(t for t in list_trocas(conn, row["escala_id"]) if t["id"] == troca_id)


def reject_troca(conn: sqlite3.Connection, troca_id: int) -> dict:
    """Recusa uma solicitação de troca PENDENTE registrando data/hora sem alterar a grade."""
    row = conn.execute("SELECT * FROM trocas_plantao WHERE id = ?", (troca_id,)).fetchone()
    if not row:
        raise LookupError("Solicitação de troca não encontrada.")
    if row["status"] != "PENDENTE":
        raise TrocaValidationError(
            f"Esta troca já foi avaliada anteriormente (status atual: {row['status']})."
        )

    avaliado_em = datetime.datetime.now().isoformat(timespec="seconds")
    conn.execute(
        "UPDATE trocas_plantao SET status = 'RECUSADA', avaliado_em = ? WHERE id = ?",
        (avaliado_em, troca_id),
    )
    conn.commit()
    return next(t for t in list_trocas(conn, row["escala_id"]) if t["id"] == troca_id)
