"""
Camada de persistência SQLite (`dados/escalas.db`) do sistema EscalaEnf.

Responsável por:
1. Resolver caminho e opções do banco via `config_loader.py` + `paths.py`
   (suportando `config.ini`, caminhos locais/UNC e sobrescrita por `ESCALAS_DB_PATH`).
2. Abrir conexões SQLite seguras para uso concorrente interno (WAL + foreign_keys).
3. Criar a estrutura relacional baseada em `Front-end/database-schema.json`.
4. Popular o banco na primeira execução com os dados iniciais do protótipo
   (instituição, 5 setores, 9 siglas oficiais, feriados e equipe exemplo).
"""

import sqlite3
from pathlib import Path
from typing import Dict, List, Optional

from config_loader import Config, load_config
from paths import get_config_path, resolve_db_path


def get_active_config() -> Config:
    """Carrega a configuração ativa a partir de `config.ini` e `ESCALAS_DB_PATH`."""
    return load_config(get_config_path())


def get_db_path() -> Path:
    """Resolve o caminho ativo do banco SQLite (`dados/escalas.db`, UNC ou `ESCALAS_DB_PATH`)."""
    cfg = get_active_config()
    return resolve_db_path(cfg.banco_dados.db_path)

# Predefinições de cores para criação de siglas personalizadas na aba Regras
COLOR_PRESETS: List[Dict[str, str]] = [
    {
        "id": "teal",
        "label": "Verde Clínico",
        "bgClass": "bg-teal-50",
        "textClass": "text-teal-900",
        "borderClass": "border-teal-200",
        "swatchHex": "#0f766e",
    },
    {
        "id": "sky",
        "label": "Azul Claro",
        "bgClass": "bg-sky-50",
        "textClass": "text-sky-900",
        "borderClass": "border-sky-200",
        "swatchHex": "#0369a1",
    },
    {
        "id": "amber",
        "label": "Âmbar Suave",
        "bgClass": "bg-amber-50",
        "textClass": "text-amber-900",
        "borderClass": "border-amber-200",
        "swatchHex": "#b45309",
    },
    {
        "id": "indigo",
        "label": "Índigo Suave",
        "bgClass": "bg-indigo-50",
        "textClass": "text-indigo-900",
        "borderClass": "border-indigo-200",
        "swatchHex": "#3730a3",
    },
    {
        "id": "purple",
        "label": "Lilás Suave",
        "bgClass": "bg-purple-50",
        "textClass": "text-purple-900",
        "borderClass": "border-purple-200",
        "swatchHex": "#6b21a8",
    },
    {
        "id": "rose",
        "label": "Rosa Neutro",
        "bgClass": "bg-rose-50",
        "textClass": "text-rose-900",
        "borderClass": "border-rose-200",
        "swatchHex": "#9f1239",
    },
    {
        "id": "slate",
        "label": "Cinza Neutro",
        "bgClass": "bg-slate-100",
        "textClass": "text-slate-700",
        "borderClass": "border-slate-300",
        "swatchHex": "#475569",
    },
]

# Conjunto das 9 siglas oficiais protegidas (isStrict = True)
SEED_SHIFT_DICTIONARY = [
    {
        "code": "M/T",
        "displayCode": "M/T",
        "label": "Manhã e Tarde (Diarista)",
        "description": "Jornada integral da liderança (segunda a sexta-feira).",
        "category": "lideranca",
        "countsTowardCoverage": False,
        "isTwelveHour": False,
        "isStrict": True,
        "bgClass": "bg-sky-50",
        "textClass": "text-sky-900",
        "borderClass": "border-sky-200",
        "swatchHex": "#0369a1",
    },
    {
        "code": "M",
        "displayCode": "M",
        "label": "Manhã (Sábados)",
        "description": "Turno matutino específico de supervisão aos sábados.",
        "category": "lideranca",
        "countsTowardCoverage": False,
        "isTwelveHour": False,
        "isStrict": True,
        "bgClass": "bg-cyan-50",
        "textClass": "text-cyan-900",
        "borderClass": "border-cyan-200",
        "swatchHex": "#0e7490",
    },
    {
        "code": "D",
        "displayCode": "D",
        "label": "Plantão Diurno (12x36)",
        "description": "Plantão diurno de 12 horas (07:00 - 19:00). Exige 36h após o turno.",
        "category": "diurno",
        "countsTowardCoverage": True,
        "isTwelveHour": True,
        "isStrict": True,
        "bgClass": "bg-amber-50",
        "textClass": "text-amber-900",
        "borderClass": "border-amber-200",
        "swatchHex": "#b45309",
    },
    {
        "code": "N",
        "displayCode": "N",
        "label": "Plantão Noturno (12x36)",
        "description": "Plantão noturno de 12 horas (19:00 - 07:00). Exige 36h após o turno.",
        "category": "noturno",
        "countsTowardCoverage": True,
        "isTwelveHour": True,
        "isStrict": True,
        "bgClass": "bg-indigo-50",
        "textClass": "text-indigo-900",
        "borderClass": "border-indigo-200",
        "swatchHex": "#3730a3",
    },
    {
        "code": "",
        "displayCode": "—",
        "label": "[Célula Vazia] — Descanso 36h",
        "description": "Descanso interjornada obrigatório de 36h entre plantões 12x36.",
        "category": "folga",
        "countsTowardCoverage": False,
        "isTwelveHour": False,
        "isStrict": True,
        "bgClass": "bg-white",
        "textClass": "text-slate-300",
        "borderClass": "border-slate-200",
        "swatchHex": "#94a3b8",
    },
    {
        "code": "F",
        "displayCode": "F",
        "label": "Folga Semanal",
        "description": "Folga regular aos domingos para diaristas ou folga programada.",
        "category": "folga",
        "countsTowardCoverage": False,
        "isTwelveHour": False,
        "isStrict": True,
        "bgClass": "bg-slate-100",
        "textClass": "text-slate-700",
        "borderClass": "border-slate-300",
        "swatchHex": "#475569",
    },
    {
        "code": "FF",
        "displayCode": "FF",
        "label": "Feriado",
        "description": "Feriado nacional/municipal para diaristas ou folga compensatória.",
        "category": "folga",
        "countsTowardCoverage": False,
        "isTwelveHour": False,
        "isStrict": True,
        "bgClass": "bg-purple-50",
        "textClass": "text-purple-900",
        "borderClass": "border-purple-200",
        "swatchHex": "#6b21a8",
    },
    {
        "code": "FERIAS",
        "displayCode": "FÉR",
        "label": "Férias",
        "description": "Colaborador em período de férias (não entra na cobertura diária).",
        "category": "ausencia",
        "countsTowardCoverage": False,
        "isTwelveHour": False,
        "isStrict": True,
        "bgClass": "bg-emerald-50",
        "textClass": "text-emerald-900",
        "borderClass": "border-emerald-200",
        "swatchHex": "#047857",
    },
    {
        "code": "AFASTAMENTO",
        "displayCode": "AF",
        "label": "Afastamento (INSS / Licença)",
        "description": "Afastado por licença médica/INSS (não entra na cobertura diária).",
        "category": "ausencia",
        "countsTowardCoverage": False,
        "isTwelveHour": False,
        "isStrict": True,
        "bgClass": "bg-rose-50",
        "textClass": "text-rose-900",
        "borderClass": "border-rose-200",
        "swatchHex": "#9f1239",
    },
]

