/**
 * Cliente HTTP (fetch) para comunicação entre o Front-end leve e o Backend FastAPI.
 * Centraliza tratamento de erros e URLs da API REST.
 */

/**
 * Executa uma requisição JSON genérica e lança erro amigável caso o HTTP falhe.
 * @param {string} url
 * @param {RequestInit} [options]
 */
async function requestJson(url, options = {}) {
  const headers = {
    'Content-Type': 'application/json',
    ...(options.headers || {}),
  };

  const response = await fetch(url, { ...options, headers });
  if (!response.ok) {
    let detail = `Erro HTTP ${response.status}`;
    try {
      const errData = await response.json();
      if (errData && errData.detail) {
        detail = errData.detail;
      }
    } catch {
      // Ignora erro ao tentar ler corpo não-JSON
    }
    throw new Error(detail);
  }
  return response.json();
}

export const api = {
  /** Carrega instituição, setores, mês padrão e dicionário de siglas. */
  getBootstrap() {
    return requestJson('/api/bootstrap');
  },

  /** Busca a escala mensal completa (com geração automática se mês novo) e validação. */
  getSchedule(sectorId, yearMonth) {
    const params = new URLSearchParams({ sector_id: sectorId, year_month: yearMonth });
    return requestJson(`/api/schedule?${params.toString()}`);
  },

  /** Regenera deterministicamente a escala do setor/mês no servidor. */
  generateSchedule(sectorId, yearMonth) {
    return requestJson('/api/schedule/generate', {
      method: 'POST',
      body: JSON.stringify({ sectorId, yearMonth }),
    });
  },

  /** Atualiza uma célula individual ou um intervalo de férias na grade. */
  updateCell(payload) {
    return requestJson('/api/schedule/cell', {
      method: 'PUT',
      body: JSON.stringify(payload),
    });
  },

  /** Cria um novo colaborador no setor. */
  createStaff(payload) {
    return requestJson('/api/staff', {
      method: 'POST',
      body: JSON.stringify(payload),
    });
  },

  /** Edita dados cadastrais de um colaborador existente. */
  updateStaff(staffId, payload) {
    return requestJson(`/api/staff/${encodeURIComponent(staffId)}`, {
      method: 'PUT',
      body: JSON.stringify(payload),
    });
  },

  /** Remove um colaborador do setor. */
  deleteStaff(staffId) {
    return requestJson(`/api/staff/${encodeURIComponent(staffId)}`, {
      method: 'DELETE',
    });
  },

  /** Registra férias ou afastamento para o colaborador. */
  addVacation(staffId, payload) {
    return requestJson(`/api/staff/${encodeURIComponent(staffId)}/vacations`, {
      method: 'POST',
      body: JSON.stringify(payload),
    });
  },

  /** Remove todas as férias/afastamentos do colaborador e restaura seus plantões. */
  clearVacations(staffId) {
    return requestJson(`/api/staff/${encodeURIComponent(staffId)}/vacations`, {
      method: 'DELETE',
    });
  },

  /** Atualiza metas de cobertura mínima e nomes de assinatura do setor. */
  updateSector(sectorId, payload) {
    return requestJson(`/api/sectors/${encodeURIComponent(sectorId)}`, {
      method: 'PUT',
      body: JSON.stringify(payload),
    });
  },

  /** Adiciona ou atualiza um feriado em um mês/ano. */
  addHoliday(payload) {
    return requestJson('/api/holidays', {
      method: 'POST',
      body: JSON.stringify(payload),
    });
  },

  /** Remove um feriado do mês/ano informado. */
  deleteHoliday(yearMonth, day) {
    return requestJson(
      `/api/holidays/${encodeURIComponent(yearMonth)}/${encodeURIComponent(String(day))}`,
      { method: 'DELETE' }
    );
  },

  /** Cria uma sigla personalizada no dicionário. */
  createShiftCode(payload) {
    return requestJson('/api/shift-codes', {
      method: 'POST',
      body: JSON.stringify(payload),
    });
  },

  /** Remove uma sigla personalizada (siglas oficiais são protegidas no backend). */
  deleteShiftCode(code) {
    return requestJson(`/api/shift-codes/${encodeURIComponent(code)}`, {
      method: 'DELETE',
    });
  },

  /** Obtém o payload JSON oficial para pré-visualização na aba Impressão. */
  getJsonExport(sectorId, yearMonth) {
    const params = new URLSearchParams({ sector_id: sectorId, year_month: yearMonth });
    return requestJson(`/api/export/json?${params.toString()}`);
  },

  /** Busca feristas da mesma categoria disponíveis no dia anterior, atual e seguinte. */
  getAvailableFeristas(sectorId, yearMonth, staffId, day) {
    const params = new URLSearchParams({
      sector_id: sectorId,
      year_month: yearMonth,
      staff_id: staffId,
      day: String(day),
    });
    return requestJson(`/api/schedule/available-feristas?${params.toString()}`);
  },

  /** Lista as trocas de plantão e pendências da escala ativa. */
  getTrocas(escalaId) {
    const params = new URLSearchParams({ escala_id: escalaId });
    return requestJson(`/api/trocas?${params.toString()}`);
  },

  /** Solicita uma nova troca de plantão (sempre criada como PENDENTE). */
  createTroca(payload) {
    return requestJson('/api/trocas', {
      method: 'POST',
      body: JSON.stringify(payload),
    });
  },

  /** Aprova uma troca pendente e transfere o plantão na grade. */
  approveTroca(trocaId) {
    return requestJson(`/api/trocas/${encodeURIComponent(String(trocaId))}/aprovar`, {
      method: 'POST',
    });
  },

  /** Recusa uma troca pendente sem alterar a grade. */
  rejectTroca(trocaId) {
    return requestJson(`/api/trocas/${encodeURIComponent(String(trocaId))}/recusar`, {
      method: 'POST',
    });
  },
};
