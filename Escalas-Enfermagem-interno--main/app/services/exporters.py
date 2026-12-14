"""
Serviços de exportação da escala mensal (XLSX formatado, CSV e JSON).

Elimina o trabalho manual dos usuários no Excel ao entregar uma planilha `.xlsx`
já formatada no molde oficial do hospital (cores de turno, fins de semana,
noturno sombreado, células de FÉRIAS mescladas, cobertura diária, legenda e assinaturas),
além de CSV compatível com Excel e JSON estruturado.
"""

import csv
import io
import sqlite3
from typing import Dict, List

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from app.services.schedule_engine import (
    WEEKDAY_INITIALS,
    build_schedule_payload,
    fetch_institution,
    fetch_shift_dictionary,
    format_month_year_label,
    get_weekday_index,
)

# Mapa de cores suaves de fundo por categoria/classe para uso no Excel
EXCEL_BG_BY_CODE = {
    "M/T": "F0F9FF",
    "M": "ECFEFF",
    "D": "FFFBEB",
    "N": "EEF2FF",
    "F": "F1F5F9",
    "FF": "FAF5FF",
    "FERIAS": "ECFDF5",
    "AFASTAMENTO": "FFF1F2",
    "": "FFFFFF",
}

EXCEL_TEXT_BY_CODE = {
    "M/T": "0C4A6E",
    "M": "164E63",
    "D": "78350F",
    "N": "312E81",
    "F": "334155",
    "FF": "581C87",
    "FERIAS": "065F46",
    "AFASTAMENTO": "881337",
    "": "94A3B8",
}


def build_row_cell_segments(member_cells: Dict[str, str], days_count: int) -> List[dict]:
    """
    Agrupa dias consecutivos de FÉRIAS em um único segmento com `span`
    para mesclagem horizontal automática na planilha Excel.
    """
    segments: List[dict] = []
    d = 1
    while d <= days_count:
        code = member_cells.get(str(d), "")
        if code == "FERIAS":
            start_day = d
            while d + 1 <= days_count and member_cells.get(str(d + 1), "") == "FERIAS":
                d += 1
            segments.append(
                {
                    "startDay": start_day,
                    "endDay": d,
                    "span": d - start_day + 1,
                    "isMergedVacation": True,
                    "code": "FERIAS",
                }
            )
            d += 1
        else:
            segments.append(
                {
                    "startDay": d,
                    "endDay": d,
                    "span": 1,
                    "isMergedVacation": False,
                    "code": code,
                }
            )
            d += 1
    return segments


def generate_json_export(conn: sqlite3.Connection, sector_id: str, year_month: str) -> dict:
    """Monta o payload JSON completo idêntico ao botão 'Ver JSON (FastAPI)' do protótipo."""
    institution = fetch_institution(conn)
    payload = build_schedule_payload(conn, sector_id, year_month)
    days_in_month = payload["daysInMonth"]

    return {
        "institution": institution["name"],
        "documentTitle": institution["documentTitle"],
        "sector": payload["sector"],
        "yearMonth": year_month,
        "holidays": payload["holidays"],
        "validationSummary": {
            "totalIssues": len(payload["validation"]["issues"]),
            "errors": payload["validation"]["errorCount"],
            "warnings": payload["validation"]["warningCount"],
        },
        "staffSchedule": [
            {
                "coren": m["coren"],
                "name": m["name"],
                "role": m["role"],
                "scheduleTime": m["scheduleTime"],
                "group": m["group"],
                "days": {
                    str(d): payload["grid"].get(m["id"], {}).get(str(d), "")
                    for d in range(1, days_in_month + 1)
                },
            }
            for m in payload["staff"]
        ],
    }


