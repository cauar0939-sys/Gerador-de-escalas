/**
 * Controlador principal do Front-end leve (HTML5 + CSS3 + JS puro).
 *
 * Responsável apenas pela interface, filtros visuais e interação com o usuário;
 * toda persistência (SQLite `escala.db`), geração 12x36, validação de interjornada
 * e exportação (.xlsx, .csv, .json) acontecem no Backend Python (FastAPI).
 */

import { api } from './api.js';

const WEEKDAY_INITIALS = ['D', 'S', 'T', 'Q', 'Q', 'S', 'S'];
const MONTH_NAMES = [
  'Janeiro',
  'Fevereiro',
  'Março',
  'Abril',
  'Maio',
  'Junho',
  'Julho',
  'Agosto',
  'Setembro',
  'Outubro',
  'Novembro',
  'Dezembro',
];

// Estado global centralizado da interface
const state = {
  activeTab: 'escala',
  institution: null,
  sectors: [],
  shiftDictionary: [],
  colorPresets: [],
  selectedSectorId: '',
  selectedYearMonth: '',
  scheduleData: null, // Resposta completa de /api/schedule
  groupFilter: 'todos',
  onlyAvailableFeristas: false,
  searchQuery: '',
  showValidationPanel: true,
  highlightedCell: null, // { staffId?: string, day?: number }
  showJsonDrawer: false,
  jsonPreviewData: null,
  editingCell: null, // { staff, day, rangeEnd? }
  toastTimer: null,
};

// ============================================================================
// 1. FUNÇÕES UTILITÁRIAS DE FORMATAÇÃO, CALENDÁRIO E SEGURANÇA HTML
// ============================================================================

