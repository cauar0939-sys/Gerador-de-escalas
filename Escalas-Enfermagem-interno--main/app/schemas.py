"""
Esquemas Pydantic do sistema EscalaEnf.

Este módulo define e valida todos os contratos de entrada e saída da API REST,
espelhando fielmente a estrutura definida em `Front-end/database-schema.json`.
"""

from typing import Dict, List, Literal, Optional
from pydantic import BaseModel, Field


# ============================================================================
# 1. TIPOS LITERAIS DO DOMÍNIO HOSPITALAR
# ============================================================================

StaffGroup = Literal["lideranca", "diurno", "noturno"]
ParityType = Literal["diarista", "impar", "par"]
RegimeType = Literal["12x36", "5x2", "6x1", "diarista", "volante"]
StaffRole = Literal[
    "Enfermeiro RT",
    "Coordenador",
    "Enfermeiro Assistencial",
    "Técnico de Enfermagem",
]
ShiftCategory = Literal["lideranca", "diurno", "noturno", "folga", "ausencia"]
VacationType = Literal["FERIAS", "AFASTAMENTO"]
TrocaStatus = Literal["PENDENTE", "APROVADA", "RECUSADA"]


# ============================================================================
# 2. MODELOS ESPELHO DO DATABASE-SCHEMA.JSON
# ============================================================================

class InstitutionSchema(BaseModel):
    """Dados institucionais exibidos no cabeçalho das telas e na impressão."""

    name: str
    subtitle: str
    documentTitle: str


class SectorConfigSchema(BaseModel):
    """Configuração de setor hospitalar, metas de cobertura e assinaturas."""

    id: str
    name: str
    dividerLabel: str
    minNursesDay: int = Field(ge=0)
    minTechsDay: int = Field(ge=0)
    minNursesNight: int = Field(ge=0)
    minTechsNight: int = Field(ge=0)
    coordinatorName: str
    coordinatorCoren: str
    managerName: str
    managerCoren: str


class SectorUpdatePayload(BaseModel):
    """Campos editáveis na aba Regras e Feriados para um setor."""

    minNursesDay: int = Field(ge=1, le=50)
    minTechsDay: int = Field(ge=0, le=100)
    minNursesNight: int = Field(ge=1, le=50)
    minTechsNight: int = Field(ge=0, le=100)
    coordinatorName: str = Field(min_length=1)
    coordinatorCoren: str = Field(min_length=1)
    managerName: str = Field(min_length=1)
    managerCoren: str = Field(min_length=1)


class VacationRangeSchema(BaseModel):
    """Período de férias ou afastamento cadastrado para um colaborador."""

    id: str
    startDate: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    endDate: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    type: VacationType


class VacationCreatePayload(BaseModel):
    """Dados enviados ao programar férias ou afastamento na aba Equipe."""

    startDate: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    endDate: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    type: VacationType


class StaffMemberSchema(BaseModel):
    """Dados completos de um profissional vinculado a um setor."""

    id: str
    sectorId: str
    coren: str
    name: str
    role: StaffRole
    scheduleTime: str
    group: StaffGroup
    baseParity: ParityType
    regime: RegimeType = "12x36"
    ehFerista: bool = False
    vacationRanges: List[VacationRangeSchema] = []


class StaffCreatePayload(BaseModel):
    """Payload para criação de um novo colaborador no setor."""

    sectorId: str
    coren: str = Field(min_length=1)
    name: str = Field(min_length=1)
    role: StaffRole
    scheduleTime: str = Field(min_length=1)
    group: StaffGroup
    baseParity: ParityType = "impar"
    regime: RegimeType = "12x36"
    ehFerista: bool = False
    yearMonth: Optional[str] = Field(default=None, pattern=r"^\d{4}-\d{2}$")


class StaffUpdatePayload(BaseModel):
    """Payload para edição dos dados cadastrais de um colaborador."""

    coren: str = Field(min_length=1)
    name: str = Field(min_length=1)
    role: StaffRole
    scheduleTime: str = Field(min_length=1)
    group: StaffGroup
    baseParity: ParityType
    regime: RegimeType = "12x36"
    ehFerista: bool = False


class ShiftCodeDefinitionSchema(BaseModel):
    """Definição de sigla de turno/folga/ausência do dicionário."""

    code: str = Field(max_length=11)
    displayCode: str
    label: str
    description: str
    category: ShiftCategory
    countsTowardCoverage: bool
    isTwelveHour: bool
    isStrict: bool
    bgClass: str
    textClass: str
    borderClass: str
    swatchHex: str = Field(pattern=r"^#[0-9A-Fa-f]{6}$")