def generate_csv_export(conn: sqlite3.Connection, sector_id: str, year_month: str) -> bytes:
    """
    Gera arquivo CSV separado por ponto e vírgula (`;`) com BOM UTF-8 (`\ufeff`),
    garantindo abertura correta de acentos no Microsoft Excel em português.
    """
    institution = fetch_institution(conn)
    payload = build_schedule_payload(conn, sector_id, year_month)
    sector = payload["sector"]
    staff = payload["staff"]
    grid = payload["grid"]
    days_in_month = payload["daysInMonth"]

    output = io.StringIO()
    writer = csv.writer(output, delimiter=";", quoting=csv.QUOTE_ALL, lineterminator="\n")

    writer.writerow(
        [
            institution["documentTitle"],
            sector["name"],
            format_month_year_label(year_month),
        ]
    )
    writer.writerow(
        ["COREN", "NOME", "FUNCAO", "HORARIO", *[str(d) for d in range(1, days_in_month + 1)]]
    )
    writer.writerow(
        [
            "",
            "",
            "",
            "DIA SEMANA",
            *[WEEKDAY_INITIALS[get_weekday_index(year_month, d)] for d in range(1, days_in_month + 1)],
        ]
    )

    leadership = [m for m in staff if m["group"] == "lideranca"]
    assistencial = [m for m in staff if m["group"] != "lideranca"]

    for m in leadership:
        writer.writerow(
            [
                m["coren"],
                m["name"],
                m["role"],
                m["scheduleTime"],
                *[grid.get(m["id"], {}).get(str(d), "") for d in range(1, days_in_month + 1)],
            ]
        )

    writer.writerow([sector["dividerLabel"]])

    for m in assistencial:
        writer.writerow(
            [
                m["coren"],
                m["name"],
                m["role"],
                m["scheduleTime"],
                *[grid.get(m["id"], {}).get(str(d), "") for d in range(1, days_in_month + 1)],
            ]
        )

    # Prefixo UTF-8 BOM para reconhecimento automático pelo Excel
    return ("\ufeff" + output.getvalue()).encode("utf-8")