# Dados iniciais da instituição e dos 5 setores hospitalares
SEED_INSTITUTION = {
    "name": "Hospital Santa Clara",
    "subtitle": "Diretoria Assistencial de Enfermagem",
    "documentTitle": "ESCALA DE TRABALHO MENSAL - ENFERMAGEM",
    "defaultYearMonth": "2026-12",
}

SEED_SECTORS = [
    {
        "id": "cti",
        "name": "CTI",
        "dividerLabel": "CTI — CENTRO DE TERAPIA INTENSIVA",
        "minNursesDay": 1,
        "minTechsDay": 3,
        "minNursesNight": 1,
        "minTechsNight": 3,
        "coordinatorName": "Enf. Mariana Vasconcelos",
        "coordinatorCoren": "COREN-SP 284.910",
        "managerName": "Enf. Helena Albuquerque",
        "managerCoren": "COREN-SP 112.408",
    },
    {
        "id": "pronto-atendimento",
        "name": "Pronto Atendimento",
        "dividerLabel": "PRONTO ATENDIMENTO",
        "minNursesDay": 1,
        "minTechsDay": 3,
        "minNursesNight": 1,
        "minTechsNight": 2,
        "coordinatorName": "Enf. Rafael Mendonça",
        "coordinatorCoren": "COREN-SP 319.442",
        "managerName": "Enf. Helena Albuquerque",
        "managerCoren": "COREN-SP 112.408",
    },
    {
        "id": "posto-enfermagem",
        "name": "Posto de Enfermagem",
        "dividerLabel": "POSTO DE ENFERMAGEM — INTERNAÇÃO",
        "minNursesDay": 1,
        "minTechsDay": 2,
        "minNursesNight": 1,
        "minTechsNight": 2,
        "coordinatorName": "Enf. Camila Nogueira",
        "coordinatorCoren": "COREN-SP 265.118",
        "managerName": "Enf. Helena Albuquerque",
        "managerCoren": "COREN-SP 112.408",
    },
    {
        "id": "bloco-cirurgico",
        "name": "Bloco Cirúrgico",
        "dividerLabel": "BLOCO CIRÚRGICO",
        "minNursesDay": 1,
        "minTechsDay": 2,
        "minNursesNight": 1,
        "minTechsNight": 2,
        "coordinatorName": "Enf. Patrícia Drummond",
        "coordinatorCoren": "COREN-SP 198.774",
        "managerName": "Enf. Helena Albuquerque",
        "managerCoren": "COREN-SP 112.408",
    },
    {
        "id": "centro-esterilizacao",
        "name": "Centro de Esterilização",
        "dividerLabel": "CENTRO DE ESTERILIZAÇÃO (CME)",
        "minNursesDay": 1,
        "minTechsDay": 2,
        "minNursesNight": 1,
        "minTechsNight": 1,
        "coordinatorName": "Enf. Beatriz Rezende",
        "coordinatorCoren": "COREN-SP 341.009",
        "managerName": "Enf. Helena Albuquerque",
        "managerCoren": "COREN-SP 112.408",
    },
]

SEED_HOLIDAYS = {
    "2026-10": [{"day": 12, "name": "Nossa Senhora Aparecida"}],
    "2026-11": [
        {"day": 2, "name": "Finados"},
        {"day": 15, "name": "Proclamação da República"},
        {"day": 20, "name": "Dia da Consciência Negra"},
    ],
    "2026-12": [{"day": 25, "name": "Natal"}],
    "2027-01": [{"day": 1, "name": "Confraternização Universal"}],
    "2027-02": [
        {"day": 15, "name": "Carnaval (Ponto Facultativo)"},
        {"day": 16, "name": "Carnaval"},
    ],
}