/** Escapa caracteres especiais para evitar injeção de HTML (XSS) ao montar templates. */
function escapeHtml(value) {
  return String(value ?? '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}

function parseYearMonth(ym) {
  const [y, m] = ym.split('-').map(Number);
  return { year: y, month: m };
}

function getPreviousYearMonth(ym) {
  const { year, month } = parseYearMonth(ym);
  if (month === 1) return `${year - 1}-12`;
  return `${year}-${String(month - 1).padStart(2, '0')}`;
}

function getNextYearMonth(ym) {
  const { year, month } = parseYearMonth(ym);
  if (month === 12) return `${year + 1}-01`;
  return `${year}-${String(month + 1).padStart(2, '0')}`;
}

function getWeekdayIndex(ym, day) {
  const { year, month } = parseYearMonth(ym);
  return new Date(year, month - 1, day).getDay(); // 0 = Dom, 6 = Sáb
}

function formatMonthYearLabel(ym) {
  const { year, month } = parseYearMonth(ym);
  return `${MONTH_NAMES[month - 1]} / ${year}`;
}

function toIsoDate(ym, day) {
  return `${ym}-${String(day).padStart(2, '0')}`;
}

function formatDateBr(isoDate) {
  if (!isoDate || !isoDate.includes('-')) return isoDate || '';
  const [y, m, d] = isoDate.split('-');
  return `${d}/${m}/${y}`;
}

function countDaysBetween(startDate, endDate) {
  if (!startDate || !endDate || endDate < startDate) return 0;
  const [sy, sm, sd] = startDate.split('-').map(Number);
  const [ey, em, ed] = endDate.split('-').map(Number);
  const startUtc = Date.UTC(sy, sm - 1, sd);
  const endUtc = Date.UTC(ey, em - 1, ed);
  return Math.floor((endUtc - startUtc) / 86400000) + 1;
}

function doesRangeOverlapMonth(range, ym, daysInMonth) {
  const monthStart = toIsoDate(ym, 1);
  const monthEnd = toIsoDate(ym, daysInMonth);
  return range.startDate <= monthEnd && range.endDate >= monthStart;
}

function getShiftDef(code) {
  const found = state.shiftDictionary.find((d) => d.code === code);
  if (found) return found;
  return {
    code,
    displayCode: code || '—',
    label: code || 'Vazio',
    description: 'Sigla personalizada',
    category: 'folga',
    countsTowardCoverage: false,
    isTwelveHour: false,
    isStrict: false,
    bgClass: 'bg-slate-100',
    textClass: 'text-slate-700',
    borderClass: 'border-slate-300',
    swatchHex: '#475569',
  };
}

/** Agrupa dias consecutivos de FÉRIAS em segmentos para mesclagem `colspan`. */
function buildRowCellSegments(memberCells, daysCount) {
  const segments = [];
  let d = 1;
  while (d <= daysCount) {
    const code = memberCells[String(d)] ?? '';
    if (code === 'FERIAS') {
      const startDay = d;
      while (d + 1 <= daysCount && (memberCells[String(d + 1)] ?? '') === 'FERIAS') {
        d++;
      }
      segments.push({
        startDay,
        endDay: d,
        span: d - startDay + 1,
        isMergedVacation: true,
        code: 'FERIAS',
      });
      d++;
    } else {
      segments.push({
        startDay: d,
        endDay: d,
        span: 1,
        isMergedVacation: false,
        code,
      });
      d++;
    }
  }
  return segments;
}

/** Resolve o fundo visual da célula: Erro -> Fim de semana #EBFBEB -> Noturno #D9D9D9 -> Sigla. */
function resolveCalendarCellStyle(member, day, code, hasError) {
  if (hasError) {
    return { bgClass: 'bg-cell-error', hasCustomBg: false };
  }
  const wk = getWeekdayIndex(state.selectedYearMonth, day);
  const isWeekend = wk === 0 || wk === 6;
  const isNightRow =
    member.group === 'noturno' || (member.scheduleTime || '').includes('19:00 - 07:00');

  if (isWeekend) {
    return { bgClass: 'bg-weekend', hasCustomBg: true };
  }
  if (isNightRow) {
    return { bgClass: 'bg-night-row', hasCustomBg: true };
  }
  const def = getShiftDef(code);
  return { bgClass: def.bgClass, hasCustomBg: false };
}

function showToast(message, isError = false) {
  const container = document.getElementById('toast-container');
  const icon = document.getElementById('toast-icon');
  const text = document.getElementById('toast-text');
  if (!container || !text || !icon) return;

  icon.textContent = isError ? '!' : '✓';
  icon.style.color = isError ? '#fca5a5' : '#caf9e3';
  text.textContent = message;
  container.classList.remove('is-hidden');

  if (state.toastTimer) clearTimeout(state.toastTimer);
  state.toastTimer = setTimeout(() => {
    container.classList.add('is-hidden');
  }, 3600);
}

// ============================================================================
// 2. INICIALIZAÇÃO E CARREGAMENTO DE DADOS DO BACKEND
// ============================================================================

async function bootstrapApp() {
  try {
    const data = await api.getBootstrap();
    state.institution = data.institution;
    state.sectors = data.sectors;
    state.shiftDictionary = data.shiftDictionary;
    state.colorPresets = data.colorPresets;
    state.selectedSectorId = data.sectors[0]?.id || '';
    state.selectedYearMonth = data.defaultYearMonth || '2026-12';

    renderContextSelectors();
    await loadSchedule();
  } catch (err) {
    showToast(`Erro ao conectar ao servidor: ${err.message}`, true);
  }
}

async function loadSchedule() {
  if (!state.selectedSectorId || !state.selectedYearMonth) return;
  try {
    state.scheduleData = await api.getSchedule(state.selectedSectorId, state.selectedYearMonth);
    if (state.showJsonDrawer) {
      state.jsonPreviewData = await api.getJsonExport(
        state.selectedSectorId,
        state.selectedYearMonth
      );
    }
    renderContextSummary();
    renderActiveTab();
  } catch (err) {
    showToast(`Erro ao carregar escala: ${err.message}`, true);
  }
}

function renderContextSelectors() {
  const sectorSelect = document.getElementById('sector-select');
  const monthPicker = document.getElementById('month-picker');

  sectorSelect.innerHTML = state.sectors
    .map(
      (s) =>
        `<option value="${escapeHtml(s.id)}" ${
          s.id === state.selectedSectorId ? 'selected' : ''
        }>${escapeHtml(s.name)}</option>`
    )
    .join('');

  monthPicker.value = state.selectedYearMonth;
}

function renderContextSummary() {
  const summaryEl = document.getElementById('context-summary');
  const autoGenBtn = document.getElementById('auto-generate-btn');
  const pendingBadge = document.getElementById('trocas-pending-badge');
  if (autoGenBtn) {
    autoGenBtn.classList.toggle('is-hidden', state.activeTab !== 'escala');
  }

  if (!state.scheduleData || !summaryEl) return;
  const { staff, daysInMonth, holidays, validation, pendingTrocasCount } = state.scheduleData;

  if (pendingBadge) {
    const count = Number(pendingTrocasCount || 0);
    pendingBadge.textContent = String(count);
    pendingBadge.classList.toggle('is-hidden', count === 0);
  }

  const statusHtml =
    validation.issues.length === 0
      ? `<span class="status-ok">✓ Escala conforme</span>`
      : `<span class="status-err">⚠ ${validation.errorCount} erro(s), ${validation.warningCount} alerta(s)</span>`;

  summaryEl.innerHTML = `
    <span>${staff.length} colaboradores</span>
    <span aria-hidden="true">·</span>
    <span>${daysInMonth} dias</span>
    <span aria-hidden="true">·</span>
    <span>${holidays.length} feriado(s)</span>
    <span aria-hidden="true">·</span>
    ${statusHtml}
  `;
}

function switchTab(tabId) {
  state.activeTab = tabId;
  document.querySelectorAll('.nav-tab').forEach((btn) => {
    btn.classList.toggle('is-active', btn.dataset.tab === tabId);
  });
  document.querySelectorAll('.tab-panel').forEach((panel) => {
    panel.classList.toggle('is-active', panel.id === `tab-${tabId}`);
  });
  renderContextSummary();
  renderActiveTab();
}

function renderActiveTab() {
  if (!state.scheduleData) return;
  if (state.activeTab === 'escala') renderEscalaTab();
  else if (state.activeTab === 'equipe') renderEquipeTab();
  else if (state.activeTab === 'regras') renderRegrasTab();
  else if (state.activeTab === 'impressao') renderImpressaoTab();
}

// ============================================================================
// 3. ABA 1: ESCALA (MATRIZ MENSAL + VALIDADOR + EDIÇÃO RÁPIDA)
// ============================================================================

function isFeristaAvailableOnDay(member, day) {
  const { grid, prevLastDay, daysInMonth } = state.scheduleData;
  const row = grid[member.id] || {};
  const isBusy = (code) => Boolean(code) && !['', 'F', 'FF'].includes(code);

  const prevCode = day === 1 ? prevLastDay[member.id] ?? '' : row[String(day - 1)] ?? '';
  const currCode = row[String(day)] ?? '';
  const nextCode = day < daysInMonth ? row[String(day + 1)] ?? '' : '';
  return !isBusy(prevCode) && !isBusy(currCode) && !isBusy(nextCode);
}

function getFilteredStaff() {
  const allStaff = state.scheduleData?.staff || [];
  const { grid, daysInMonth } = state.scheduleData || {};
  const q = state.searchQuery.trim().toLowerCase();
  return allStaff.filter((m) => {
    if (state.groupFilter !== 'todos' && m.group !== state.groupFilter) return false;
    if (state.onlyAvailableFeristas) {
      if (!m.ehFerista) return false;
      if (state.highlightedCell?.day) {
        if (!isFeristaAvailableOnDay(m, state.highlightedCell.day)) return false;
      } else if (grid) {
        const row = grid[m.id] || {};
        const hasAnyFreeDay = Array.from({ length: daysInMonth }, (_, i) => i + 1).some((d) =>
          ['', 'F', 'FF'].includes(row[String(d)] ?? '')
        );
        if (!hasAnyFreeDay) return false;
      }
    }
    if (q && !m.name.toLowerCase().includes(q) && !m.coren.toLowerCase().includes(q)) {
      return false;
    }
    return true;
  });
}

function renderCellSegmentHtml(member, seg, grid, cellErrorMap, isPrint = false) {
  const ym = state.selectedYearMonth;
  if (seg.isMergedVacation) {
    const isTarget =
      !isPrint &&
      state.highlightedCell?.staffId === member.id &&
      state.highlightedCell?.day !== undefined &&
      state.highlightedCell.day >= seg.startDay &&
      state.highlightedCell.day <= seg.endDay;

    const segStartIso = toIsoDate(ym, seg.startDay);
    const segEndIso = toIsoDate(ym, seg.endDay);
    const matchingRange = (member.vacationRanges || []).find(
      (vr) => vr.type === 'FERIAS' && vr.startDate <= segEndIso && vr.endDate >= segStartIso
    );
    const tooltip = matchingRange
      ? `${member.name} — Férias: ${formatDateBr(matchingRange.startDate)} a ${formatDateBr(matchingRange.endDate)}`
      : `${member.name} — Férias: dias ${String(seg.startDay).padStart(2, '0')} a ${String(seg.endDay).padStart(2, '0')}`;

    if (isPrint) {
      return `
        <td colspan="${seg.span}" style="text-align:center;font-weight:700;letter-spacing:0.1em;background:#ecfdf5;color:#065f46;">
          FÉRIAS
        </td>
      `;
    }

    return `
      <td colspan="${seg.span}" class="cell-td ${isTarget ? 'is-target' : ''}">
        <button
          type="button"
          class="cell-btn is-vac-merged"
          data-edit-staff="${escapeHtml(member.id)}"
          data-edit-day="${seg.startDay}"
          data-edit-end="${seg.endDay > seg.startDay ? seg.endDay : ''}"
          title="${escapeHtml(tooltip)}"
        >
          FÉRIAS
        </button>
      </td>
    `;
  }

  const day = seg.startDay;
  const code = seg.code;
  const def = getShiftDef(code);
  const errList = cellErrorMap[`${member.id}::${day}`];
  const { bgClass, hasCustomBg } = resolveCalendarCellStyle(member, day, code, Boolean(errList));

  if (isPrint) {
    return `
      <td class="${bgClass} ${def.textClass}" style="text-align:center;font-family:var(--font-mono);font-weight:600;">
        ${code ? escapeHtml(def.displayCode) : ''}
      </td>
    `;
  }

  const isTarget =
    state.highlightedCell?.staffId === member.id && state.highlightedCell?.day === day;
  const tooltip = errList
    ? errList.join('\n')
    : `${member.name} — Dia ${day}: ${def.label}`;

  const innerBadge = code
    ? `<span class="${escapeHtml(def.textClass)}">${escapeHtml(def.displayCode)}</span>`
    : `<span class="cell-empty-dash ${hasCustomBg ? 'on-custom-bg' : ''}">—</span>`;

  return `
    <td class="cell-td ${isTarget ? 'is-target' : ''}">
      <button
        type="button"
        class="cell-btn ${escapeHtml(bgClass)}"
        data-edit-staff="${escapeHtml(member.id)}"
        data-edit-day="${day}"
        title="${escapeHtml(tooltip)}"
      >
        ${innerBadge}
      </button>
      ${errList ? '<span class="cell-err-dot"></span>' : ''}
    </td>
  `;
}

function renderEscalaTab() {
  const container = document.getElementById('tab-escala');
  const { sector, daysInMonth, holidays, grid, validation } = state.scheduleData;
  const holidayDaySet = new Set(holidays.map((h) => h.day));
  const holidayNameByDay = Object.fromEntries(holidays.map((h) => [h.day, h.name]));
  const filteredStaff = getFilteredStaff();
  const leadership = filteredStaff.filter((m) => m.group === 'lideranca');
  const assistencial = filteredStaff.filter((m) => m.group !== 'lideranca');

  // 1. Painel de Validação
  let validationHtml = '';
  if (validation.issues.length > 0) {
    const itemsHtml = state.showValidationPanel
      ? `
        <ul class="validation-list">
          ${validation.issues
            .map(
              (issue) => `
              <li>
                <button
                  type="button"
                  class="validation-item-btn"
                  data-jump-day="${issue.day}"
                  data-jump-staff="${escapeHtml(issue.staffId || '')}"
                >
                  <span class="validation-item-msg">
                    <span class="${issue.severity === 'error' ? 'tag-err' : 'tag-warn'}">
                      ${issue.severity === 'error' ? '[ERRO]' : '[AVISO]'}
                    </span>
                    <span>${escapeHtml(issue.message)}</span>
                  </span>
                  <span class="validation-jump">
                    Ir para dia ${String(issue.day).padStart(2, '0')} →
                  </span>
                </button>
              </li>
            `
            )
            .join('')}
        </ul>
      `
      : '';

    validationHtml = `
      <div class="validation-panel">
        <div class="validation-header">
          <div class="validation-title-wrap">
            <span aria-hidden="true">⚠</span>
            <h2 class="validation-title">Validador Operacional em Tempo Real</h2>
            <span class="validation-counts">
              ${validation.errorCount} violação(ões) crítica(s) · ${validation.warningCount} déficit(s) de cobertura
            </span>
          </div>
          <button type="button" id="toggle-validation-btn" class="validation-toggle-btn">
            ${state.showValidationPanel ? 'Ocultar lista' : 'Ver detalhes'}
          </button>
        </div>
        ${itemsHtml}
      </div>
    `;
  }

  // 2. Barra de Filtros (inclui filtro rápido de Feristas Disponíveis)
  const filtersHtml = `
    <div class="filter-bar">
      <div style="display:flex;flex-wrap:wrap;align-items:center;gap:0.5rem;">
        <div class="segmented-group">
          ${[
            { id: 'todos', label: 'Toda a Equipe' },
            { id: 'lideranca', label: 'Liderança' },
            { id: 'diurno', label: 'Diurno (D)' },
            { id: 'noturno', label: 'Noturno (N)' },
          ]
            .map(
              (opt) => `
              <button
                type="button"
                class="segmented-btn ${state.groupFilter === opt.id ? 'is-active' : ''}"
                data-group-filter="${opt.id}"
              >
                ${opt.label}
              </button>
            `
            )
            .join('')}
        </div>

        <button
          type="button"
          id="toggle-feristas-btn"
          class="btn-filter-ferista ${state.onlyAvailableFeristas ? 'is-active' : ''}"
        >
          ${state.onlyAvailableFeristas ? '✓ Mostrando Feristas Disponíveis' : 'Mostrar Apenas Feristas Disponíveis'}
        </button>
      </div>

      <div class="search-controls">
        <input
          type="text"
          id="staff-search-input"
          class="search-input"
          value="${escapeHtml(state.searchQuery)}"
          placeholder="Buscar por nome ou COREN..."
        />
        ${
          state.highlightedCell
            ? `<button type="button" id="clear-highlight-btn" class="btn-secondary">Limpar destaque</button>`
            : ''
        }
      </div>
    </div>
  `;

  // 3. Cabeçalho dos Dias 1..N e Iniciais da Semana
  const daysArray = Array.from({ length: daysInMonth }, (_, i) => i + 1);
  const dayNumHeaders = daysArray
    .map((day) => {
      const wk = getWeekdayIndex(state.selectedYearMonth, day);
      const isWeekend = wk === 0 || wk === 6;
      const isHoliday = holidayDaySet.has(day);
      const isHighlighted = state.highlightedCell?.day === day;
      const cov = validation.dailyCoverage[String(day)];
      const hasAlert = cov?.hasDayAlert || cov?.hasNightAlert;

      const classes = ['day-th'];
      if (isHighlighted) classes.push('is-highlighted');
      else if (isWeekend) classes.push('is-weekend');
      else if (isHoliday) classes.push('is-holiday');

      const titleAttr = isHoliday ? `title="Feriado: ${escapeHtml(holidayNameByDay[day])}"` : '';
      return `
        <th class="${classes.join(' ')}" ${titleAttr}>
          <div>${day}</div>
          ${
            hasAlert
              ? '<span class="cov-alert-dot" title="Déficit de cobertura ou falta de enfermeiro">!</span>'
              : ''
          }
        </th>
      `;
    })
    .join('');

  const dayWkHeaders = daysArray
    .map((day) => {
      const wk = getWeekdayIndex(state.selectedYearMonth, day);
      const isWeekend = wk === 0 || wk === 6;
      const isHoliday = holidayDaySet.has(day);
      const classes = ['wk-th'];
      if (isWeekend) classes.push('is-weekend');
      else if (isHoliday) classes.push('is-holiday');
      return `<th class="${classes.join(' ')}">${WEEKDAY_INITIALS[wk]}</th>`;
    })
    .join('');

  // 4. Linhas dos Blocos Liderança, Assistencial Titular e Equipe Volante / Feristas
  const renderMemberRow = (member) => {
    const memberCells = grid[member.id] || {};
    const segmentsHtml = buildRowCellSegments(memberCells, daysInMonth)
      .map((seg) => renderCellSegmentHtml(member, seg, grid, validation.cellErrorMap, false))
      .join('');

    const feristaBadge = member.ehFerista ? '<span class="badge-ferista">FERISTA</span>' : '';
    const regimeBadge =
      member.regime === '5x2' || member.regime === '6x1'
        ? `<span class="badge-regime">${escapeHtml(member.regime)}</span>`
        : '';

    return `
      <tr data-staff-row="${escapeHtml(member.id)}">
        <td class="col-coren font-mono">${escapeHtml(member.coren)}</td>
        <td class="col-nome" title="${escapeHtml(member.name)}"><strong>${escapeHtml(member.name)}</strong></td>
        <td class="col-funcao">${escapeHtml(member.role)}${feristaBadge}${regimeBadge}</td>
        <td class="col-horario font-mono">${escapeHtml(member.scheduleTime)}</td>
        ${segmentsHtml}
      </tr>
    `;
  };

  const leadershipRowsHtml = leadership.map(renderMemberRow).join('');

  const titulares = assistencial.filter((m) => !m.ehFerista);
  const feristas = assistencial.filter((m) => m.ehFerista);

  let assistencialRowsHtml = '';
  if (titulares.length > 0) {
    assistencialRowsHtml += `
      <tr class="sector-divider-row">
        <td colspan="${4 + daysInMonth}">
          <span class="sticky-banner-label">${escapeHtml(sector.dividerLabel)} — EQUIPE ASSISTENCIAL</span>
        </td>
      </tr>
    `;

    titulares.forEach((member, idx) => {
      const prev = titulares[idx - 1];
      const showSub =
        !prev ||
        prev.group !== member.group ||
        prev.baseParity !== member.baseParity ||
        prev.regime !== member.regime;
      if (showSub) {
        let subTitle = '';
        if (member.regime === '5x2') {
          subTitle = 'Escala 5x2 (Segunda a Sexta)';
        } else if (member.regime === '6x1') {
          subTitle = 'Escala 6x1 (Segunda a Sábado)';
        } else {
          const shiftLabel =
            member.group === 'diurno'
              ? 'Plantão Diurno (07:00 - 19:00)'
              : 'Plantão Noturno (19:00 - 07:00)';
          const parityLabel =
            member.baseParity === 'impar' ? 'Turma Ímpar (base)' : 'Turma Par (base)';
          subTitle = `${shiftLabel} · ${parityLabel}`;
        }
        assistencialRowsHtml += `
          <tr class="shift-subheader-row">
            <td colspan="${4 + daysInMonth}">
              <span class="sticky-banner-label">${subTitle}</span>
            </td>
          </tr>
        `;
      }
      assistencialRowsHtml += renderMemberRow(member);
    });
  }

  if (feristas.length > 0) {
    assistencialRowsHtml += `
      <tr class="ferista-divider-row">
        <td colspan="${4 + daysInMonth}">
          <span class="sticky-banner-label">EQUIPE VOLANTE / FERISTAS — COBERTURA DE FÉRIAS E AFASTAMENTOS</span>
        </td>
      </tr>
    `;
    feristas.forEach((member) => {
      assistencialRowsHtml += renderMemberRow(member);
    });
  }

  const emptyStateHtml =
    filteredStaff.length === 0
      ? `
        <tr>
          <td colspan="${4 + daysInMonth}" style="padding: 2.5rem; text-align: center; color: var(--slate-500);">
            Nenhum colaborador encontrado para os filtros atuais neste setor.
          </td>
        </tr>
      `
      : '';

  // 5. Rodapé de Cobertura Diária
  const tfootHtml =
    filteredStaff.length > 0
      ? `
        <tfoot>
          <tr>
            <td colspan="4" class="cov-label-td">
              Cobertura Diurno (Enf / Téc · mín. ${sector.minNursesDay}/${sector.minTechsDay})
            </td>
            ${daysArray
              .map((day) => {
                const cov = validation.dailyCoverage[String(day)];
                const wk = getWeekdayIndex(state.selectedYearMonth, day);
                const isWeekend = wk === 0 || wk === 6;
                const cls = cov?.hasDayAlert
                  ? 'cov-val-td is-alert'
                  : isWeekend
                    ? 'cov-val-td bg-weekend'
                    : 'cov-val-td';
                return `
                  <td class="${cls}" title="Dia ${day} Diurno: ${cov?.dayNurses} Enf. e ${cov?.dayTechs} Téc.">
                    ${cov?.dayNurses ?? 0}/${cov?.dayTechs ?? 0}
                  </td>
                `;
              })
              .join('')}
          </tr>
          <tr>
            <td colspan="4" class="cov-label-td">
              Cobertura Noturno (Enf / Téc · mín. ${sector.minNursesNight}/${sector.minTechsNight})
            </td>
            ${daysArray
              .map((day) => {
                const cov = validation.dailyCoverage[String(day)];
                const wk = getWeekdayIndex(state.selectedYearMonth, day);
                const isWeekend = wk === 0 || wk === 6;
                const cls = cov?.hasNightAlert
                  ? 'cov-val-td is-alert'
                  : isWeekend
                    ? 'cov-val-td bg-weekend'
                    : 'cov-val-td';
                return `
                  <td class="${cls}" title="Dia ${day} Noturno: ${cov?.nightNurses} Enf. e ${cov?.nightTechs} Téc.">
                    ${cov?.nightNurses ?? 0}/${cov?.nightTechs ?? 0}
                  </td>
                `;
              })
              .join('')}
          </tr>
        </tfoot>
      `
      : '';

  // 6. Legenda e Assinaturas
  const legendItemsHtml = state.shiftDictionary
    .map(
      (item) => `
      <div class="legend-item">
        <span class="shift-badge ${escapeHtml(item.bgClass)} ${escapeHtml(item.textClass)} ${escapeHtml(item.borderClass)}">
          ${escapeHtml(item.displayCode)}
        </span>
        <div>
          <strong>${escapeHtml(item.label)}</strong> — ${escapeHtml(item.description)}
        </div>
      </div>
    `
    )
    .join('');

  container.innerHTML = `
    <div class="stack-md">
      ${validationHtml}
      ${filtersHtml}
      <div class="card">
        <div class="inst-header-banner">
          <div class="inst-header-left">
            <div class="inst-logo-box">Logo<br/>Hospital</div>
            <div>
              <p class="inst-subtitle">
                ${escapeHtml(state.institution.name)} · ${escapeHtml(state.institution.subtitle)}
              </p>
              <h1 class="inst-title">${escapeHtml(state.institution.documentTitle)}</h1>
            </div>
          </div>
          <div class="inst-meta">
            <span><strong>SETOR:</strong> ${escapeHtml(sector.name.toUpperCase())}</span>
            <span>|</span>
            <span><strong>COMPETÊNCIA:</strong> ${escapeHtml(formatMonthYearLabel(state.selectedYearMonth).toUpperCase())}</span>
            <span>|</span>
            <span class="inst-hint">Clique em qualquer célula para editar o turno</span>
          </div>
        </div>

        <div class="table-scroll" id="schedule-table-scroll">
          <table class="schedule-table">
            <thead>
              <tr>
                <th rowspan="2" class="col-coren">COREN</th>
                <th rowspan="2" class="col-nome">NOME</th>
                <th rowspan="2" class="col-funcao">FUNÇÃO</th>
                <th rowspan="2" class="col-horario">HORÁRIO</th>
                ${dayNumHeaders}
              </tr>
              <tr>${dayWkHeaders}</tr>
            </thead>
            <tbody>
              ${leadershipRowsHtml}
              ${assistencialRowsHtml}
              ${emptyStateHtml}
            </tbody>
            ${tfootHtml}
          </table>
        </div>

        <div class="legend-box">
          <h3 class="legend-heading">Legenda de Siglas e Códigos</h3>
          <div class="legend-grid">${legendItemsHtml}</div>
        </div>

        <div class="signatures-grid">
          <div class="signature-block">
            <div class="signature-line">
              <p class="signature-name">${escapeHtml(sector.coordinatorName)}</p>
              <p class="signature-role">
                Coordenador(a) — ${escapeHtml(sector.name)} · <span class="font-mono">${escapeHtml(sector.coordinatorCoren)}</span>
              </p>
            </div>
          </div>
          <div class="signature-block">
            <div class="signature-line">
              <p class="signature-name">${escapeHtml(sector.managerName)}</p>
              <p class="signature-role">
                Gerente de Enfermagem (RT) · <span class="font-mono">${escapeHtml(sector.managerCoren)}</span>
              </p>
            </div>
          </div>
        </div>
      </div>
    </div>
  `;

  // Eventos dinâmicos da aba Escala
  document.getElementById('toggle-validation-btn')?.addEventListener('click', () => {
    state.showValidationPanel = !state.showValidationPanel;
    renderEscalaTab();
  });

  container.querySelectorAll('[data-jump-day]').forEach((btn) => {
    btn.addEventListener('click', () => {
      const day = Number(btn.dataset.jumpDay);
      const staffId = btn.dataset.jumpStaff || undefined;
      state.highlightedCell = { staffId, day };
      renderEscalaTab();
      const scrollBox = document.getElementById('schedule-table-scroll');
      if (scrollBox) {
        scrollBox.scrollTo({ left: Math.max(0, (day - 4) * 34), behavior: 'smooth' });
      }
    });
  });

  container.querySelectorAll('[data-group-filter]').forEach((btn) => {
    btn.addEventListener('click', () => {
      state.groupFilter = btn.dataset.groupFilter;
      renderEscalaTab();
    });
  });

  document.getElementById('toggle-feristas-btn')?.addEventListener('click', () => {
    state.onlyAvailableFeristas = !state.onlyAvailableFeristas;
    renderEscalaTab();
  });

  const searchInput = document.getElementById('staff-search-input');
  searchInput?.addEventListener('input', (e) => {
    state.searchQuery = e.target.value;
    const caretPos = e.target.selectionStart;
    renderEscalaTab();
    const freshInput = document.getElementById('staff-search-input');
    if (freshInput) {
      freshInput.focus();
      freshInput.setSelectionRange(caretPos, caretPos);
    }
  });

  document.getElementById('clear-highlight-btn')?.addEventListener('click', () => {
    state.highlightedCell = null;
    renderEscalaTab();
  });

  container.querySelectorAll('[data-edit-staff]').forEach((btn) => {
    btn.addEventListener('click', () => {
      const staffId = btn.dataset.editStaff;
      const day = Number(btn.dataset.editDay);
      const rangeEnd = btn.dataset.editEnd ? Number(btn.dataset.editEnd) : undefined;
      const member = state.scheduleData.staff.find((m) => m.id === staffId);
      if (member) {
        openCellEditorModal(member, day, rangeEnd);
      }
    });
  });
}

// ============================================================================
// 4. MODAL RÁPIDO DE EDIÇÃO DE CÉLULA
// ============================================================================

function openCellEditorModal(staff, day, rangeEnd) {
  state.editingCell = { staff, day, rangeEnd };
  const backdrop = document.getElementById('cell-modal-backdrop');
  const titleEl = document.getElementById('cell-modal-title');
  const subEl = document.getElementById('cell-modal-subtitle');
  const bodyEl = document.getElementById('cell-modal-body');

  const wkInitial = WEEKDAY_INITIALS[getWeekdayIndex(state.selectedYearMonth, day)];
  titleEl.textContent = rangeEnd
    ? `Editar Período de Férias — Dias ${String(day).padStart(2, '0')} a ${String(rangeEnd).padStart(2, '0')}`
    : `Editar Turno — Dia ${String(day).padStart(2, '0')} (${wkInitial})`;
  subEl.innerHTML = `${escapeHtml(staff.name)} · <span class="font-mono">${escapeHtml(staff.coren)}</span>`;

  const { grid, prevLastDay, daysInMonth } = state.scheduleData;
  const row = grid[staff.id] || {};
  const prevVal = day === 1 ? prevLastDay[staff.id] ?? '' : row[String(day - 1)] ?? '';
  const nextVal = day < daysInMonth ? row[String(day + 1)] ?? '' : undefined;

  let blockBannerHtml = '';
  if (rangeEnd) {
    const dayPills = Array.from({ length: rangeEnd - day + 1 }, (_, i) => day + i)
      .map(
        (dItem) => `
        <button type="button" class="btn-soft font-mono" data-pick-single-day="${dItem}">
          Dia ${String(dItem).padStart(2, '0')}
        </button>
      `
      )
      .join('');
    blockBannerHtml = `
      <div class="info-box-green" style="margin-bottom:0.9rem;">
        <p style="margin:0 0 0.5rem;font-weight:600;">
          Este bloco agrupa os dias ${String(day).padStart(2, '0')} a ${String(rangeEnd).padStart(2, '0')} em FÉRIAS.
          Ao escolher uma sigla abaixo, ela será aplicada a todo o intervalo, ou selecione um dia avulso:
        </p>
        <div style="display:flex;flex-wrap:wrap;gap:0.35rem;">${dayPills}</div>
      </div>
    `;
  }

  const adjacentHtml = !rangeEnd
    ? `
      <div class="adjacent-bar">
        <span>Dia anterior: <strong>${escapeHtml(prevVal || '[Vazio 36h]')}</strong></span>
        ${
          nextVal !== undefined
            ? `<span>Dia seguinte: <strong>${escapeHtml(nextVal || '[Vazio 36h]')}</strong></span>`
            : ''
        }
      </div>
    `
    : '';

  const currentVal = row[String(day)] ?? '';
  const isAbsenceCell = !staff.ehFerista && (currentVal === 'FERIAS' || currentVal === 'AFASTAMENTO');
  const feristaBoxPlaceholder = isAbsenceCell
    ? `<div id="ferista-suggestion-slot" class="ferista-suggestion-box">Buscando feristas disponíveis da mesma categoria...</div>`
    : '';

  const prevIs12h = getShiftDef(prevVal).isTwelveHour;
  const nextIs12h = nextVal !== undefined && getShiftDef(nextVal).isTwelveHour;

  const codesGridHtml = state.shiftDictionary
    .map((item) => {
      const isSelected = currentVal === item.code;
      const wouldViolate36h = !rangeEnd && item.isTwelveHour && (prevIs12h || nextIs12h);
      return `
        <button
          type="button"
          class="quick-code-btn ${isSelected ? 'is-selected' : ''}"
          data-apply-code="${escapeHtml(item.code)}"
        >
          <span class="shift-badge ${escapeHtml(item.bgClass)} ${escapeHtml(item.textClass)} ${escapeHtml(item.borderClass)}">
            ${escapeHtml(item.displayCode)}
          </span>
          <div style="min-width:0;">
            <div style="font-size:12px;font-weight:600;color:var(--slate-900);">
              ${escapeHtml(item.label)}
            </div>
            ${
              wouldViolate36h
                ? '<div style="font-size:10px;color:var(--red-700);font-weight:600;margin-top:2px;">Alerta: viola 36h</div>'
                : ''
            }
          </div>
        </button>
      `;
    })
    .join('');

  bodyEl.innerHTML = `${feristaBoxPlaceholder}${blockBannerHtml}${adjacentHtml}<div class="quick-codes-grid">${codesGridHtml}</div>`;
  backdrop.classList.remove('is-hidden');

  // Se for célula de ausência (FERIAS/AFASTAMENTO) de um titular, busca feristas livres no backend
  if (isAbsenceCell) {
    api
      .getAvailableFeristas(state.selectedSectorId, state.selectedYearMonth, staff.id, day)
      .then((res) => {
        const slot = document.getElementById('ferista-suggestion-slot');
        if (!slot) return;
        const list = res.availableFeristas || [];
        if (list.length === 0) {
          slot.innerHTML = `
            <strong>Sugestão de Feristas (${escapeHtml(res.targetRole)}):</strong>
            <div style="margin-top:4px;">Nenhum ferista da mesma categoria está livre nos dias ${Math.max(1, day - 1)}, ${day} e ${day + 1}.</div>
          `;
          return;
        }
        slot.innerHTML = `
          <strong>Sugestão de Feristas Disponíveis para o Dia ${String(day).padStart(2, '0')} (${escapeHtml(res.targetRole)}):</strong>
          ${list
            .map(
              (f) => `
              <div class="ferista-suggestion-item">
                <div>
                  <strong>${escapeHtml(f.name)}</strong>
                  <span class="font-mono" style="color:var(--slate-600);"> · ${escapeHtml(f.coren)}</span>
                </div>
                <button
                  type="button"
                  class="btn-primary-sm"
                  data-assign-ferista="${escapeHtml(f.id)}"
                  data-assign-shift="${escapeHtml(f.suggestedShift)}"
                >
                  Alocar (${escapeHtml(f.suggestedShift)})
                </button>
              </div>
            `
            )
            .join('')}
        `;

        slot.querySelectorAll('[data-assign-ferista]').forEach((btn) => {
          btn.addEventListener('click', async () => {
            const feristaId = btn.dataset.assignFerista;
            const shiftCode = btn.dataset.assignShift;
            try {
              state.scheduleData = await api.updateCell({
                sectorId: state.selectedSectorId,
                yearMonth: state.selectedYearMonth,
                staffId: feristaId,
                day,
                rangeEnd: null,
                shiftCode,
              });
              backdrop.classList.add('is-hidden');
              renderContextSummary();
              renderActiveTab();
              showToast(`Ferista alocado(a) no dia ${String(day).padStart(2, '0')} (${shiftCode}).`);
            } catch (err) {
              showToast(`Erro ao alocar ferista: ${err.message}`, true);
            }
          });
        });
      })
      .catch(() => {
        const slot = document.getElementById('ferista-suggestion-slot');
        if (slot) slot.classList.add('is-hidden');
      });
  }

  bodyEl.querySelectorAll('[data-pick-single-day]').forEach((btn) => {
    btn.addEventListener('click', () => {
      openCellEditorModal(staff, Number(btn.dataset.pickSingleDay), undefined);
    });
  });

  bodyEl.querySelectorAll('[data-apply-code]').forEach((btn) => {
    btn.addEventListener('click', async () => {
      const newCode = btn.dataset.applyCode;
      try {
        state.scheduleData = await api.updateCell({
          sectorId: state.selectedSectorId,
          yearMonth: state.selectedYearMonth,
          staffId: staff.id,
          day,
          rangeEnd: rangeEnd || null,
          shiftCode: newCode,
        });
        backdrop.classList.add('is-hidden');
        renderContextSummary();
        renderActiveTab();
      } catch (err) {
        showToast(`Erro ao atualizar célula: ${err.message}`, true);
      }
    });
  });
}

// ============================================================================
// 5. ABA 2: EQUIPE (CRUD + FÉRIAS/AFASTAMENTOS)
// ============================================================================

function renderEquipeTab() {
  const container = document.getElementById('tab-equipe');
  const { sector, staff, daysInMonth } = state.scheduleData;

  const rowsHtml = staff
    .map((member) => {
      const monthVacations = (member.vacationRanges || []).filter((vr) =>
        doesRangeOverlapMonth(vr, state.selectedYearMonth, daysInMonth)
      );
      const vacHtml =
        monthVacations.length === 0
          ? `<span style="color:var(--slate-400);">Ativo no mês</span>`
          : `
            <div style="display:flex;flex-wrap:wrap;align-items:center;gap:0.5rem;">
              ${monthVacations
                .map(
                  (v) => `
                  <span class="font-mono" style="font-weight:600;color:${
                    v.type === 'FERIAS' ? '#065f46' : '#9f1239'
                  };">
                    ${v.type === 'FERIAS' ? 'FÉRIAS' : 'AFASTAMENTO'}: ${formatDateBr(v.startDate)} – ${formatDateBr(v.endDate)}
                  </span>
                `
                )
                .join('')}
              <button type="button" class="btn-link-danger" data-clear-vac="${escapeHtml(member.id)}">
                Limpar
              </button>
            </div>
          `;

      const regimeLabels = {
        '12x36': `12x36 · ${member.baseParity === 'impar' ? 'Base Ímpar' : 'Base Par'}`,
        '5x2': 'Escala 5x2 (Seg-Sex)',
        '6x1': 'Escala 6x1 (Seg-Sáb)',
        diarista: 'Diarista',
        volante: 'Volante / Sob Demanda',
      };
      const regimeStr = regimeLabels[member.regime] || member.regime || '12x36';
      const turnoBase =
        member.group === 'lideranca'
          ? 'Liderança'
          : member.group === 'diurno'
            ? 'Diurno'
            : 'Noturno';
      const turnoLabel = `${turnoBase} · ${regimeStr}`;
      const feristaBadge = member.ehFerista ? '<span class="badge-ferista">FERISTA</span>' : '';

      return `
        <tr>
          <td class="font-mono" style="font-size:12px;">${escapeHtml(member.coren)}</td>
          <td><strong>${escapeHtml(member.name)}</strong>${feristaBadge}</td>
          <td>${escapeHtml(member.role)}</td>
          <td style="font-size:12px;color:var(--slate-600);">${escapeHtml(turnoLabel)}</td>
          <td class="font-mono" style="font-size:12px;">${escapeHtml(member.scheduleTime)}</td>
          <td style="font-size:12px;">${vacHtml}</td>
          <td style="text-align:right;white-space:nowrap;">
            <button type="button" class="btn-soft" data-open-vac="${escapeHtml(member.id)}">
              Férias / Afast.
            </button>
            <button type="button" class="btn-icon-action" data-edit-member="${escapeHtml(member.id)}" title="Editar">
              ✎
            </button>
            <button type="button" class="btn-icon-action btn-icon-danger" data-delete-member="${escapeHtml(member.id)}" title="Remover">
              🗑
            </button>
          </td>
        </tr>
      `;
    })
    .join('');

  container.innerHTML = `
    <div class="stack-lg">
      <div class="page-header-row">
        <div>
          <h1 class="page-title">Equipe do Setor: ${escapeHtml(sector.name)}</h1>
          <p class="page-subtitle">
            Cadastre profissionais, ajuste horários contratuais, defina paridade 12x36 ou programe férias e afastamentos.
          </p>
        </div>
        <button type="button" id="btn-add-staff" class="btn-primary">
          + Adicionar Colaborador
        </button>
      </div>

      <div class="card">
        <div class="table-scroll">
          <table class="data-table">
            <thead>
              <tr>
                <th>COREN</th>
                <th>Colaborador</th>
                <th>Função</th>
                <th>Bloco / Turno</th>
                <th>Horário</th>
                <th>Ausências Programadas (${escapeHtml(formatMonthYearLabel(state.selectedYearMonth))})</th>
                <th style="text-align:right;">Ações</th>
              </tr>
            </thead>
            <tbody>
              ${
                rowsHtml ||
                `<tr><td colspan="7" style="text-align:center;padding:2.5rem;color:var(--slate-500);">Nenhum colaborador cadastrado neste setor.</td></tr>`
              }
            </tbody>
          </table>
        </div>
      </div>
    </div>
  `;

  document.getElementById('btn-add-staff')?.addEventListener('click', () => {
    openStaffModal(null);
  });

  container.querySelectorAll('[data-edit-member]').forEach((btn) => {
    btn.addEventListener('click', () => {
      const m = staff.find((item) => item.id === btn.dataset.editMember);
      if (m) openStaffModal(m);
    });
  });

  container.querySelectorAll('[data-delete-member]').forEach((btn) => {
    btn.addEventListener('click', async () => {
      const m = staff.find((item) => item.id === btn.dataset.deleteMember);
      if (!m) return;
      if (!confirm(`Deseja realmente remover ${m.name} do setor ${sector.name}?`)) return;
      try {
        await api.deleteStaff(m.id);
        showToast(`${m.name} removido(a) do setor.`);
        await loadSchedule();
      } catch (err) {
        showToast(`Erro ao remover colaborador: ${err.message}`, true);
      }
    });
  });

  container.querySelectorAll('[data-open-vac]').forEach((btn) => {
    btn.addEventListener('click', () => {
      const m = staff.find((item) => item.id === btn.dataset.openVac);
      if (m) openVacationModal(m);
    });
  });

  container.querySelectorAll('[data-clear-vac]').forEach((btn) => {
    btn.addEventListener('click', async () => {
      const m = staff.find((item) => item.id === btn.dataset.clearVac);
      if (!m) return;
      try {
        await api.clearVacations(m.id);
        showToast(`Férias/Afastamentos de ${m.name} limpos e escala restaurada.`);
        await loadSchedule();
      } catch (err) {
        showToast(`Erro ao limpar férias: ${err.message}`, true);
      }
    });
  });
}

function syncStaffModalFields(autoSuggestTime = false) {
  const regime = document.getElementById('staff-regime').value;
  const group = document.getElementById('staff-group').value;
  const parityWrap = document.getElementById('staff-parity-wrapper');
  const timeInput = document.getElementById('staff-time');

  // Paridade só se aplica ao regime 12x36 em blocos assistenciais
  const showParity = regime === '12x36' && group !== 'lideranca';
  parityWrap.classList.toggle('is-hidden', !showParity);

  if (autoSuggestTime) {
    if (regime === '5x2' || regime === '6x1' || group === 'lideranca' || regime === 'diarista') {
      timeInput.value = '08:00 - 17:00';
    } else if (group === 'noturno') {
      timeInput.value = '19:00 - 07:00';
    } else {
      timeInput.value = '07:00 - 19:00';
    }
  }
}

function openStaffModal(member) {
  const backdrop = document.getElementById('staff-modal-backdrop');
  const titleEl = document.getElementById('staff-modal-title');
  const idInput = document.getElementById('staff-form-id');
  const nameInput = document.getElementById('staff-name');
  const corenInput = document.getElementById('staff-coren');
  const timeInput = document.getElementById('staff-time');
  const roleSelect = document.getElementById('staff-role');
  const groupSelect = document.getElementById('staff-group');
  const regimeSelect = document.getElementById('staff-regime');
  const paritySelect = document.getElementById('staff-parity');
  const feristaCheck = document.getElementById('staff-ferista');

  if (member) {
    titleEl.textContent = 'Editar Colaborador';
    idInput.value = member.id;
    nameInput.value = member.name;
    corenInput.value = member.coren;
    timeInput.value = member.scheduleTime;
    roleSelect.value = member.role;
    groupSelect.value = member.group;
    regimeSelect.value = member.regime || (member.group === 'lideranca' ? 'diarista' : '12x36');
    paritySelect.value = member.baseParity === 'diarista' ? 'impar' : member.baseParity;
    feristaCheck.checked = Boolean(member.ehFerista);
  } else {
    titleEl.textContent = `Novo Colaborador — ${state.scheduleData.sector.name}`;
    idInput.value = '';
    nameInput.value = '';
    corenInput.value = '';
    timeInput.value = '07:00 - 19:00';
    roleSelect.value = 'Técnico de Enfermagem';
    groupSelect.value = 'diurno';
    regimeSelect.value = '12x36';
    paritySelect.value = 'impar';
    feristaCheck.checked = false;
  }

  syncStaffModalFields(false);
  backdrop.classList.remove('is-hidden');
}

function openVacationModal(member) {
  const backdrop = document.getElementById('vacation-modal-backdrop');
  document.getElementById('vacation-staff-id').value = member.id;
  document.getElementById('vacation-staff-name').textContent = member.name;
  document.getElementById('vacation-type').value = 'FERIAS';

  const startInput = document.getElementById('vacation-start');
  const endInput = document.getElementById('vacation-end');
  startInput.value = toIsoDate(state.selectedYearMonth, 1);
  endInput.value = toIsoDate(
    state.selectedYearMonth,
    Math.min(15, state.scheduleData.daysInMonth)
  );
  endInput.min = startInput.value;

  updateVacationPreview();
  backdrop.classList.remove('is-hidden');
}

function updateVacationPreview() {
  const startDate = document.getElementById('vacation-start').value;
  const endDate = document.getElementById('vacation-end').value;
  const preview = document.getElementById('vacation-preview');
  if (!startDate || !endDate) {
    preview.innerHTML = '';
    return;
  }
  const days = countDaysBetween(startDate, endDate);
  const crossMonth = startDate.slice(0, 7) !== endDate.slice(0, 7);
  preview.innerHTML = `
    <div style="font-weight:600;">
      Período: ${days} dia(s) (${formatDateBr(startDate)} a ${formatDateBr(endDate)})
    </div>
    ${
      crossMonth
        ? '<div style="margin-top:4px;color:var(--brand-mid);">Este período termina em mês subsequente; a mesclagem continuará automaticamente nos próximos meses.</div>'
        : ''
    }
  `;
}

// ============================================================================
// 6. ABA 3: REGRAS, FERIADOS E DICIONÁRIO DE SIGLAS
// ============================================================================

function renderRegrasTab() {
  const container = document.getElementById('tab-regras');
  const { sector, daysInMonth, holidays } = state.scheduleData;
  const monthLabel = formatMonthYearLabel(state.selectedYearMonth);

  const holidaysHtml =
    holidays.length === 0
      ? `<p class="text-muted-sm" style="text-align:center;padding:1.25rem 0;">Nenhum feriado cadastrado para ${escapeHtml(monthLabel)}.</p>`
      : `
        <ul class="holiday-list">
          ${holidays
            .map(
              (h) => `
              <li>
                <div style="display:flex;align-items:center;gap:0.75rem;">
                  <span class="shift-badge bg-purple-50 text-purple-900 border-purple-200">
                    Dia ${String(h.day).padStart(2, '0')}
                  </span>
                  <span>${escapeHtml(h.name)}</span>
                </div>
                <button type="button" class="btn-link-danger" data-del-holiday="${h.day}">
                  Remover
                </button>
              </li>
            `
            )
            .join('')}
        </ul>
      `;

  const dictionaryRowsHtml = state.shiftDictionary
    .map(
      (item) => `
      <tr>
        <td>
          <span class="shift-badge ${escapeHtml(item.bgClass)} ${escapeHtml(item.textClass)} ${escapeHtml(item.borderClass)}">
            ${escapeHtml(item.displayCode)}
          </span>
        </td>
        <td>
          <div style="font-weight:600;">${escapeHtml(item.label)}</div>
          <div style="font-size:12px;color:var(--slate-500);">${escapeHtml(item.description)}</div>
        </td>
        <td style="text-transform:capitalize;">${escapeHtml(item.category)}</td>
        <td style="font-size:12px;color:var(--slate-600);">
          ${[
            item.countsTowardCoverage ? 'Conta cobertura' : 'Não conta cobertura',
            item.isTwelveHour ? 'Regra 36h' : null,
          ]
            .filter(Boolean)
            .join(' · ')}
        </td>
        <td style="text-align:right;">
          ${
            item.isStrict
              ? '<span style="color:var(--slate-400);font-size:12px;">Oficial</span>'
              : `<button type="button" class="btn-link-danger" data-del-code="${escapeHtml(item.code)}">Excluir</button>`
          }
        </td>
      </tr>
    `
    )
    .join('');

  container.innerHTML = `
    <div class="stack-lg">
      <div>
        <h1 class="page-title">Regras Operacionais, Feriados e Dicionário de Siglas</h1>
        <p class="page-subtitle">
          Configure cobertura mínima para <strong>${escapeHtml(sector.name)}</strong>, feriados de
          <strong>${escapeHtml(monthLabel)}</strong> e personalize o dicionário de turnos.
        </p>
      </div>

      <div class="grid-2-cols">
        <!-- Bloco A: Dimensionamento Mínimo e Assinaturas -->
        <form id="sector-rules-form" class="card card-pad form-stack">
          <div>
            <h2 class="section-title">Dimensionamento Mínimo — ${escapeHtml(sector.name)}</h2>
            <p class="section-subtitle">
              Exigência diária por turno (Férias e Afastamentos são desconsiderados).
            </p>
          </div>

          <div class="form-grid-2">
            <div class="form-field">
              <label for="rule-min-nd">Mín. Enfermeiros (Diurno D)</label>
              <input type="number" id="rule-min-nd" class="font-mono" min="1" max="50" value="${sector.minNursesDay}" required />
            </div>
            <div class="form-field">
              <label for="rule-min-td">Mín. Técnicos (Diurno D)</label>
              <input type="number" id="rule-min-td" class="font-mono" min="0" max="100" value="${sector.minTechsDay}" required />
            </div>
            <div class="form-field">
              <label for="rule-min-nn">Mín. Enfermeiros (Noturno N)</label>
              <input type="number" id="rule-min-nn" class="font-mono" min="1" max="50" value="${sector.minNursesNight}" required />
            </div>
            <div class="form-field">
              <label for="rule-min-tn">Mín. Técnicos (Noturno N)</label>
              <input type="number" id="rule-min-tn" class="font-mono" min="0" max="100" value="${sector.minTechsNight}" required />
            </div>
          </div>

          <div style="border-top:1px solid var(--slate-200);padding-top:1rem;" class="form-stack">
            <h3 style="font-size:12px;text-transform:uppercase;color:var(--slate-700);letter-spacing:0.04em;">
              Responsáveis pela Assinatura no Rodapé
            </h3>
            <div class="form-grid-2">
              <div class="form-field">
                <label for="rule-coord-name">Coordenador(a) do Setor</label>
                <input type="text" id="rule-coord-name" value="${escapeHtml(sector.coordinatorName)}" required />
              </div>
              <div class="form-field">
                <label for="rule-coord-coren">COREN Coordenador(a)</label>
                <input type="text" id="rule-coord-coren" class="font-mono" value="${escapeHtml(sector.coordinatorCoren)}" required />
              </div>
              <div class="form-field">
                <label for="rule-mgr-name">Gerente de Enfermagem (RT)</label>
                <input type="text" id="rule-mgr-name" value="${escapeHtml(sector.managerName)}" required />
              </div>
              <div class="form-field">
                <label for="rule-mgr-coren">COREN Gerência</label>
                <input type="text" id="rule-mgr-coren" class="font-mono" value="${escapeHtml(sector.managerCoren)}" required />
              </div>
            </div>
          </div>

          <div style="display:flex;justify-content:flex-end;">
            <button type="submit" class="btn-primary">Salvar Regras do Setor</button>
          </div>
        </form>

        <!-- Bloco B: Feriados -->
        <div class="card card-pad form-stack">
          <div>
            <h2 class="section-title">Feriados (FF) — ${escapeHtml(monthLabel)}</h2>
            <p class="section-subtitle">
              Diaristas recebem FF automaticamente nos feriados; plantonistas 12x36 mantêm o ciclo D/N.
            </p>
          </div>

          <form id="holiday-form" style="display:flex;flex-wrap:wrap;gap:0.75rem;align-items:flex-end;">
            <div class="form-field" style="width:90px;">
              <label for="holiday-day">Dia</label>
              <input type="number" id="holiday-day" class="font-mono" min="1" max="${daysInMonth}" value="1" required />
            </div>
            <div class="form-field" style="flex:1;min-width:170px;">
              <label for="holiday-name">Descrição do Feriado</label>
              <input type="text" id="holiday-name" placeholder="Ex: Feriado Municipal" required />
            </div>
            <button type="submit" class="btn-primary">Adicionar Feriado</button>
          </form>

          <div style="border-top:1px solid var(--slate-200);padding-top:0.5rem;">
            ${holidaysHtml}
          </div>
        </div>
      </div>

      <!-- Bloco C: Dicionário de Siglas -->
      <div class="card card-pad form-stack">
        <div>
          <h2 class="section-title">Dicionário de Siglas e Códigos de Turno</h2>
          <p class="section-subtitle">
            As 9 siglas institucionais oficiais são protegidas. Adicione novas siglas personalizadas caso o setor necessite.
          </p>
        </div>

        <form id="custom-code-form" class="custom-code-form">
          <div class="form-field">
            <label for="code-sigla">Sigla (máx. 6)</label>
            <input type="text" id="code-sigla" class="font-mono" maxlength="6" placeholder="Ex: T, CH" style="text-transform:uppercase;" required />
          </div>
          <div class="form-field" style="grid-column:span 2;">
            <label for="code-label">Rótulo / Descrição</label>
            <input type="text" id="code-label" placeholder="Ex: Turno Tarde / Compensação" required />
          </div>
          <div class="form-field">
            <label for="code-category">Categoria</label>
            <select id="code-category">
              <option value="diurno">Diurno</option>
              <option value="noturno">Noturno</option>
              <option value="lideranca">Diarista / Liderança</option>
              <option value="folga">Folga / Descanso</option>
              <option value="ausencia">Ausência / Licença</option>
            </select>
          </div>
          <div class="form-field">
            <label for="code-preset">Cor da Célula</label>
            <select id="code-preset">
              ${state.colorPresets
                .map((p) => `<option value="${escapeHtml(p.id)}">${escapeHtml(p.label)}</option>`)
                .join('')}
            </select>
          </div>
          <div>
            <button type="submit" class="btn-primary" style="width:100%;">+ Nova Sigla</button>
          </div>

          <div class="checkbox-row">
            <label>
              <input type="checkbox" id="code-counts-cov" checked />
              Contabiliza na cobertura mínima diária do setor
            </label>
            <label>
              <input type="checkbox" id="code-is-12h" />
              Exige interjornada de 36h após o plantão
            </label>
          </div>
        </form>

        <div class="table-scroll">
          <table class="data-table" style="font-size:12px;">
            <thead>
              <tr>
                <th>Sigla</th>
                <th>Significado</th>
                <th>Categoria</th>
                <th>Regras Aplicadas</th>
                <th style="text-align:right;">Origem</th>
              </tr>
            </thead>
            <tbody>${dictionaryRowsHtml}</tbody>
          </table>
        </div>
      </div>
    </div>
  `;

  // Salvar parâmetros do setor
  document.getElementById('sector-rules-form')?.addEventListener('submit', async (e) => {
    e.preventDefault();
    try {
      const updated = await api.updateSector(sector.id, {
        minNursesDay: Number(document.getElementById('rule-min-nd').value),
        minTechsDay: Number(document.getElementById('rule-min-td').value),
        minNursesNight: Number(document.getElementById('rule-min-nn').value),
        minTechsNight: Number(document.getElementById('rule-min-tn').value),
        coordinatorName: document.getElementById('rule-coord-name').value,
        coordinatorCoren: document.getElementById('rule-coord-coren').value,
        managerName: document.getElementById('rule-mgr-name').value,
        managerCoren: document.getElementById('rule-mgr-coren').value,
      });
      state.sectors = state.sectors.map((s) => (s.id === updated.id ? updated : s));
      showToast(`Regras de ${updated.name} salvas no banco.`);
      await loadSchedule();
    } catch (err) {
      showToast(`Erro ao salvar regras: ${err.message}`, true);
    }
  });

  // Adicionar feriado
  document.getElementById('holiday-form')?.addEventListener('submit', async (e) => {
    e.preventDefault();
    const day = Number(document.getElementById('holiday-day').value);
    const name = document.getElementById('holiday-name').value.trim();
    if (!name) return;
    try {
      await api.addHoliday({ yearMonth: state.selectedYearMonth, day, name });
      showToast(
        `Feriado dia ${day} registrado. Clique em "Gerar Escala Automática" para aplicar FF à liderança.`
      );
      await loadSchedule();
    } catch (err) {
      showToast(`Erro ao adicionar feriado: ${err.message}`, true);
    }
  });

  // Remover feriado
  container.querySelectorAll('[data-del-holiday]').forEach((btn) => {
    btn.addEventListener('click', async () => {
      const day = Number(btn.dataset.delHoliday);
      try {
        await api.deleteHoliday(state.selectedYearMonth, day);
        showToast(`Feriado dia ${day} removido.`);
        await loadSchedule();
      } catch (err) {
        showToast(`Erro ao remover feriado: ${err.message}`, true);
      }
    });
  });

  // Nova sigla personalizada
  document.getElementById('custom-code-form')?.addEventListener('submit', async (e) => {
    e.preventDefault();
    try {
      const created = await api.createShiftCode({
        code: document.getElementById('code-sigla').value,
        label: document.getElementById('code-label').value,
        category: document.getElementById('code-category').value,
        presetId: document.getElementById('code-preset').value,
        countsTowardCoverage: document.getElementById('code-counts-cov').checked,
        isTwelveHour: document.getElementById('code-is-12h').checked,
      });
      state.shiftDictionary.push(created);
      showToast(`Nova sigla "${created.code}" adicionada ao dicionário e ao editor rápido.`);
      renderRegrasTab();
    } catch (err) {
      showToast(err.message, true);
    }
  });

  // Excluir sigla personalizada
  container.querySelectorAll('[data-del-code]').forEach((btn) => {
    btn.addEventListener('click', async () => {
      const code = btn.dataset.delCode;
      try {
        await api.deleteShiftCode(code);
        state.shiftDictionary = state.shiftDictionary.filter((d) => d.isStrict || d.code !== code);
        showToast(`Sigla personalizada "${code}" removida.`);
        renderRegrasTab();
      } catch (err) {
        showToast(err.message, true);
      }
    });
  });
}

// ============================================================================
// 7. ABA 4: IMPRESSÃO E EXPORTAÇÃO (XLSX, CSV, JSON, PDF/A4)
// ============================================================================

function renderImpressaoTab() {
  const container = document.getElementById('tab-impressao');
  const { sector, daysInMonth, holidays, staff, grid, validation } = state.scheduleData;
  const holidayDaySet = new Set(holidays.map((h) => h.day));
  const daysArray = Array.from({ length: daysInMonth }, (_, i) => i + 1);
  const leadership = staff.filter((m) => m.group === 'lideranca');
  const assistencial = staff.filter((m) => m.group !== 'lideranca');

  const jsonDrawerHtml = state.showJsonDrawer
    ? `
      <div class="json-drawer no-print">
        <div class="json-drawer-header">
          <span class="font-mono" style="font-size:12px;color:var(--slate-300);">
            Payload Estruturado — ${escapeHtml(sector.id)} (${escapeHtml(state.selectedYearMonth)})
          </span>
          <div style="display:flex;gap:0.5rem;">
            <button type="button" id="copy-json-btn" class="btn-secondary">Copiar</button>
            <a
              class="btn-primary-sm"
              style="text-decoration:none;"
              href="/api/export/json?sector_id=${encodeURIComponent(sector.id)}&year_month=${encodeURIComponent(state.selectedYearMonth)}&download=true"
            >
              Baixar JSON
            </a>
          </div>
        </div>
        <pre>${escapeHtml(JSON.stringify(state.jsonPreviewData || {}, null, 2))}</pre>
      </div>
    `
    : '';

  const renderPrintRow = (member) => {
    const memberCells = grid[member.id] || {};
    const segsHtml = buildRowCellSegments(memberCells, daysInMonth)
      .map((seg) => renderCellSegmentHtml(member, seg, grid, validation.cellErrorMap, true))
      .join('');
    return `
      <tr>
        <td class="font-mono" style="white-space:nowrap;">${escapeHtml(member.coren)}</td>
        <td style="font-weight:600;white-space:nowrap;">${escapeHtml(member.name)}</td>
        <td style="white-space:nowrap;">${escapeHtml(member.role)}</td>
        <td class="font-mono" style="text-align:center;white-space:nowrap;">${escapeHtml(member.scheduleTime)}</td>
        ${segsHtml}
      </tr>
    `;
  };

  let assistPrintHtml = '';
  assistencial.forEach((member, idx) => {
    const prev = assistencial[idx - 1];
    const showSub =
      !prev || prev.group !== member.group || prev.baseParity !== member.baseParity;
    if (showSub) {
      assistPrintHtml += `
        <tr style="background:var(--inst-green);color:var(--brand-dark);">
          <td colspan="${4 + daysInMonth}" style="font-weight:600;font-size:9px;">
            ${member.group === 'diurno' ? 'Plantão Diurno (07:00 - 19:00)' : 'Plantão Noturno (19:00 - 07:00)'}
            · ${member.baseParity === 'impar' ? 'Turma Ímpar' : 'Turma Par'}
          </td>
        </tr>
      `;
    }
    assistPrintHtml += renderPrintRow(member);
  });

  const exportParams = `sector_id=${encodeURIComponent(sector.id)}&year_month=${encodeURIComponent(state.selectedYearMonth)}`;

  container.innerHTML = `
    <div class="stack-md">
      <div class="card card-pad no-print" style="display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:1rem;">
        <div>
          <h1 class="page-title" style="font-size:1.1rem;">Pré-visualização Oficial para Impressão e Exportação</h1>
          <p class="page-subtitle" style="font-size:0.75rem;">
            Exporte diretamente em Excel (.xlsx) formatado, CSV, JSON ou imprima em A4 Paisagem.
          </p>
        </div>

        <div style="display:flex;flex-wrap:wrap;gap:0.6rem;">
          <button type="button" id="toggle-json-btn" class="btn-secondary">
            { } ${state.showJsonDrawer ? 'Ocultar JSON API' : 'Ver JSON (FastAPI)'}
          </button>
          <a href="/api/export/xlsx?${exportParams}" class="btn-excel" style="text-decoration:none;">
            ⬇ Exportar Excel (.xlsx)
          </a>
          <a href="/api/export/csv?${exportParams}" class="btn-secondary" style="text-decoration:none;">
            ⬇ Exportar CSV
          </a>
          <button type="button" id="print-page-btn" class="btn-primary">
            🖨 Imprimir / Salvar PDF
          </button>
        </div>
      </div>

      ${jsonDrawerHtml}

      <div class="print-only-container">
        <div class="print-sheet-header">
          <div class="inst-header-left">
            <div class="inst-logo-box">Logo<br/>Hospital</div>
            <div>
              <p class="inst-subtitle">
                ${escapeHtml(state.institution.name)} — ${escapeHtml(state.institution.subtitle)}
              </p>
              <h2 class="inst-title">${escapeHtml(state.institution.documentTitle)}</h2>
            </div>
          </div>
          <div class="font-mono" style="text-align:right;font-size:12px;color:var(--brand-dark);">
            <div><strong>SETOR:</strong> ${escapeHtml(sector.name.toUpperCase())}</div>
            <div><strong>MÊS / ANO:</strong> ${escapeHtml(formatMonthYearLabel(state.selectedYearMonth).toUpperCase())}</div>
          </div>
        </div>

        <table class="print-table">
          <thead>
            <tr>
              <th rowspan="2" style="text-align:left;">COREN</th>
              <th rowspan="2" style="text-align:left;">NOME</th>
              <th rowspan="2" style="text-align:left;">FUNÇÃO</th>
              <th rowspan="2" style="text-align:center;">HORÁRIO</th>
              ${daysArray
                .map((d) => {
                  const wk = getWeekdayIndex(state.selectedYearMonth, d);
                  const isWk = wk === 0 || wk === 6;
                  const bg = isWk ? 'background:#ebfbeb;' : holidayDaySet.has(d) ? 'background:#f3e8ff;' : '';
                  return `<th class="font-mono" style="text-align:center;${bg}">${d}</th>`;
                })
                .join('')}
            </tr>
            <tr>
              ${daysArray
                .map((d) => {
                  const wk = getWeekdayIndex(state.selectedYearMonth, d);
                  const isWk = wk === 0 || wk === 6;
                  const bg = isWk ? 'background:#ebfbeb;font-weight:700;' : '';
                  return `<th class="font-mono" style="text-align:center;${bg}">${WEEKDAY_INITIALS[wk]}</th>`;
                })
                .join('')}
            </tr>
          </thead>
          <tbody>
            ${leadership.map(renderPrintRow).join('')}
            <tr style="background:var(--inst-green);color:var(--brand-dark);">
              <td colspan="${4 + daysInMonth}" style="font-weight:700;text-transform:uppercase;letter-spacing:0.04em;">
                ${escapeHtml(sector.dividerLabel)}
              </td>
            </tr>
            ${assistPrintHtml}
          </tbody>
        </table>

        <div class="print-legend-strip">
          <strong>LEGENDA:</strong>
          ${state.shiftDictionary
            .map(
              (item) =>
                `<span><strong class="font-mono">${escapeHtml(item.displayCode)}</strong>: ${escapeHtml(item.label)}</span>`
            )
            .join('')}
        </div>

        <div class="print-signatures">
          <div class="print-sig-line">
            <div style="font-weight:600;color:var(--slate-900);">${escapeHtml(sector.coordinatorName)}</div>
            <div>Coordenador(a) — ${escapeHtml(sector.name)} · ${escapeHtml(sector.coordinatorCoren)}</div>
          </div>
          <div class="print-sig-line">
            <div style="font-weight:600;color:var(--slate-900);">${escapeHtml(sector.managerName)}</div>
            <div>Gerente de Enfermagem (RT) · ${escapeHtml(sector.managerCoren)}</div>
          </div>
        </div>
      </div>
    </div>
  `;

  document.getElementById('print-page-btn')?.addEventListener('click', () => window.print());

  document.getElementById('toggle-json-btn')?.addEventListener('click', async () => {
    state.showJsonDrawer = !state.showJsonDrawer;
    if (state.showJsonDrawer) {
      state.jsonPreviewData = await api.getJsonExport(sector.id, state.selectedYearMonth);
    }
    renderImpressaoTab();
  });

  document.getElementById('copy-json-btn')?.addEventListener('click', async () => {
    try {
      await navigator.clipboard.writeText(JSON.stringify(state.jsonPreviewData || {}, null, 2));
      showToast('JSON copiado para a área de transferência.');
    } catch {
      showToast('Não foi possível copiar automaticamente; utilize o botão Baixar JSON.', true);
    }
  });
}

// ============================================================================
// 8. REGISTRO DOS EVENTOS GLOBAIS DA PÁGINA E MODAIS
// ============================================================================

document.addEventListener('DOMContentLoaded', () => {
  // Navegação pelas 4 abas
  document.querySelectorAll('.nav-tab').forEach((btn) => {
    btn.addEventListener('click', () => switchTab(btn.dataset.tab));
  });

  document.getElementById('brand-home-btn')?.addEventListener('click', () => switchTab('escala'));
  document.getElementById('top-export-btn')?.addEventListener('click', () => switchTab('impressao'));

  // Troca de Setor
  document.getElementById('sector-select')?.addEventListener('change', (e) => {
    state.selectedSectorId = e.target.value;
    state.highlightedCell = null;
    loadSchedule();
  });

  // Navegação livre de Mês/Ano
  const monthPicker = document.getElementById('month-picker');
  monthPicker?.addEventListener('change', (e) => {
    if (e.target.value) {
      state.selectedYearMonth = e.target.value;
      state.highlightedCell = null;
      loadSchedule();
    }
  });

  document.getElementById('prev-month-btn')?.addEventListener('click', () => {
    state.selectedYearMonth = getPreviousYearMonth(state.selectedYearMonth);
    monthPicker.value = state.selectedYearMonth;
    state.highlightedCell = null;
    loadSchedule();
  });

  document.getElementById('next-month-btn')?.addEventListener('click', () => {
    state.selectedYearMonth = getNextYearMonth(state.selectedYearMonth);
    monthPicker.value = state.selectedYearMonth;
    state.highlightedCell = null;
    loadSchedule();
  });

  // Botão Gerar Escala Automática
  document.getElementById('auto-generate-btn')?.addEventListener('click', async () => {
    try {
      state.scheduleData = await api.generateSchedule(
        state.selectedSectorId,
        state.selectedYearMonth
      );
      state.highlightedCell = null;
      renderContextSummary();
      renderActiveTab();
      showToast(
        `Escala de ${state.scheduleData.sector.name} (${formatMonthYearLabel(state.selectedYearMonth)}) gerada respeitando a virada 12x36.`
      );
    } catch (err) {
      showToast(`Erro ao gerar escala: ${err.message}`, true);
    }
  });

  // Fechamento de modais por botão, clique fora ou ESC
  document.querySelectorAll('[data-close-modal]').forEach((btn) => {
    btn.addEventListener('click', () => {
      document.getElementById(btn.dataset.closeModal)?.classList.add('is-hidden');
    });
  });

  document.querySelectorAll('.modal-backdrop').forEach((backdrop) => {
    backdrop.addEventListener('click', (e) => {
      if (e.target === backdrop) backdrop.classList.add('is-hidden');
    });
  });

  document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape') {
      document.querySelectorAll('.modal-backdrop').forEach((b) => b.classList.add('is-hidden'));
    }
  });

  document.getElementById('toast-close-btn')?.addEventListener('click', () => {
    document.getElementById('toast-container')?.classList.add('is-hidden');
  });

  // Mudança automática de horário (apenas ao criar novo colaborador) e visibilidade de paridade
  document.getElementById('staff-group')?.addEventListener('change', () => {
    const isNew = !document.getElementById('staff-form-id').value;
    syncStaffModalFields(isNew);
  });

  document.getElementById('staff-regime')?.addEventListener('change', () => {
    const isNew = !document.getElementById('staff-form-id').value;
    syncStaffModalFields(isNew);
  });

  document.getElementById('staff-ferista')?.addEventListener('change', (e) => {
    const isNew = !document.getElementById('staff-form-id').value;
    if (isNew && e.target.checked) {
      document.getElementById('staff-regime').value = 'volante';
      syncStaffModalFields(false);
    }
  });

  // Envio do formulário de Colaborador (Criar / Editar)
  document.getElementById('staff-form')?.addEventListener('submit', async (e) => {
    e.preventDefault();
    const staffId = document.getElementById('staff-form-id').value;
    const payload = {
      sectorId: state.selectedSectorId,
      name: document.getElementById('staff-name').value,
      coren: document.getElementById('staff-coren').value,
      scheduleTime: document.getElementById('staff-time').value,
      role: document.getElementById('staff-role').value,
      group: document.getElementById('staff-group').value,
      regime: document.getElementById('staff-regime').value,
      baseParity: document.getElementById('staff-parity').value,
      ehFerista: document.getElementById('staff-ferista').checked,
      yearMonth: state.selectedYearMonth,
    };

    try {
      if (staffId) {
        await api.updateStaff(staffId, payload);
        showToast(`Dados de ${payload.name} atualizados.`);
      } else {
        await api.createStaff(payload);
        showToast(`${payload.name} adicionado(a) à equipe.`);
      }
      document.getElementById('staff-modal-backdrop').classList.add('is-hidden');
      await loadSchedule();
    } catch (err) {
      showToast(`Erro ao salvar colaborador: ${err.message}`, true);
    }
  });

  // Validação ao vivo das datas no modal de Férias
  document.getElementById('vacation-start')?.addEventListener('change', (e) => {
    const endInput = document.getElementById('vacation-end');
    endInput.min = e.target.value;
    if (endInput.value && endInput.value < e.target.value) {
      endInput.value = e.target.value;
    }
    updateVacationPreview();
  });
  document.getElementById('vacation-end')?.addEventListener('change', updateVacationPreview);

  // Envio do formulário de Férias / Afastamento
  document.getElementById('vacation-form')?.addEventListener('submit', async (e) => {
    e.preventDefault();
    const staffId = document.getElementById('vacation-staff-id').value;
    const payload = {
      type: document.getElementById('vacation-type').value,
      startDate: document.getElementById('vacation-start').value,
      endDate: document.getElementById('vacation-end').value,
    };

    try {
      await api.addVacation(staffId, payload);
      document.getElementById('vacation-modal-backdrop').classList.add('is-hidden');
      showToast('Período aplicado na escala.');
      await loadSchedule();
    } catch (err) {
      showToast(`Erro ao aplicar férias/afastamento: ${err.message}`, true);
    }
  });

  // Inicia o carregamento completo ao abrir a página
  bootstrapApp();
});

