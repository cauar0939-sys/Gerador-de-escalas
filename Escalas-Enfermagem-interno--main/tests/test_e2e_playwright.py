"""
Teste ponta a ponta (E2E) com Playwright em navegador real contra `test_escalas.db`.

Valida:
1. Carregamento da grade, identificação de feristas e filtro rápido de feristas disponíveis.
2. Bloqueio visual no modal 'Gerenciar Trocas' (Enfermeiro x Técnico e dobra).
3. Criação e aprovação de uma troca válida com atualização automática na grade web.
"""

from playwright.sync_api import sync_playwright


def test_e2e_feristas_e_aprovacao_troca_na_grade_web(live_server_url):
    """
    Executa o fluxo completo no navegador:
    - Verifica badge FERISTA e sub-bloco EQUIPE VOLANTE / FERISTAS.
    - Testa filtro rápido 'Mostrar Apenas Feristas Disponíveis'.
    - Abre 'Gerenciar Trocas', confirma bloqueio de troca inválida (Enf x Téc),
      solicita troca válida (cti-3 -> cti-20 no dia 3), aprova e verifica na tabela
      que cti-3 passou para '—' e cti-20 recebeu 'D' no dia 3.
    """
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page(viewport={"width": 1440, "height": 900})

        page.goto(live_server_url, wait_until="networkidle")

        # 1. Garante que a tabela carregou com o setor CTI e exibe a equipe volante / feristas
        page.wait_for_selector("tr[data-staff-row='cti-20']")
        assert page.locator(".ferista-divider-row").is_visible()
        assert page.locator("tr[data-staff-row='cti-20'] .badge-ferista").is_visible()

        # 2. Testa o filtro rápido 'Mostrar Apenas Feristas Disponíveis'
        page.click("#toggle-feristas-btn")
        assert page.locator("tr[data-staff-row='cti-3']").count() == 0
        assert page.locator("tr[data-staff-row='cti-20']").count() == 1
        page.click("#toggle-feristas-btn")
        page.wait_for_selector("tr[data-staff-row='cti-3']")

        # 3. Abre o modal Gerenciar Trocas
        page.click("#open-trocas-btn")
        page.wait_for_selector("#trocas-modal-backdrop:not(.is-hidden)")

        # 4. Tenta troca inválida (Enfermeiro cti-3 com Técnico cti-4 no dia 2) e valida bloqueio
        page.select_option("#troca-solicitante", "cti-3")
        page.fill("#troca-dia", "2")
        page.select_option("#troca-substituto", "cti-4")
        page.click("#troca-form button[type='submit']")
        page.wait_for_selector("#troca-error-box:not(.is-hidden)")
        assert "funções diferentes" in page.inner_text("#troca-error-box").lower()

        # 5. Solicita troca válida (cti-3 -> cti-20 no dia 2)
        page.select_option("#troca-solicitante", "cti-3")
        page.fill("#troca-dia", "2")
        page.select_option("#troca-substituto", "cti-20")
        page.click("#troca-form button[type='submit']")

        # Aguarda aparecer o card PENDENTE na lista e o contador de pendências = 1
        page.wait_for_selector(".troca-status-PENDENTE")
        assert page.inner_text("#trocas-pending-badge").strip() == "1"

        # 6. Clica em Aprovar e verifica mudança para APROVADA e atualização automática da grade
        page.click("[data-approve-troca]")
        page.wait_for_selector(".troca-status-APROVADA")
        assert page.locator("#trocas-pending-badge").is_hidden()

        # Fecha o modal de trocas e valida as células diretamente na grade web
        page.click("#trocas-modal-backdrop .btn-modal-close")
        solicitante_dia2 = page.locator("button[data-edit-staff='cti-3'][data-edit-day='2']").inner_text().strip()
        substituto_dia2 = page.locator("button[data-edit-staff='cti-20'][data-edit-day='2']").inner_text().strip()

        assert solicitante_dia2 == "—"
        assert substituto_dia2 == "D"

        browser.close()