# Equipe inicial completa dos 5 setores (espelho de MOCK_API_DATA em App.tsx)
SEED_STAFF = [
    # ======================== SETOR 1: CTI ========================
    {"id": "cti-1", "sectorId": "cti", "coren": "112.408-ENF", "name": "Helena Albuquerque", "role": "Enfermeiro RT", "scheduleTime": "08:00 - 17:00", "group": "lideranca", "baseParity": "diarista", "vacationRanges": []},
    {"id": "cti-2", "sectorId": "cti", "coren": "284.910-ENF", "name": "Mariana Vasconcelos", "role": "Coordenador", "scheduleTime": "08:00 - 18:00", "group": "lideranca", "baseParity": "diarista", "vacationRanges": []},
    {"id": "cti-3", "sectorId": "cti", "coren": "412.881-ENF", "name": "Lucas Ferreira Gomes", "role": "Enfermeiro Assistencial", "scheduleTime": "07:00 - 19:00", "group": "diurno", "baseParity": "impar", "vacationRanges": []},
    {"id": "cti-4", "sectorId": "cti", "coren": "782.104-TE", "name": "Amanda Costa Ribeiro", "role": "Técnico de Enfermagem", "scheduleTime": "07:00 - 19:00", "group": "diurno", "baseParity": "impar", "vacationRanges": []},
    {"id": "cti-5", "sectorId": "cti", "coren": "801.392-TE", "name": "Rodrigo Teixeira Lima", "role": "Técnico de Enfermagem", "scheduleTime": "07:00 - 19:00", "group": "diurno", "baseParity": "impar", "vacationRanges": []},
    {"id": "cti-6", "sectorId": "cti", "coren": "815.440-TE", "name": "Fernanda Moraes Silva", "role": "Técnico de Enfermagem", "scheduleTime": "07:00 - 19:00", "group": "diurno", "baseParity": "impar", "vacationRanges": []},
    {"id": "cti-7", "sectorId": "cti", "coren": "459.012-ENF", "name": "Juliana Prado Santos", "role": "Enfermeiro Assistencial", "scheduleTime": "07:00 - 19:00", "group": "diurno", "baseParity": "par", "vacationRanges": []},
    {"id": "cti-8", "sectorId": "cti", "coren": "790.221-TE", "name": "Bruno Henrique Rocha", "role": "Técnico de Enfermagem", "scheduleTime": "07:00 - 19:00", "group": "diurno", "baseParity": "par", "vacationRanges": []},
    {"id": "cti-9", "sectorId": "cti", "coren": "842.519-TE", "name": "Tatiane Barbosa Melo", "role": "Técnico de Enfermagem", "scheduleTime": "07:00 - 19:00", "group": "diurno", "baseParity": "par", "vacationRanges": []},
    {"id": "cti-10", "sectorId": "cti", "coren": "883.112-TE", "name": "Cláudio Santana Dias", "role": "Técnico de Enfermagem", "scheduleTime": "07:00 - 19:00", "group": "diurno", "baseParity": "par", "vacationRanges": []},
    {"id": "cti-11", "sectorId": "cti", "coren": "490.331-ENF", "name": "Gabriela Duarte Pinto", "role": "Enfermeiro Assistencial", "scheduleTime": "19:00 - 07:00", "group": "noturno", "baseParity": "impar", "vacationRanges": []},
    {"id": "cti-12", "sectorId": "cti", "coren": "765.890-TE", "name": "Marcos Vinícius Alves", "role": "Técnico de Enfermagem", "scheduleTime": "19:00 - 07:00", "group": "noturno", "baseParity": "impar", "vacationRanges": []},
    {"id": "cti-13", "sectorId": "cti", "coren": "822.417-TE", "name": "Simone Oliveira Cunha", "role": "Técnico de Enfermagem", "scheduleTime": "19:00 - 07:00", "group": "noturno", "baseParity": "impar", "vacationRanges": []},
    {"id": "cti-14", "sectorId": "cti", "coren": "904.128-TE", "name": "Diego Carvalho Nunes", "role": "Técnico de Enfermagem", "scheduleTime": "19:00 - 07:00", "group": "noturno", "baseParity": "impar", "vacationRanges": []},
    {"id": "cti-15", "sectorId": "cti", "coren": "518.774-ENF", "name": "Thiago Augusto Borges", "role": "Enfermeiro Assistencial", "scheduleTime": "19:00 - 07:00", "group": "noturno", "baseParity": "par", "vacationRanges": []},
    {"id": "cti-16", "sectorId": "cti", "coren": "774.310-TE", "name": "Vanessa Pires Azevedo", "role": "Técnico de Enfermagem", "scheduleTime": "19:00 - 07:00", "group": "noturno", "baseParity": "par", "vacationRanges": []},
    {"id": "cti-17", "sectorId": "cti", "coren": "856.902-TE", "name": "Eduardo Martins Lopes", "role": "Técnico de Enfermagem", "scheduleTime": "19:00 - 07:00", "group": "noturno", "baseParity": "par", "vacationRanges": []},
    {"id": "cti-18", "sectorId": "cti", "coren": "911.653-TE", "name": "Priscila Castro Vieira", "role": "Técnico de Enfermagem", "scheduleTime": "19:00 - 07:00", "group": "noturno", "baseParity": "par", "vacationRanges": []},
    {"id": "cti-19", "sectorId": "cti", "coren": "920.415-TE", "name": "Ricardo Almeida Sousa", "role": "Técnico de Enfermagem", "scheduleTime": "07:00 - 19:00", "group": "diurno", "baseParity": "diarista", "regime": "volante", "ehFerista": True, "vacationRanges": []},
    {"id": "cti-20", "sectorId": "cti", "coren": "590.211-ENF", "name": "Aline Freitas Nogueira", "role": "Enfermeiro Assistencial", "scheduleTime": "07:00 - 19:00", "group": "diurno", "baseParity": "diarista", "regime": "volante", "ehFerista": True, "vacationRanges": []},

    # ======================== SETOR 2: PRONTO ATENDIMENTO ========================
    {"id": "pa-1", "sectorId": "pronto-atendimento", "coren": "112.408-ENF", "name": "Helena Albuquerque", "role": "Enfermeiro RT", "scheduleTime": "09:00 - 17:00", "group": "lideranca", "baseParity": "diarista", "vacationRanges": []},
    {"id": "pa-2", "sectorId": "pronto-atendimento", "coren": "319.442-ENF", "name": "Rafael Mendonça", "role": "Coordenador", "scheduleTime": "08:00 - 18:00", "group": "lideranca", "baseParity": "diarista", "vacationRanges": []},
    {"id": "pa-3", "sectorId": "pronto-atendimento", "coren": "433.901-ENF", "name": "Larissa Fonseca Moura", "role": "Enfermeiro Assistencial", "scheduleTime": "07:00 - 19:00", "group": "diurno", "baseParity": "impar", "vacationRanges": []},
    {"id": "pa-4", "sectorId": "pronto-atendimento", "coren": "710.224-TE", "name": "Fábio Júnior Batista", "role": "Técnico de Enfermagem", "scheduleTime": "07:00 - 19:00", "group": "diurno", "baseParity": "impar", "vacationRanges": []},
    {"id": "pa-5", "sectorId": "pronto-atendimento", "coren": "755.318-TE", "name": "Aline Moreira Ramos", "role": "Técnico de Enfermagem", "scheduleTime": "07:00 - 19:00", "group": "diurno", "baseParity": "impar", "vacationRanges": []},
    {"id": "pa-6", "sectorId": "pronto-atendimento", "coren": "820.119-TE", "name": "Renan Siqueira Campos", "role": "Técnico de Enfermagem", "scheduleTime": "07:00 - 19:00", "group": "diurno", "baseParity": "impar", "vacationRanges": []},
    {"id": "pa-7", "sectorId": "pronto-atendimento", "coren": "478.204-ENF", "name": "Carolina Macedo Reis", "role": "Enfermeiro Assistencial", "scheduleTime": "07:00 - 19:00", "group": "diurno", "baseParity": "par", "vacationRanges": []},
    {"id": "pa-8", "sectorId": "pronto-atendimento", "coren": "741.883-TE", "name": "Gustavo Neves Corrêa", "role": "Técnico de Enfermagem", "scheduleTime": "07:00 - 19:00", "group": "diurno", "baseParity": "par", "vacationRanges": []},
    {"id": "pa-9", "sectorId": "pronto-atendimento", "coren": "798.552-TE", "name": "Jéssica Andrade Luz", "role": "Técnico de Enfermagem", "scheduleTime": "07:00 - 19:00", "group": "diurno", "baseParity": "par", "vacationRanges": []},
    {"id": "pa-10", "sectorId": "pronto-atendimento", "coren": "833.401-TE", "name": "Danilo Souza Freitas", "role": "Técnico de Enfermagem", "scheduleTime": "07:00 - 19:00", "group": "diurno", "baseParity": "par", "vacationRanges": [{"id": "vac-pa-10", "startDate": "2026-12-10", "endDate": "2026-12-24", "type": "FERIAS"}]},
    {"id": "pa-11", "sectorId": "pronto-atendimento", "coren": "502.617-ENF", "name": "Matheus Cardoso Braga", "role": "Enfermeiro Assistencial", "scheduleTime": "19:00 - 07:00", "group": "noturno", "baseParity": "impar", "vacationRanges": []},
    {"id": "pa-12", "sectorId": "pronto-atendimento", "coren": "788.940-TE", "name": "Luciana Farias Costa", "role": "Técnico de Enfermagem", "scheduleTime": "19:00 - 07:00", "group": "noturno", "baseParity": "impar", "vacationRanges": []},
    {"id": "pa-13", "sectorId": "pronto-atendimento", "coren": "849.003-TE", "name": "Wellington Barros Dias", "role": "Técnico de Enfermagem", "scheduleTime": "19:00 - 07:00", "group": "noturno", "baseParity": "impar", "vacationRanges": []},
    {"id": "pa-14", "sectorId": "pronto-atendimento", "coren": "531.148-ENF", "name": "Natália Monteiro Leal", "role": "Enfermeiro Assistencial", "scheduleTime": "19:00 - 07:00", "group": "noturno", "baseParity": "par", "vacationRanges": []},
    {"id": "pa-15", "sectorId": "pronto-atendimento", "coren": "811.720-TE", "name": "César Augusto Teles", "role": "Técnico de Enfermagem", "scheduleTime": "19:00 - 07:00", "group": "noturno", "baseParity": "par", "vacationRanges": []},
    {"id": "pa-16", "sectorId": "pronto-atendimento", "coren": "872.605-TE", "name": "Elaine Cristina Paiva", "role": "Técnico de Enfermagem", "scheduleTime": "19:00 - 07:00", "group": "noturno", "baseParity": "par", "vacationRanges": []},
    {"id": "pa-17", "sectorId": "pronto-atendimento", "coren": "935.102-TE", "name": "Camila Duarte Ferreira", "role": "Técnico de Enfermagem", "scheduleTime": "07:00 - 19:00", "group": "diurno", "baseParity": "diarista", "regime": "volante", "ehFerista": True, "vacationRanges": []},
    {"id": "pa-18", "sectorId": "pronto-atendimento", "coren": "604.882-ENF", "name": "Rafael Nogueira Costa", "role": "Enfermeiro Assistencial", "scheduleTime": "07:00 - 19:00", "group": "diurno", "baseParity": "diarista", "regime": "volante", "ehFerista": True, "vacationRanges": []},

    # ======================== SETOR 3: POSTO DE ENFERMAGEM ========================
    {"id": "pe-1", "sectorId": "posto-enfermagem", "coren": "112.408-ENF", "name": "Helena Albuquerque", "role": "Enfermeiro RT", "scheduleTime": "09:00 - 17:00", "group": "lideranca", "baseParity": "diarista", "vacationRanges": []},
    {"id": "pe-2", "sectorId": "posto-enfermagem", "coren": "265.118-ENF", "name": "Camila Nogueira", "role": "Coordenador", "scheduleTime": "08:00 - 18:00", "group": "lideranca", "baseParity": "diarista", "vacationRanges": []},
    {"id": "pe-3", "sectorId": "posto-enfermagem", "coren": "421.550-ENF", "name": "Débora Rocha Medeiros", "role": "Enfermeiro Assistencial", "scheduleTime": "07:00 - 19:00", "group": "diurno", "baseParity": "impar", "vacationRanges": []},
    {"id": "pe-4", "sectorId": "posto-enfermagem", "coren": "702.411-TE", "name": "Kátia Regina Soares", "role": "Técnico de Enfermagem", "scheduleTime": "07:00 - 19:00", "group": "diurno", "baseParity": "impar", "vacationRanges": []},
    {"id": "pe-5", "sectorId": "posto-enfermagem", "coren": "734.909-TE", "name": "Paulo Sérgio Tavares", "role": "Técnico de Enfermagem", "scheduleTime": "07:00 - 19:00", "group": "diurno", "baseParity": "impar", "vacationRanges": []},
    {"id": "pe-6", "sectorId": "posto-enfermagem", "coren": "488.120-ENF", "name": "Renata Vieira Queiroz", "role": "Enfermeiro Assistencial", "scheduleTime": "07:00 - 19:00", "group": "diurno", "baseParity": "par", "vacationRanges": []},
    {"id": "pe-7", "sectorId": "posto-enfermagem", "coren": "762.300-TE", "name": "Sandra Helena Peixoto", "role": "Técnico de Enfermagem", "scheduleTime": "07:00 - 19:00", "group": "diurno", "baseParity": "par", "vacationRanges": []},
    {"id": "pe-8", "sectorId": "posto-enfermagem", "coren": "809.442-TE", "name": "Leandro Bezerra Cruz", "role": "Técnico de Enfermagem", "scheduleTime": "07:00 - 19:00", "group": "diurno", "baseParity": "par", "vacationRanges": []},
    {"id": "pe-9", "sectorId": "posto-enfermagem", "coren": "514.902-ENF", "name": "Isabela Guimaraes Vaz", "role": "Enfermeiro Assistencial", "scheduleTime": "19:00 - 07:00", "group": "noturno", "baseParity": "impar", "vacationRanges": []},
    {"id": "pe-10", "sectorId": "posto-enfermagem", "coren": "779.115-TE", "name": "Márcio Antunes Brito", "role": "Técnico de Enfermagem", "scheduleTime": "19:00 - 07:00", "group": "noturno", "baseParity": "impar", "vacationRanges": []},
    {"id": "pe-11", "sectorId": "posto-enfermagem", "coren": "814.660-TE", "name": "Cláudia Regina Sales", "role": "Técnico de Enfermagem", "scheduleTime": "19:00 - 07:00", "group": "noturno", "baseParity": "impar", "vacationRanges": []},
    {"id": "pe-12", "sectorId": "posto-enfermagem", "coren": "549.302-ENF", "name": "Felipe Moura Assunção", "role": "Enfermeiro Assistencial", "scheduleTime": "19:00 - 07:00", "group": "noturno", "baseParity": "par", "vacationRanges": []},
    {"id": "pe-13", "sectorId": "posto-enfermagem", "coren": "793.841-TE", "name": "Adriana Lopes Machado", "role": "Técnico de Enfermagem", "scheduleTime": "19:00 - 07:00", "group": "noturno", "baseParity": "par", "vacationRanges": []},
    {"id": "pe-14", "sectorId": "posto-enfermagem", "coren": "830.517-TE", "name": "Vítor Hugo Rezende", "role": "Técnico de Enfermagem", "scheduleTime": "19:00 - 07:00", "group": "noturno", "baseParity": "par", "vacationRanges": []},

    # ======================== SETOR 4: BLOCO CIRÚRGICO ========================
    {"id": "bc-1", "sectorId": "bloco-cirurgico", "coren": "112.408-ENF", "name": "Helena Albuquerque", "role": "Enfermeiro RT", "scheduleTime": "08:00 - 17:00", "group": "lideranca", "baseParity": "diarista", "vacationRanges": []},
    {"id": "bc-2", "sectorId": "bloco-cirurgico", "coren": "198.774-ENF", "name": "Patrícia Drummond", "role": "Coordenador", "scheduleTime": "08:00 - 18:00", "group": "lideranca", "baseParity": "diarista", "vacationRanges": []},
    {"id": "bc-3", "sectorId": "bloco-cirurgico", "coren": "445.091-ENF", "name": "Eduardo Fontes Arantes", "role": "Enfermeiro Assistencial", "scheduleTime": "07:00 - 19:00", "group": "diurno", "baseParity": "impar", "vacationRanges": []},
    {"id": "bc-4", "sectorId": "bloco-cirurgico", "coren": "721.844-TE", "name": "Sílvia Mara Coutinho", "role": "Técnico de Enfermagem", "scheduleTime": "07:00 - 19:00", "group": "diurno", "baseParity": "impar", "vacationRanges": []},
    {"id": "bc-5", "sectorId": "bloco-cirurgico", "coren": "769.103-TE", "name": "André Luiz Sampaio", "role": "Técnico de Enfermagem", "scheduleTime": "07:00 - 19:00", "group": "diurno", "baseParity": "impar", "vacationRanges": []},
    {"id": "bc-6", "sectorId": "bloco-cirurgico", "coren": "497.630-ENF", "name": "Monique Teixeira Lemos", "role": "Enfermeiro Assistencial", "scheduleTime": "07:00 - 19:00", "group": "diurno", "baseParity": "par", "vacationRanges": []},
    {"id": "bc-7", "sectorId": "bloco-cirurgico", "coren": "784.229-TE", "name": "Rosana Duarte Pacheco", "role": "Técnico de Enfermagem", "scheduleTime": "07:00 - 19:00", "group": "diurno", "baseParity": "par", "vacationRanges": []},
    {"id": "bc-8", "sectorId": "bloco-cirurgico", "coren": "828.910-TE", "name": "Everton Gomes Dantas", "role": "Técnico de Enfermagem", "scheduleTime": "07:00 - 19:00", "group": "diurno", "baseParity": "par", "vacationRanges": []},
    {"id": "bc-9", "sectorId": "bloco-cirurgico", "coren": "522.410-ENF", "name": "Bárbara Neves Silveira", "role": "Enfermeiro Assistencial", "scheduleTime": "19:00 - 07:00", "group": "noturno", "baseParity": "impar", "vacationRanges": []},
    {"id": "bc-10", "sectorId": "bloco-cirurgico", "coren": "795.331-TE", "name": "Cristiano Braga Moura", "role": "Técnico de Enfermagem", "scheduleTime": "19:00 - 07:00", "group": "noturno", "baseParity": "impar", "vacationRanges": []},
    {"id": "bc-11", "sectorId": "bloco-cirurgico", "coren": "841.102-TE", "name": "Tânia Regina Bastos", "role": "Técnico de Enfermagem", "scheduleTime": "19:00 - 07:00", "group": "noturno", "baseParity": "impar", "vacationRanges": []},
    {"id": "bc-12", "sectorId": "bloco-cirurgico", "coren": "560.788-ENF", "name": "Vinícius Rocha Galvão", "role": "Enfermeiro Assistencial", "scheduleTime": "19:00 - 07:00", "group": "noturno", "baseParity": "par", "vacationRanges": []},
    {"id": "bc-13", "sectorId": "bloco-cirurgico", "coren": "804.991-TE", "name": "Mônica Alves Figueiredo", "role": "Técnico de Enfermagem", "scheduleTime": "19:00 - 07:00", "group": "noturno", "baseParity": "par", "vacationRanges": []},
    {"id": "bc-14", "sectorId": "bloco-cirurgico", "coren": "866.412-TE", "name": "Jean Carlos Guimarães", "role": "Técnico de Enfermagem", "scheduleTime": "19:00 - 07:00", "group": "noturno", "baseParity": "par", "vacationRanges": []},

    # ======================== SETOR 5: CENTRO DE ESTERILIZAÇÃO ========================
    {"id": "cme-1", "sectorId": "centro-esterilizacao", "coren": "112.408-ENF", "name": "Helena Albuquerque", "role": "Enfermeiro RT", "scheduleTime": "09:00 - 17:00", "group": "lideranca", "baseParity": "diarista", "vacationRanges": []},
    {"id": "cme-2", "sectorId": "centro-esterilizacao", "coren": "341.009-ENF", "name": "Beatriz Rezende", "role": "Coordenador", "scheduleTime": "08:00 - 18:00", "group": "lideranca", "baseParity": "diarista", "vacationRanges": []},
    {"id": "cme-3", "sectorId": "centro-esterilizacao", "coren": "461.298-ENF", "name": "Daniela Ferreira Costa", "role": "Enfermeiro Assistencial", "scheduleTime": "07:00 - 19:00", "group": "diurno", "baseParity": "impar", "vacationRanges": []},
    {"id": "cme-4", "sectorId": "centro-esterilizacao", "coren": "718.504-TE", "name": "Marta Cristina Nogueira", "role": "Técnico de Enfermagem", "scheduleTime": "07:00 - 19:00", "group": "diurno", "baseParity": "impar", "vacationRanges": []},
    {"id": "cme-5", "sectorId": "centro-esterilizacao", "coren": "760.812-TE", "name": "Sérgio Ricardo Almeida", "role": "Técnico de Enfermagem", "scheduleTime": "07:00 - 19:00", "group": "diurno", "baseParity": "impar", "vacationRanges": []},
    {"id": "cme-6", "sectorId": "centro-esterilizacao", "coren": "508.433-ENF", "name": "Lívia Barros Mendonça", "role": "Enfermeiro Assistencial", "scheduleTime": "07:00 - 19:00", "group": "diurno", "baseParity": "par", "vacationRanges": []},
    {"id": "cme-7", "sectorId": "centro-esterilizacao", "coren": "749.118-TE", "name": "Fabiana Gomes Ribeiro", "role": "Técnico de Enfermagem", "scheduleTime": "07:00 - 19:00", "group": "diurno", "baseParity": "par", "vacationRanges": []},
    {"id": "cme-8", "sectorId": "centro-esterilizacao", "coren": "817.630-TE", "name": "Emerson Pereira Matos", "role": "Técnico de Enfermagem", "scheduleTime": "07:00 - 19:00", "group": "diurno", "baseParity": "par", "vacationRanges": [{"id": "vac-cme-8", "startDate": "2026-12-01", "endDate": "2026-12-15", "type": "AFASTAMENTO"}]},
    {"id": "cme-9", "sectorId": "centro-esterilizacao", "coren": "539.772-ENF", "name": "Carla Juliana Barbosa", "role": "Enfermeiro Assistencial", "scheduleTime": "19:00 - 07:00", "group": "noturno", "baseParity": "impar", "vacationRanges": []},
    {"id": "cme-10", "sectorId": "centro-esterilizacao", "coren": "777.904-TE", "name": "Josiane Moura Silva", "role": "Técnico de Enfermagem", "scheduleTime": "19:00 - 07:00", "group": "noturno", "baseParity": "impar", "vacationRanges": []},
    {"id": "cme-11", "sectorId": "centro-esterilizacao", "coren": "571.015-ENF", "name": "Henrique Vieira Campos", "role": "Enfermeiro Assistencial", "scheduleTime": "19:00 - 07:00", "group": "noturno", "baseParity": "par", "vacationRanges": []},
    {"id": "cme-12", "sectorId": "centro-esterilizacao", "coren": "803.225-TE", "name": "Valéria Aparecida Dias", "role": "Técnico de Enfermagem", "scheduleTime": "19:00 - 07:00", "group": "noturno", "baseParity": "par", "vacationRanges": []},
    {"id": "cme-13", "sectorId": "centro-esterilizacao", "coren": "944.718-TE", "name": "Lúcia Helena Prado", "role": "Técnico de Enfermagem", "scheduleTime": "07:00 - 19:00", "group": "diurno", "baseParity": "diarista", "regime": "volante", "ehFerista": True, "vacationRanges": []},
]