// ============================================================================
// 9. MODAL GERENCIAR TROCAS DE PLANTÃO (SOLICITAÇÃO, APROVAÇÃO E HISTÓRICO)
// ============================================================================

function updateTrocaTurnoPreview() {
  const solId = document.getElementById('troca-solicitante')?.value;
  const dia = Number(document.getElementById('troca-dia')?.value);
  const preview = document.getElementById('troca-turno-preview');
  if (!preview || !state.scheduleData) return;

  const code = state.scheduleData.grid?.[solId]?.[String(dia)] ?? '';
  preview.value = code || '— (Sem plantão)';
}

function renderTrocasList(trocas) {
  const listEl = document.getElementById('trocas-list');
  if (!listEl) return;

  if (!trocas || trocas.length === 0) {
    listEl.innerHTML = `
      <p class="text-muted-sm" style="text-align:center;padding:1rem;">
        Nenhuma solicitação de troca registrada nesta competência.
      </p>
    `;
    return;
  }

  listEl.innerHTML = trocas
    .map((t) => {
      const actionsHtml =
        t.status === 'PENDENTE'
          ? `
            <div style="display:flex;gap:0.4rem;">
              <button type="button" class="btn-primary-sm" data-approve-troca="${t.id}">
                Aprovar
              </button>
              <button type="button" class="btn-secondary" data-reject-troca="${t.id}">
                Recusar
              </button>
            </div>
          `
          : `<span style="font-size:11px;color:var(--slate-500);">Avaliada em ${escapeHtml(t.avaliadoEm || '')}</span>`;

      return `
        <div class="troca-card" data-troca-id="${t.id}">
          <div style="min-width:0;">
            <div style="display:flex;flex-wrap:wrap;align-items:center;gap:0.45rem;margin-bottom:4px;">
              <span class="troca-status-badge troca-status-${escapeHtml(t.status)}">${escapeHtml(t.status)}</span>
              <strong class="font-mono">Dia ${String(t.dia).padStart(2, '0')} (${escapeHtml(t.turno)})</strong>
              <span style="color:var(--slate-400);">· Criada em ${escapeHtml(t.criadoEm)}</span>
            </div>
            <div>
              <strong>${escapeHtml(t.solicitanteNome)}</strong> (${escapeHtml(t.solicitanteFuncao)})
              → <strong>${escapeHtml(t.substitutoNome)}</strong> (${escapeHtml(t.substitutoFuncao)})
            </div>
          </div>
          ${actionsHtml}
        </div>
      `;
    })
    .join('');

  listEl.querySelectorAll('[data-approve-troca]').forEach((btn) => {
    btn.addEventListener('click', async () => {
      const id = Number(btn.dataset.approveTroca);
      const errBox = document.getElementById('troca-error-box');
      errBox?.classList.add('is-hidden');
      try {
        await api.approveTroca(id);
        showToast('Troca aprovada! A escala foi atualizada automaticamente.');
        await loadSchedule();
        await refreshTrocasModal();
      } catch (err) {
        if (errBox) {
          errBox.textContent = err.message;
          errBox.classList.remove('is-hidden');
        }
        showToast(err.message, true);
      }
    });
  });

  listEl.querySelectorAll('[data-reject-troca]').forEach((btn) => {
    btn.addEventListener('click', async () => {
      const id = Number(btn.dataset.rejectTroca);
      try {
        await api.rejectTroca(id);
        showToast('Solicitação de troca recusada.');
        await loadSchedule();
        await refreshTrocasModal();
      } catch (err) {
        showToast(err.message, true);
      }
    });
  });
}