def generate_xlsx_export(conn: sqlite3.Connection, sector_id: str, year_month: str) -> bytes:
    """
    Gera planilha Excel `.xlsx` formatada no padrão institucional do hospital.
    Inclui cores de fim de semana (#EBFBEB), turno noturno (#D9D9D9),
    faixa de setor (#E2EFDA), mesclagem de FÉRIAS, cobertura, legenda e assinaturas.
    """
    institution = fetch_institution(conn)
    payload = build_schedule_payload(conn, sector_id, year_month)
    shift_dictionary = fetch_shift_dictionary(conn)
    def_map = {item["code"]: item for item in shift_dictionary}

    sector = payload["sector"]
    staff = payload["staff"]
    grid = payload["grid"]
    days_in_month = payload["daysInMonth"]
    holiday_days = {h["day"] for h in payload["holidays"]}
    daily_coverage = payload["validation"]["dailyCoverage"]

    wb = Workbook()
    ws = wb.active
    ws.title = sector["name"][:31]

    # Configuração de impressão em A4 Paisagem ajustada à largura da página
    ws.page_setup.orientation = ws.ORIENTATION_LANDSCAPE
    ws.page_setup.paperSize = ws.PAPERSIZE_A4
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0

    total_cols = 4 + days_in_month
    last_col_letter = get_column_letter(total_cols)

    # Estilos reutilizáveis
    thin_side = Side(style="thin", color="CBD5E1")
    dark_side = Side(style="thin", color="334155")
    cell_border = Border(left=thin_side, right=thin_side, top=thin_side, bottom=thin_side)
    header_border = Border(left=dark_side, right=dark_side, top=dark_side, bottom=dark_side)

    fill_inst = PatternFill("solid", fgColor="E2EFDA")
    fill_header = PatternFill("solid", fgColor="F1F5F9")
    fill_weekend = PatternFill("solid", fgColor="EBFBEB")
    fill_night = PatternFill("solid", fgColor="D9D9D9")
    fill_holiday = PatternFill("solid", fgColor="F3E8FF")
    fill_alert = PatternFill("solid", fgColor="FEE2E2")
    fill_white = PatternFill("solid", fgColor="FFFFFF")

    font_title = Font(name="Calibri", size=13, bold=True, color="0A2E1C")
    font_subtitle = Font(name="Calibri", size=9, bold=True, color="135C3A")
    font_meta = Font(name="Calibri", size=10, bold=True, color="0A2E1C")
    font_th = Font(name="Calibri", size=9, bold=True, color="1E293B")
    font_wk = Font(name="Calibri", size=8, bold=True, color="475569")
    font_body = Font(name="Calibri", size=9, color="0F172A")
    font_body_bold = Font(name="Calibri", size=9, bold=True, color="0F172A")
    font_divider = Font(name="Calibri", size=9, bold=True, color="0A2E1C")

    align_center = Alignment(horizontal="center", vertical="center")
    align_left = Alignment(horizontal="left", vertical="center")
    align_right = Alignment(horizontal="right", vertical="center")

    # 1. Cabeçalho Institucional (Linhas 1 e 2)
    ws.merge_cells(f"A1:{last_col_letter}1")
    ws["A1"] = f"{institution['name']} — {institution['subtitle']} | {institution['documentTitle']}"
    ws["A1"].font = font_title
    ws["A1"].fill = fill_inst
    ws["A1"].alignment = align_left
    ws.row_dimensions[1].height = 24

    ws.merge_cells(f"A2:{last_col_letter}2")
    ws["A2"] = (
        f"SETOR: {sector['name'].upper()}   |   "
        f"COMPETÊNCIA: {format_month_year_label(year_month).upper()}"
    )
    ws["A2"].font = font_meta
    ws["A2"].fill = fill_inst
    ws["A2"].alignment = align_left
    ws.row_dimensions[2].height = 18

    # 2. Cabeçalho da Tabela (Linhas 4 e 5)
    header_top = 4
    header_bot = 5
    fixed_titles = ["COREN", "NOME", "FUNÇÃO", "HORÁRIO"]
    for col_idx, title in enumerate(fixed_titles, start=1):
        col_letter = get_column_letter(col_idx)
        ws.merge_cells(f"{col_letter}{header_top}:{col_letter}{header_bot}")
        cell = ws.cell(row=header_top, column=col_idx, value=title)
        cell.font = font_th
        cell.fill = fill_header
        cell.alignment = align_center if col_idx == 4 else align_left
        ws.cell(row=header_top, column=col_idx).border = header_border
        ws.cell(row=header_bot, column=col_idx).border = header_border

    for d in range(1, days_in_month + 1):
        col_idx = 4 + d
        wk_idx = get_weekday_index(year_month, d)
        is_weekend = wk_idx in (0, 6)
        is_holiday = d in holiday_days

        top_cell = ws.cell(row=header_top, column=col_idx, value=d)
        top_cell.font = font_th
        top_cell.alignment = align_center
        top_cell.border = header_border

        bot_cell = ws.cell(row=header_bot, column=col_idx, value=WEEKDAY_INITIALS[wk_idx])
        bot_cell.font = font_wk
        bot_cell.alignment = align_center
        bot_cell.border = header_border

        if is_weekend:
            top_cell.fill = fill_weekend
            bot_cell.fill = fill_weekend
        elif is_holiday:
            top_cell.fill = fill_holiday
            bot_cell.fill = fill_holiday
        else:
            top_cell.fill = fill_header
            bot_cell.fill = fill_header

    ws.row_dimensions[header_top].height = 18
    ws.row_dimensions[header_bot].height = 15

    # Função auxiliar para escrever uma linha de colaborador com formatação fiel
    def write_staff_row(row_idx: int, member: dict) -> None:
        ws.row_dimensions[row_idx].height = 19
        fixed_vals = [member["coren"], member["name"], member["role"], member["scheduleTime"]]
        for c_idx, val in enumerate(fixed_vals, start=1):
            cell = ws.cell(row=row_idx, column=c_idx, value=val)
            cell.font = font_body_bold if c_idx == 2 else font_body
            cell.fill = fill_white
            cell.alignment = align_center if c_idx == 4 else align_left
            cell.border = cell_border

        member_cells = grid.get(member["id"], {})
        is_night_row = member["group"] == "noturno" or "19:00 - 07:00" in member["scheduleTime"]

        for seg in build_row_cell_segments(member_cells, days_in_month):
            start_col = 4 + seg["startDay"]
            end_col = 4 + seg["endDay"]

            if seg["isMergedVacation"]:
                if seg["span"] > 1:
                    ws.merge_cells(
                        start_row=row_idx,
                        start_column=start_col,
                        end_row=row_idx,
                        end_column=end_col,
                    )
                vac_cell = ws.cell(row=row_idx, column=start_col, value="FÉRIAS")
                vac_cell.font = Font(name="Calibri", size=9, bold=True, color="065F46")
                vac_cell.fill = PatternFill("solid", fgColor="ECFDF5")
                vac_cell.alignment = align_center
                for c in range(start_col, end_col + 1):
                    ws.cell(row=row_idx, column=c).border = cell_border
                continue

            d = seg["startDay"]
            code = seg["code"]
            code_def = def_map.get(code)
            display_val = code_def["displayCode"] if (code and code_def) else code

            cell = ws.cell(row=row_idx, column=start_col, value=display_val)
            cell.alignment = align_center
            cell.border = cell_border

            wk_idx = get_weekday_index(year_month, d)
            is_weekend = wk_idx in (0, 6)

            text_hex = EXCEL_TEXT_BY_CODE.get(
                code,
                code_def["swatchHex"].lstrip("#") if code_def else "334155",
            )
            cell.font = Font(name="Calibri", size=9, bold=bool(code), color=text_hex)

            if is_weekend:
                cell.fill = fill_weekend
            elif is_night_row:
                cell.fill = fill_night
            else:
                bg_hex = EXCEL_BG_BY_CODE.get(code, "F8FAFC")
                cell.fill = PatternFill("solid", fgColor=bg_hex)

    # 3. Bloco 1: Liderança
    curr_row = 6
    leadership = [m for m in staff if m["group"] == "lideranca"]
    assistencial = [m for m in staff if m["group"] != "lideranca"]

    for member in leadership:
        write_staff_row(curr_row, member)
        curr_row += 1

    # 4. Faixa Divisória do Setor
    if assistencial:
        ws.merge_cells(f"A{curr_row}:{last_col_letter}{curr_row}")
        div_cell = ws.cell(
            row=curr_row,
            column=1,
            value=f"{sector['dividerLabel']} — EQUIPE ASSISTENCIAL (12x36)",
        )
        div_cell.font = font_divider
        div_cell.fill = fill_inst
        div_cell.alignment = align_left
        for c in range(1, total_cols + 1):
            ws.cell(row=curr_row, column=c).border = header_border
        ws.row_dimensions[curr_row].height = 18
        curr_row += 1

    # 5. Bloco 2: Equipe Assistencial Titular + Equipe Volante / Feristas
    titulares = [m for m in assistencial if not m.get("ehFerista")]
    feristas = [m for m in assistencial if m.get("ehFerista")]

    prev_member = None
    for member in titulares:
        if (
            prev_member is None
            or prev_member["group"] != member["group"]
            or prev_member["baseParity"] != member["baseParity"]
            or prev_member.get("regime") != member.get("regime")
        ):
            regime = member.get("regime", "12x36")
            if regime == "5x2":
                sub_title = "Escala 5x2 (Seg-Sex)"
            elif regime == "6x1":
                sub_title = "Escala 6x1 (Seg-Sáb)"
            else:
                shift_label = (
                    "Plantão Diurno (07:00 - 19:00)"
                    if member["group"] == "diurno"
                    else "Plantão Noturno (19:00 - 07:00)"
                )
                parity_label = "Turma Ímpar (base)" if member["baseParity"] == "impar" else "Turma Par (base)"
                sub_title = f"{shift_label} · {parity_label}"

            ws.merge_cells(f"A{curr_row}:{last_col_letter}{curr_row}")
            sub_cell = ws.cell(row=curr_row, column=1, value=sub_title)
            sub_cell.font = font_subtitle
            sub_cell.fill = fill_inst
            sub_cell.alignment = align_left
            for c in range(1, total_cols + 1):
                ws.cell(row=curr_row, column=c).border = cell_border
            ws.row_dimensions[curr_row].height = 16
            curr_row += 1

        write_staff_row(curr_row, member)
        prev_member = member
        curr_row += 1

    if feristas:
        ws.merge_cells(f"A{curr_row}:{last_col_letter}{curr_row}")
        fer_cell = ws.cell(row=curr_row, column=1, value="EQUIPE VOLANTE / FERISTAS")
        fer_cell.font = font_divider
        fer_cell.fill = PatternFill("solid", fgColor="FEF3C7")
        fer_cell.alignment = align_left
        for c in range(1, total_cols + 1):
            ws.cell(row=curr_row, column=c).border = header_border
        ws.row_dimensions[curr_row].height = 18
        curr_row += 1
        for member in feristas:
            write_staff_row(curr_row, member)
            curr_row += 1

    # 6. Rodapé de Cobertura Diária (Diurno e Noturno)
    for label_prefix, key_n, key_t, alert_key, min_n, min_t in (
        (
            "Cobertura Diurno (Enf / Téc · mín.",
            "dayNurses",
            "dayTechs",
            "hasDayAlert",
            sector["minNursesDay"],
            sector["minTechsDay"],
        ),
        (
            "Cobertura Noturno (Enf / Téc · mín.",
            "nightNurses",
            "nightTechs",
            "hasNightAlert",
            sector["minNursesNight"],
            sector["minTechsNight"],
        ),
    ):
        ws.merge_cells(f"A{curr_row}:D{curr_row}")
        lbl_cell = ws.cell(row=curr_row, column=1, value=f"{label_prefix} {min_n}/{min_t})")
        lbl_cell.font = font_th
        lbl_cell.fill = fill_header
        lbl_cell.alignment = align_right
        for c in range(1, 5):
            ws.cell(row=curr_row, column=c).border = header_border

        for d in range(1, days_in_month + 1):
            cov = daily_coverage.get(str(d), {})
            cell = ws.cell(
                row=curr_row,
                column=4 + d,
                value=f"{cov.get(key_n, 0)}/{cov.get(key_t, 0)}",
            )
            cell.alignment = align_center
            cell.border = cell_border
            if cov.get(alert_key):
                cell.fill = fill_alert
                cell.font = Font(name="Calibri", size=8, bold=True, color="991B1B")
            elif get_weekday_index(year_month, d) in (0, 6):
                cell.fill = fill_weekend
                cell.font = font_wk
            else:
                cell.fill = fill_header
                cell.font = font_wk

        ws.row_dimensions[curr_row].height = 16
        curr_row += 1

    # 7. Legenda e Campos de Assinatura
    curr_row += 1
    legend_text = "LEGENDA:  " + "   |   ".join(
        f"{item['displayCode']}: {item['label']}" for item in shift_dictionary
    )
    ws.merge_cells(f"A{curr_row}:{last_col_letter}{curr_row}")
    leg_cell = ws.cell(row=curr_row, column=1, value=legend_text)
    leg_cell.font = Font(name="Calibri", size=8, color="0A2E1C")
    leg_cell.fill = fill_inst
    leg_cell.alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)
    ws.row_dimensions[curr_row].height = 28

    curr_row += 3
    mid_col = total_cols // 2
    ws.merge_cells(start_row=curr_row, start_column=1, end_row=curr_row, end_column=mid_col)
    sig1 = ws.cell(
        row=curr_row,
        column=1,
        value=f"________________________________________\n{sector['coordinatorName']}\nCoordenador(a) — {sector['name']} · {sector['coordinatorCoren']}",
    )
    sig1.font = Font(name="Calibri", size=9, color="0F172A")
    sig1.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)

    ws.merge_cells(
        start_row=curr_row, start_column=mid_col + 1, end_row=curr_row, end_column=total_cols
    )
    sig2 = ws.cell(
        row=curr_row,
        column=mid_col + 1,
        value=f"________________________________________\n{sector['managerName']}\nGerente de Enfermagem (RT) · {sector['managerCoren']}",
    )
    sig2.font = Font(name="Calibri", size=9, color="0F172A")
    sig2.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    ws.row_dimensions[curr_row].height = 42

    # Larguras otimizadas das colunas para leitura confortável no Excel
    ws.column_dimensions["A"].width = 14
    ws.column_dimensions["B"].width = 25
    ws.column_dimensions["C"].width = 23
    ws.column_dimensions["D"].width = 14
    for d in range(1, days_in_month + 1):
        ws.column_dimensions[get_column_letter(4 + d)].width = 4.5

    stream = io.BytesIO()
    wb.save(stream)
    return stream.getvalue()