def get_connection(db_path: Optional[Path] = None) -> sqlite3.Connection:
    """
    Abre uma conexão com o SQLite (`dados/escalas.db` ou caminho customizado de teste).
    Ativa chaves estrangeiras e respeita `wal_mode` configurado em `config.ini`.
    """
    cfg = get_active_config()
    target_path = (
        resolve_db_path(str(db_path))
        if db_path is not None
        else resolve_db_path(cfg.banco_dados.db_path)
    )
    conn = sqlite3.connect(target_path, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.execute("PRAGMA busy_timeout = 5000;")
    if cfg.banco_dados.wal_mode:
        conn.execute("PRAGMA journal_mode = WAL;")
    return conn


def create_tables(conn: sqlite3.Connection) -> None:
    """Cria todas as tabelas do esquema caso ainda não existam e aplica migrações seguras."""
    conn.executescript(
        """
        -- Dados da instituição e mês inicial padrão
        CREATE TABLE IF NOT EXISTS institution_config (
            id INTEGER PRIMARY KEY CHECK (id = 1),
            name TEXT NOT NULL,
            subtitle TEXT NOT NULL,
            document_title TEXT NOT NULL,
            default_year_month TEXT NOT NULL
        );

        -- Setores hospitalares, limites mínimos de cobertura e responsáveis por assinatura
        CREATE TABLE IF NOT EXISTS sectors (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            divider_label TEXT NOT NULL,
            min_nurses_day INTEGER NOT NULL DEFAULT 1,
            min_techs_day INTEGER NOT NULL DEFAULT 2,
            min_nurses_night INTEGER NOT NULL DEFAULT 1,
            min_techs_night INTEGER NOT NULL DEFAULT 2,
            coordinator_name TEXT NOT NULL,
            coordinator_coren TEXT NOT NULL,
            manager_name TEXT NOT NULL,
            manager_coren TEXT NOT NULL,
            sort_order INTEGER NOT NULL DEFAULT 0
        );

        -- Colaboradores vinculados aos setores (inclui flag eh_ferista e regime de escala)
        CREATE TABLE IF NOT EXISTS staff (
            id TEXT PRIMARY KEY,
            sector_id TEXT NOT NULL,
            coren TEXT NOT NULL,
            name TEXT NOT NULL,
            role TEXT NOT NULL,
            schedule_time TEXT NOT NULL,
            group_name TEXT NOT NULL,
            base_parity TEXT NOT NULL,
            regime TEXT NOT NULL DEFAULT '12x36',
            eh_ferista INTEGER NOT NULL DEFAULT 0,
            FOREIGN KEY (sector_id) REFERENCES sectors(id) ON DELETE CASCADE
        );

        -- Períodos programados de férias ou afastamento
        CREATE TABLE IF NOT EXISTS vacation_ranges (
            id TEXT PRIMARY KEY,
            staff_id TEXT NOT NULL,
            start_date TEXT NOT NULL,
            end_date TEXT NOT NULL,
            type TEXT NOT NULL,
            FOREIGN KEY (staff_id) REFERENCES staff(id) ON DELETE CASCADE
        );

        -- Dicionário de siglas oficiais (is_strict = 1) e personalizadas (is_strict = 0)
        CREATE TABLE IF NOT EXISTS shift_codes (
            code TEXT PRIMARY KEY,
            display_code TEXT NOT NULL,
            label TEXT NOT NULL,
            description TEXT NOT NULL,
            category TEXT NOT NULL,
            counts_toward_coverage INTEGER NOT NULL DEFAULT 0,
            is_twelve_hour INTEGER NOT NULL DEFAULT 0,
            is_strict INTEGER NOT NULL DEFAULT 0,
            bg_class TEXT NOT NULL,
            text_class TEXT NOT NULL,
            border_class TEXT NOT NULL,
            swatch_hex TEXT NOT NULL,
            sort_order INTEGER NOT NULL DEFAULT 0
        );

        -- Feriados cadastrados por mês/ano (YYYY-MM)
        CREATE TABLE IF NOT EXISTS holidays (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            year_month TEXT NOT NULL,
            day INTEGER NOT NULL,
            name TEXT NOT NULL,
            UNIQUE (year_month, day)
        );

        -- Controle de quais pares (setor, mês/ano) já foram materializados no banco
        CREATE TABLE IF NOT EXISTS generated_months (
            sector_id TEXT NOT NULL,
            year_month TEXT NOT NULL,
            PRIMARY KEY (sector_id, year_month),
            FOREIGN KEY (sector_id) REFERENCES sectors(id) ON DELETE CASCADE
        );

        -- Células diárias da escala: (setor, mês/ano, colaborador, dia) -> sigla
        CREATE TABLE IF NOT EXISTS schedule_entries (
            sector_id TEXT NOT NULL,
            year_month TEXT NOT NULL,
            staff_id TEXT NOT NULL,
            day INTEGER NOT NULL,
            shift_code TEXT NOT NULL,
            PRIMARY KEY (sector_id, year_month, staff_id, day),
            FOREIGN KEY (sector_id) REFERENCES sectors(id) ON DELETE CASCADE,
            FOREIGN KEY (staff_id) REFERENCES staff(id) ON DELETE CASCADE
        );

        -- Controle de trocas de plantão entre colaboradores (fluxo PENDENTE -> APROVADA / RECUSADA)
        CREATE TABLE IF NOT EXISTS trocas_plantao (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            escala_id TEXT NOT NULL,
            solicitante_id TEXT NOT NULL,
            substituto_id TEXT NOT NULL,
            dia INTEGER NOT NULL,
            turno TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'PENDENTE' CHECK (status IN ('PENDENTE', 'APROVADA', 'RECUSADA')),
            criado_em TEXT NOT NULL,
            avaliado_em TEXT,
            FOREIGN KEY (solicitante_id) REFERENCES staff(id) ON DELETE CASCADE,
            FOREIGN KEY (substituto_id) REFERENCES staff(id) ON DELETE CASCADE
        );

        -- Índices para acelerar consultas por setor/mês, colaborador e trocas
        CREATE INDEX IF NOT EXISTS idx_staff_sector ON staff(sector_id);
        CREATE INDEX IF NOT EXISTS idx_vac_staff ON vacation_ranges(staff_id);
        CREATE INDEX IF NOT EXISTS idx_holidays_ym ON holidays(year_month);
        CREATE INDEX IF NOT EXISTS idx_sched_lookup ON schedule_entries(sector_id, year_month);
        CREATE INDEX IF NOT EXISTS idx_trocas_escala ON trocas_plantao(escala_id, status);
        """
    )

    # Migração idempotente para bancos `escala.db` já existentes antes desta atualização
    staff_cols = {
        row["name"] for row in conn.execute("PRAGMA table_info(staff)").fetchall()
    }
    if "eh_ferista" not in staff_cols:
        conn.execute("ALTER TABLE staff ADD COLUMN eh_ferista INTEGER NOT NULL DEFAULT 0;")
    if "regime" not in staff_cols:
        conn.execute("ALTER TABLE staff ADD COLUMN regime TEXT NOT NULL DEFAULT '12x36';")
        conn.execute("UPDATE staff SET regime = 'diarista' WHERE group_name = 'lideranca';")

    conn.commit()


def seed_initial_data(conn: sqlite3.Connection) -> bool:
    """
    Popula o banco na primeira execução caso ainda não exista instituição cadastrada.
    Retorna True se o seed foi executado agora, False se o banco já possuía dados.
    """
    existing = conn.execute("SELECT COUNT(*) AS total FROM institution_config").fetchone()
    if existing and existing["total"] > 0:
        return False

    # 1. Insere configuração institucional
    conn.execute(
        """
        INSERT INTO institution_config (id, name, subtitle, document_title, default_year_month)
        VALUES (1, ?, ?, ?, ?)
        """,
        (
            SEED_INSTITUTION["name"],
            SEED_INSTITUTION["subtitle"],
            SEED_INSTITUTION["documentTitle"],
            SEED_INSTITUTION["defaultYearMonth"],
        ),
    )

    # 2. Insere os 5 setores hospitalares preservando a ordem original
    for idx, sec in enumerate(SEED_SECTORS):
        conn.execute(
            """
            INSERT INTO sectors (
                id, name, divider_label,
                min_nurses_day, min_techs_day, min_nurses_night, min_techs_night,
                coordinator_name, coordinator_coren, manager_name, manager_coren, sort_order
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                sec["id"],
                sec["name"],
                sec["dividerLabel"],
                sec["minNursesDay"],
                sec["minTechsDay"],
                sec["minNursesNight"],
                sec["minTechsNight"],
                sec["coordinatorName"],
                sec["coordinatorCoren"],
                sec["managerName"],
                sec["managerCoren"],
                idx,
            ),
        )

    # 3. Insere as 9 siglas oficiais no dicionário
    for idx, code_def in enumerate(SEED_SHIFT_DICTIONARY):
        conn.execute(
            """
            INSERT INTO shift_codes (
                code, display_code, label, description, category,
                counts_toward_coverage, is_twelve_hour, is_strict,
                bg_class, text_class, border_class, swatch_hex, sort_order
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                code_def["code"],
                code_def["displayCode"],
                code_def["label"],
                code_def["description"],
                code_def["category"],
                1 if code_def["countsTowardCoverage"] else 0,
                1 if code_def["isTwelveHour"] else 0,
                1 if code_def["isStrict"] else 0,
                code_def["bgClass"],
                code_def["textClass"],
                code_def["borderClass"],
                code_def["swatchHex"],
                idx,
            ),
        )

    # 4. Insere os feriados iniciais
    for ym, entries in SEED_HOLIDAYS.items():
        for entry in entries:
            conn.execute(
                "INSERT INTO holidays (year_month, day, name) VALUES (?, ?, ?)",
                (ym, entry["day"], entry["name"]),
            )

    # 5. Insere os colaboradores e suas férias/afastamentos iniciais
    for member in SEED_STAFF:
        default_regime = "diarista" if member["group"] == "lideranca" else "12x36"
        regime = member.get("regime", default_regime)
        eh_ferista = 1 if member.get("ehFerista", False) else 0
        conn.execute(
            """
            INSERT INTO staff (
                id, sector_id, coren, name, role, schedule_time,
                group_name, base_parity, regime, eh_ferista
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                member["id"],
                member["sectorId"],
                member["coren"],
                member["name"],
                member["role"],
                member["scheduleTime"],
                member["group"],
                member["baseParity"],
                regime,
                eh_ferista,
            ),
        )
        for vr in member["vacationRanges"]:
            conn.execute(
                """
                INSERT INTO vacation_ranges (id, staff_id, start_date, end_date, type)
                VALUES (?, ?, ?, ?, ?)
                """,
                (vr["id"], member["id"], vr["startDate"], vr["endDate"], vr["type"]),
            )

    conn.commit()
    return True