async function refreshTrocasModal() {
  if (!state.scheduleData) return;
  const escalaId = `${state.selectedSectorId}::${state.selectedYearMonth}`;
  const data = await api.getTrocas(escalaId);
  renderTrocasList(data.trocas);
}

async function openTrocasModal() {
  if (!state.scheduleData) return;
  const backdrop = document.getElementById('trocas-modal-backdrop');
  const subEl = document.getElementById('trocas-modal-subtitle');
  const solSelect = document.getElementById('troca-solicitante');
  const subSelect = document.getElementById('troca-substituto');
  const diaInput = document.getElementById('troca-dia');
  const errBox = document.getElementById('troca-error-box');

  errBox?.classList.add('is-hidden');
  subEl.textContent = `${state.scheduleData.sector.name} · ${formatMonthYearLabel(state.selectedYearMonth)}`;
  diaInput.max = String(state.scheduleData.daysInMonth);

  const optionsHtml = state.scheduleData.staff
    .map(
      (m) =>
        `<option value="${escapeHtml(m.id)}">${escapeHtml(m.name)} (${escapeHtml(m.role)})</option>`
    )
    .join('');

  solSelect.innerHTML = optionsHtml;
  subSelect.innerHTML = optionsHtml;
  if (state.scheduleData.staff.length > 1) {
    subSelect.selectedIndex = 1;
  }

  updateTrocaTurnoPreview();
  backdrop.classList.remove('is-hidden');

  try {
    await refreshTrocasModal();
  } catch (err) {
    showToast(`Erro ao carregar trocas: ${err.message}`, true);
  }
}

document.addEventListener('DOMContentLoaded', () => {
  document.getElementById('open-trocas-btn')?.addEventListener('click', openTrocasModal);
  document.getElementById('troca-solicitante')?.addEventListener('change', updateTrocaTurnoPreview);
  document.getElementById('troca-dia')?.addEventListener('input', updateTrocaTurnoPreview);

  document.getElementById('troca-form')?.addEventListener('submit', async (e) => {
    e.preventDefault();
    const errBox = document.getElementById('troca-error-box');
    errBox?.classList.add('is-hidden');

    const escalaId = `${state.selectedSectorId}::${state.selectedYearMonth}`;
    const payload = {
      escalaId,
      solicitanteId: document.getElementById('troca-solicitante').value,
      substitutoId: document.getElementById('troca-substituto').value,
      dia: Number(document.getElementById('troca-dia').value),
    };

    try {
      await api.createTroca(payload);
      showToast('Solicitação de troca registrada com status PENDENTE.');
      await loadSchedule();
      await refreshTrocasModal();
    } catch (err) {
      if (errBox) {
        errBox.textContent = err.message;
        errBox.classList.remove('is-hidden');
      }
    }
  });
});