class ShiftCodeCreatePayload(BaseModel):
    """Payload para criação de uma nova sigla personalizada na aba Regras."""

    code: str = Field(min_length=1, max_length=6)
    label: str = Field(min_length=1)
    description: str = ""
    category: ShiftCategory
    countsTowardCoverage: bool = True
    isTwelveHour: bool = False
    presetId: str = "teal"


class HolidayEntrySchema(BaseModel):
    """Feriado cadastrado em um determinado mês/ano."""

    day: int = Field(ge=1, le=31)
    name: str = Field(min_length=1)


class HolidayCreatePayload(BaseModel):
    """Payload para incluir/atualizar feriado em um mês/ano específico."""

    yearMonth: str = Field(pattern=r"^\d{4}-\d{2}$")
    day: int = Field(ge=1, le=31)
    name: str = Field(min_length=1)


# ============================================================================
# 3. MODELOS DE RESPOSTA DA GRADE E VALIDAÇÃO OPERACIONAL
# ============================================================================

class CellUpdatePayload(BaseModel):
    """Payload ao clicar e alterar uma célula (ou bloco de férias) na grade."""

    sectorId: str
    yearMonth: str = Field(pattern=r"^\d{4}-\d{2}$")
    staffId: str
    day: int = Field(ge=1, le=31)
    rangeEnd: Optional[int] = Field(default=None, ge=1, le=31)
    shiftCode: str = Field(max_length=11)


class ScheduleGeneratePayload(BaseModel):
    """Payload para acionar a geração automática determinística de um setor/mês."""

    sectorId: str
    yearMonth: str = Field(pattern=r"^\d{4}-\d{2}$")


class ValidationIssueSchema(BaseModel):
    """Representa um erro crítico ou alerta de cobertura encontrado pelo validador."""

    id: str
    type: Literal["interjornada", "sem_enfermeiro", "deficit_cobertura"]
    severity: Literal["error", "warning"]
    day: int
    staffId: Optional[str] = None
    staffName: Optional[str] = None
    shift: Optional[Literal["D", "N"]] = None
    message: str


class DailyCoverageSchema(BaseModel):
    """Contagem diária de enfermeiros e técnicos nos turnos Diurno e Noturno."""

    dayNurses: int
    dayTechs: int
    nightNurses: int
    nightTechs: int
    hasDayAlert: bool
    hasNightAlert: bool


class ValidationResultSchema(BaseModel):
    """Resultado completo da auditoria em tempo real de um mês."""

    issues: List[ValidationIssueSchema]
    cellErrorMap: Dict[str, List[str]]
    dailyCoverage: Dict[str, DailyCoverageSchema]
    errorCount: int
    warningCount: int


class ScheduleResponseSchema(BaseModel):
    """Payload completo retornado para renderizar a Escala e a Impressão."""

    sector: SectorConfigSchema
    yearMonth: str
    prevYearMonth: str
    daysInMonth: int
    prevDaysCount: int
    holidays: List[HolidayEntrySchema]
    staff: List[StaffMemberSchema]
    grid: Dict[str, Dict[str, str]]
    prevLastDay: Dict[str, str]
    validation: ValidationResultSchema
    pendingTrocasCount: int = 0


# ============================================================================
# 4. MODELOS DO FLUXO DE TROCAS DE PLANTÃO
# ============================================================================

class TrocaCreatePayload(BaseModel):
    """Payload para solicitar uma nova troca de plantão (sempre criada como PENDENTE)."""

    escalaId: str = Field(pattern=r"^[a-z0-9-]+::\d{4}-\d{2}$")
    solicitanteId: str = Field(min_length=1)
    substitutoId: str = Field(min_length=1)
    dia: int = Field(ge=1, le=31)
    turno: Optional[str] = None


class TrocaSchema(BaseModel):
    """Representação completa de uma solicitação de troca de plantão."""

    id: int
    escalaId: str
    solicitanteId: str
    solicitanteNome: str = ""
    solicitanteFuncao: str = ""
    substitutoId: str
    substitutoNome: str = ""
    substitutoFuncao: str = ""
    dia: int
    turno: str
    status: TrocaStatus
    criadoEm: str
    avaliadoEm: Optional[str] = None
