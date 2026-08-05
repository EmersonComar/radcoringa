"""
Suite de testes automatizados — RADCoringa
==========================================
Cobertura:
  - Models: Cliente (criação, expiração automática, management_token, validações)
  - Forms: ClienteForm (validação de data, pool) e IPFormSet (limite de 5 IPs)
  - Views públicas: Home, Detalhes, Historico, LogsAAA
  - Views protegidas: Gerenciar, GerenciarEditar, GerenciarDesativar (token UUID)
  - Segurança: rate limiting, token inválido, desativar via GET bloqueado
  - API: BillingAccounting (token Bearer)
  - Templates: classes MD3 (md-field--filled) e controles do formset
    dinâmico de IPs (botão "Inserir mais" / remover) em cadastro.html
"""

import uuid
from datetime import timedelta
from unittest.mock import patch

from django.test import TestCase, Client
from django.urls import reverse
from django.utils import timezone

from coringa.models import Cliente, ClienteIP


# ──────────────────────────────────────────────────────────────
# Helpers
# ──────────────────────────────────────────────────────────────

def make_cliente(nome="Provedor Teste", dias=7, status="ativo", **kwargs):
    """Cria e retorna um Cliente válido para uso nos testes."""
    return Cliente.objects.create(
        nome=nome,
        data_expiracao=timezone.now() + timedelta(days=dias),
        status=status,
        **kwargs,
    )


def make_ip(cliente, endereco="192.168.100.0/24"):
    """Cria e retorna um ClienteIP associado ao cliente."""
    return ClienteIP.objects.create(cliente=cliente, endereco_ip=endereco)


# ──────────────────────────────────────────────────────────────
# 1. TESTES DE MODEL
# ──────────────────────────────────────────────────────────────

class ClienteModelTest(TestCase):
    """Testa a integridade e comportamento do model Cliente."""

    def test_cliente_criado_com_sucesso(self):
        """Cliente é persistido com os dados corretos."""
        c = make_cliente()
        self.assertEqual(Cliente.objects.count(), 1)
        self.assertEqual(c.nome, "Provedor Teste")
        self.assertEqual(c.status, "ativo")

    def test_management_token_gerado_automaticamente(self):
        """management_token deve ser um UUID único e gerado sem intervenção."""
        c = make_cliente()
        self.assertIsNotNone(c.management_token)
        self.assertIsInstance(c.management_token, uuid.UUID)

    def test_management_token_unico_entre_clientes(self):
        """Dois clientes nunca compartilham o mesmo management_token."""
        c1 = make_cliente(nome="P1")
        c2 = make_cliente(nome="P2")
        self.assertNotEqual(c1.management_token, c2.management_token)

    def test_secret_gerado_automaticamente(self):
        """Campo secret deve ser preenchido automaticamente."""
        c = make_cliente()
        self.assertIsNotNone(c.secret)
        self.assertEqual(len(c.secret), 16)

    def test_secret_unico_entre_clientes(self):
        """Dois clientes nunca compartilham o mesmo secret."""
        c1 = make_cliente(nome="P1")
        c2 = make_cliente(nome="P2")
        self.assertNotEqual(c1.secret, c2.secret)

    def test_status_expirado_ao_salvar_com_data_passada(self):
        """Cliente ativo com data no passado deve mudar para 'expirado' ao salvar."""
        c = Cliente.objects.create(
            nome="Expirado",
            data_expiracao=timezone.now() - timedelta(hours=1),
            status="ativo",
        )
        self.assertEqual(c.status, "expirado")

    def test_status_ativo_ao_salvar_com_data_futura(self):
        """Cliente expirado com data futura deve voltar para 'ativo' ao salvar."""
        c = make_cliente(status="expirado")
        # Status ainda 'expirado' antes de salvar — mas data é futura
        c.save()
        self.assertEqual(c.status, "ativo")

    def test_str_retorna_nome(self):
        """__str__ do Cliente deve retornar o nome."""
        c = make_cliente(nome="ISP Exemplo")
        self.assertEqual(str(c), "ISP Exemplo")

    def test_cliente_ip_associado(self):
        """ClienteIP deve ser associado corretamente ao Cliente."""
        c = make_cliente()
        ip = make_ip(c)
        self.assertEqual(ip.cliente, c)
        self.assertEqual(c.Lista_ips.count(), 1)


# ──────────────────────────────────────────────────────────────
# 2. TESTES DE FORM
# ──────────────────────────────────────────────────────────────

class ClienteFormTest(TestCase):
    """Testa validações do ClienteForm."""

    def _base_data(self, **kwargs):
        """Retorna dados mínimos válidos para o form."""
        local_now = timezone.localtime(timezone.now())
        data = {
            "nome": "Provedor X",
            "data_expiracao": (local_now + timedelta(days=5)).strftime(
                "%Y-%m-%dT%H:%M"
            ),
            "observacao": "",
            "habilitar_pool": False,
            "pool_name_input": "",
            "pool_block": "",
        }
        data.update(kwargs)
        return data

    def test_form_valido_com_dados_corretos(self):
        from coringa.forms import ClienteForm
        form = ClienteForm(data=self._base_data())
        self.assertTrue(form.is_valid(), form.errors)

    def test_data_expiracao_no_passado_invalida(self):
        from coringa.forms import ClienteForm
        local_now = timezone.localtime(timezone.now())
        data = self._base_data(
            data_expiracao=(local_now - timedelta(hours=1)).strftime(
                "%Y-%m-%dT%H:%M"
            )
        )
        form = ClienteForm(data=data)
        self.assertFalse(form.is_valid(), "Formulário aceitou incorretamente data no passado.")
        self.assertIn("data_expiracao", form.errors)

    def test_data_expiracao_acima_de_30_dias_invalida(self):
        from coringa.forms import ClienteForm
        local_now = timezone.localtime(timezone.now())
        data = self._base_data(
            data_expiracao=(local_now + timedelta(days=31)).strftime(
                "%Y-%m-%dT%H:%M"
            )
        )
        form = ClienteForm(data=data)
        self.assertFalse(form.is_valid())
        self.assertIn("data_expiracao", form.errors)

    def test_pool_habilitado_sem_nome_invalido(self):
        from coringa.forms import ClienteForm
        data = self._base_data(habilitar_pool=True, pool_block="192.168.1.0/24")
        form = ClienteForm(data=data)
        self.assertFalse(form.is_valid())
        self.assertIn("pool_name_input", form.errors)

    def test_pool_habilitado_sem_bloco_invalido(self):
        from coringa.forms import ClienteForm
        data = self._base_data(habilitar_pool=True, pool_name_input="pool1")
        form = ClienteForm(data=data)
        self.assertFalse(form.is_valid())
        self.assertIn("pool_block", form.errors)


class IPFormSetTest(TestCase):
    """Testa o formset de ClienteIP isoladamente — regra de limite de 5 IPs."""

    def _formset_data(self, ips):
        data = {
            "Lista_ips-TOTAL_FORMS": str(len(ips)),
            "Lista_ips-INITIAL_FORMS": "0",
            "Lista_ips-MIN_NUM_FORMS": "0",
            "Lista_ips-MAX_NUM_FORMS": "5",
        }
        for i, ip in enumerate(ips):
            data[f"Lista_ips-{i}-endereco_ip"] = ip
        return data

    def test_formset_valido_com_5_ips(self):
        from coringa.forms import IPFormSet
        ips = [f"192.168.{i}.0/24" for i in range(5)]
        formset = IPFormSet(data=self._formset_data(ips))
        self.assertTrue(formset.is_valid(), formset.errors)

    def test_formset_invalido_com_mais_de_5_ips(self):
        """Mais de 5 IPs deve ser rejeitado pela regra de negócio do formset."""
        from coringa.forms import IPFormSet
        ips = [f"192.168.{i}.0/24" for i in range(6)]
        formset = IPFormSet(data=self._formset_data(ips))
        self.assertFalse(formset.is_valid())
        self.assertTrue(formset.non_form_errors())

    def test_formset_valido_com_apenas_1_ip(self):
        """Um único IP preenchido (o slot inicial visível no formulário) já é válido."""
        from coringa.forms import IPFormSet
        formset = IPFormSet(data=self._formset_data(["192.168.0.0/24"]))
        self.assertTrue(formset.is_valid(), formset.errors)

    def test_formset_ignora_slots_extras_em_branco(self):
        """Slots extras deixados em branco (não preenchidos pelo usuário) não invalidam o formset."""
        from coringa.forms import IPFormSet
        data = self._formset_data(["192.168.0.0/24"])
        # Simula os demais slots do extra=5 presentes no HTML mas vazios.
        data["Lista_ips-TOTAL_FORMS"] = "5"
        for i in range(1, 5):
            data[f"Lista_ips-{i}-endereco_ip"] = ""
        formset = IPFormSet(data=data)
        self.assertTrue(formset.is_valid(), formset.errors)


class ValidarIPTest(TestCase):
    """Testa o validador de IP/CIDR dos modelos."""

    def test_ip_valido_24(self):
        from django.core.exceptions import ValidationError
        from coringa.models import validar_ip
        try:
            validar_ip("192.168.1.0/24")
        except ValidationError:
            self.fail("validar_ip() levantou ValidationError para /24 válido")

    def test_bloco_maior_que_24_invalido(self):
        from django.core.exceptions import ValidationError
        from coringa.models import validar_ip
        with self.assertRaises(ValidationError):
            validar_ip("10.0.0.0/16")

    def test_ip_invalido_levanta_erro(self):
        from django.core.exceptions import ValidationError
        from coringa.models import validar_ip
        with self.assertRaises(ValidationError):
            validar_ip("nao_e_um_ip")


# ──────────────────────────────────────────────────────────────
# 3. TESTES DE VIEWS PÚBLICAS
# ──────────────────────────────────────────────────────────────

class HomeViewTest(TestCase):
    """Testa a view pública de listagem."""

    def test_home_retorna_200(self):
        response = self.client.get(reverse("home"))
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "coringa/home.html")

    def test_home_lista_apenas_clientes_ativos(self):
        make_cliente(nome="Ativo")
        make_cliente(nome="Inativo", status="inativo")
        make_cliente(nome="Expirado", dias=-1)  # status 'expirado' ao salvar
        response = self.client.get(reverse("home"))
        clientes = response.context["clientes"]
        nomes = [c.nome for c in clientes]
        self.assertIn("Ativo", nomes)
        self.assertNotIn("Inativo", nomes)

    def test_home_sem_links_de_acao(self):
        """Página pública não deve conter nenhum link de edição, desativação ou detalhes."""
        make_cliente()
        response = self.client.get(reverse("home"))
        self.assertNotContains(response, "/editar/")
        self.assertNotContains(response, "/desativar/")
        self.assertNotContains(response, "gerenciar_detalhes")
        self.assertNotContains(response, "Detalhes")


class DetalhesViewTest(TestCase):
    """Testa a view de detalhes protegida por management_token (UUID)."""

    def setUp(self):
        self.cliente = make_cliente()
        make_ip(self.cliente)
        self.url = reverse("gerenciar_detalhes", kwargs={"token": self.cliente.management_token})

    def test_detalhes_retorna_200_com_token_valido(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)

    def test_detalhes_404_para_token_inexistente(self):
        url = reverse("gerenciar_detalhes", kwargs={"token": uuid.uuid4()})
        response = self.client.get(url)
        self.assertEqual(response.status_code, 404)

    def test_detalhes_nao_contem_botoes_gerenciamento(self):
        """Tela de detalhes não deve expor links de edição/desativação."""
        response = self.client.get(self.url)
        self.assertNotContains(response, "gerenciar_editar")
        self.assertNotContains(response, "gerenciar_desativar")


class HistoricoViewTest(TestCase):
    """Testa a view de histórico."""

    def test_historico_retorna_200(self):
        response = self.client.get(reverse("historico"))
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "coringa/historico.html")

    def test_historico_lista_todos_clientes(self):
        make_cliente(nome="Ativo")
        make_cliente(nome="Inativo", status="inativo")
        response = self.client.get(reverse("historico"))
        total = response.context["total"]
        self.assertEqual(total, 2)


# ──────────────────────────────────────────────────────────────
# 4. TESTES DE CADASTRO E RATE LIMITING
# ──────────────────────────────────────────────────────────────

class CadastroViewTest(TestCase):
    """Testa a view de cadastro e o rate limiting."""

    def setUp(self):
        from django.core.cache import cache
        cache.clear()

    def _post_cadastro(self, nome="Provedor Teste", dias=5, ips=None):
        """Realiza um POST de cadastro com dados mínimos válidos.

        `ips`: lista opcional de endereços IP a enviar no formset.
        """
        local_now = timezone.localtime(timezone.now())
        expiracao = (local_now + timedelta(days=dias)).strftime("%Y-%m-%dT%H:%M")
        ips = ips or []
        data = {
            "nome": nome,
            "data_expiracao": expiracao,
            "observacao": "",
            "habilitar_pool": "",
            "pool_name_input": "",
            "pool_block": "",
            # Management form do formset de IPs
            "Lista_ips-TOTAL_FORMS": str(len(ips)),
            "Lista_ips-INITIAL_FORMS": "0",
            "Lista_ips-MIN_NUM_FORMS": "0",
            "Lista_ips-MAX_NUM_FORMS": "5",
        }
        for i, ip in enumerate(ips):
            data[f"Lista_ips-{i}-endereco_ip"] = ip
        return self.client.post(reverse("Cadastro"), data)

    def test_cadastro_get_retorna_formulario(self):
        response = self.client.get(reverse("Cadastro"))
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "coringa/cadastro.html")

    def test_cadastro_template_campo_razao_social_usa_estilo_filled(self):
        """Regressão: o campo Razão Social deve ter md-field--filled, como os
        demais campos da mesma linha do grid (senão o label não fica
        alinhado com os vizinhos em telas largas)."""
        response = self.client.get(reverse("Cadastro"))
        self.assertContains(
            response,
            '<div class="md-field md-field--filled">\n'
            '                    <input type="text" name="nome"',
        )

    def test_cadastro_template_contem_controles_de_ip_dinamico(self):
        """Regressão: o botão "Inserir mais" e o botão de remover de cada
        linha do formset de IPs devem estar presentes no HTML."""
        response = self.client.get(reverse("Cadastro"))
        self.assertContains(response, 'id="add-ip-btn"')
        self.assertContains(response, 'class="md-icon-button ip-form-remove"')
        self.assertContains(response, 'data-has-instance="0"')

    def test_cadastro_post_valido_cria_cliente_e_redireciona(self):
        response = self._post_cadastro()
        self.assertEqual(Cliente.objects.count(), 1)
        cliente = Cliente.objects.first()
        # Deve redirecionar para a URL de gerenciamento
        self.assertRedirects(
            response,
            reverse("gerenciar", kwargs={"token": cliente.management_token}),
            fetch_redirect_response=False,
        )

    def test_cadastro_com_multiplos_ips_cria_todos(self):
        """Cadastro com vários IPs (dentro do limite de 5) deve salvar todos."""
        ips = ["192.168.1.0/24", "192.168.2.0/24", "192.168.3.0/24"]
        self._post_cadastro(ips=ips)
        cliente = Cliente.objects.get()
        self.assertEqual(cliente.Lista_ips.count(), 3)
        self.assertEqual(
            set(cliente.Lista_ips.values_list("endereco_ip", flat=True)), set(ips)
        )

    def test_cadastro_com_mais_de_5_ips_nao_salva(self):
        """Mais de 5 IPs no cadastro deve ser rejeitado — nada é salvo."""
        ips = [f"192.168.{i}.0/24" for i in range(6)]
        response = self._post_cadastro(ips=ips)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(Cliente.objects.count(), 0)

    def test_cadastro_data_passada_nao_salva(self):
        self._post_cadastro(dias=-1)
        self.assertEqual(Cliente.objects.count(), 0)

    def test_cadastro_data_acima_30_dias_nao_salva(self):
        self._post_cadastro(dias=31)
        self.assertEqual(Cliente.objects.count(), 0)

    def test_rate_limiting_bloqueia_apos_5_tentativas(self):
        """O 6° POST de cadastro no mesmo IP deve retornar 429."""
        from django.core.cache import cache
        cache.clear()

        for i in range(5):
            self._post_cadastro(nome=f"Provedor {i}")

        response = self._post_cadastro(nome="Provedor Extra")
        self.assertEqual(response.status_code, 429)

    def test_rate_limiting_nao_bloqueia_antes_do_limite(self):
        """O 5° POST ainda deve ser processado normalmente."""
        from django.core.cache import cache
        cache.clear()

        for i in range(4):
            self._post_cadastro(nome=f"Provedor {i}")

        response = self._post_cadastro(nome="Quinto Provedor")
        # Deve ser criado (não bloqueado) — 200 com form inválido OU redirect
        self.assertNotEqual(response.status_code, 429)


# ──────────────────────────────────────────────────────────────
# 5. TESTES DE GERENCIAMENTO POR TOKEN
# ──────────────────────────────────────────────────────────────

class GerenciarViewTest(TestCase):
    """Testa as views protegidas por management_token."""

    def setUp(self):
        from django.core.cache import cache
        cache.clear()
        self.cliente = make_cliente()
        make_ip(self.cliente)
        self.token = self.cliente.management_token
        self.url_gerenciar = reverse("gerenciar", kwargs={"token": self.token})
        self.url_editar = reverse("gerenciar_editar", kwargs={"token": self.token})
        self.url_desativar = reverse("gerenciar_desativar", kwargs={"token": self.token})

    # ── Gerenciar (hub)
    def test_gerenciar_com_token_valido_retorna_200(self):
        response = self.client.get(self.url_gerenciar)
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "coringa/gerenciar.html")

    def test_gerenciar_com_token_invalido_retorna_404(self):
        url = reverse("gerenciar", kwargs={"token": uuid.uuid4()})
        response = self.client.get(url)
        self.assertEqual(response.status_code, 404)

    def test_gerenciar_exibe_dados_do_cliente(self):
        response = self.client.get(self.url_gerenciar)
        self.assertContains(response, self.cliente.nome)
        self.assertContains(response, self.cliente.secret)

    def test_gerenciar_exibe_aviso_de_salvar_link(self):
        """Página deve alertar o usuário para salvar o link de gerenciamento."""
        response = self.client.get(self.url_gerenciar)
        self.assertContains(response, "Salve este link")

    # ── Editar
    def test_gerenciar_editar_get_retorna_formulario(self):
        response = self.client.get(self.url_editar)
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "coringa/cadastro.html")

    def test_gerenciar_editar_token_invalido_retorna_404(self):
        url = reverse("gerenciar_editar", kwargs={"token": uuid.uuid4()})
        response = self.client.get(url)
        self.assertEqual(response.status_code, 404)

    def test_gerenciar_editar_post_valido_atualiza_cliente(self):
        local_now = timezone.localtime(timezone.now())
        expiracao = (local_now + timedelta(days=10)).strftime("%Y-%m-%dT%H:%M")
        data = {
            "nome": "Provedor Editado",
            "data_expiracao": expiracao,
            "observacao": "",
            "habilitar_pool": "",
            "pool_name_input": "",
            "pool_block": "",
            "Lista_ips-TOTAL_FORMS": "1",
            "Lista_ips-INITIAL_FORMS": "1",
            "Lista_ips-MIN_NUM_FORMS": "0",
            "Lista_ips-MAX_NUM_FORMS": "5",
            "Lista_ips-0-id": self.cliente.Lista_ips.first().pk,
            "Lista_ips-0-cliente": self.cliente.pk,
            "Lista_ips-0-endereco_ip": "192.168.100.0/24",
        }
        response = self.client.post(self.url_editar, data)
        self.cliente.refresh_from_db()
        self.assertEqual(self.cliente.nome, "Provedor Editado")
        self.assertRedirects(
            response,
            self.url_gerenciar,
            fetch_redirect_response=False,
        )

    def test_gerenciar_editar_post_remove_ip_via_delete(self):
        """Marcar o checkbox DELETE de um IP existente deve removê-lo ao salvar
        (é o que o botão "Remover" do formset dinâmico aciona via JS)."""
        ip_existente = self.cliente.Lista_ips.first()
        local_now = timezone.localtime(timezone.now())
        expiracao = (local_now + timedelta(days=10)).strftime("%Y-%m-%dT%H:%M")
        data = {
            "nome": self.cliente.nome,
            "data_expiracao": expiracao,
            "observacao": "",
            "habilitar_pool": "",
            "pool_name_input": "",
            "pool_block": "",
            "Lista_ips-TOTAL_FORMS": "1",
            "Lista_ips-INITIAL_FORMS": "1",
            "Lista_ips-MIN_NUM_FORMS": "0",
            "Lista_ips-MAX_NUM_FORMS": "5",
            "Lista_ips-0-id": ip_existente.pk,
            "Lista_ips-0-cliente": self.cliente.pk,
            "Lista_ips-0-endereco_ip": ip_existente.endereco_ip,
            "Lista_ips-0-DELETE": "on",
        }
        self.client.post(self.url_editar, data)
        self.assertEqual(self.cliente.Lista_ips.count(), 0)

    def test_gerenciar_editar_post_adiciona_novo_ip(self):
        """Preencher um slot extra (antes escondido, revelado por "Inserir
        mais") deve adicionar um novo IP ao cliente existente."""
        ip_existente = self.cliente.Lista_ips.first()
        local_now = timezone.localtime(timezone.now())
        expiracao = (local_now + timedelta(days=10)).strftime("%Y-%m-%dT%H:%M")
        data = {
            "nome": self.cliente.nome,
            "data_expiracao": expiracao,
            "observacao": "",
            "habilitar_pool": "",
            "pool_name_input": "",
            "pool_block": "",
            "Lista_ips-TOTAL_FORMS": "2",
            "Lista_ips-INITIAL_FORMS": "1",
            "Lista_ips-MIN_NUM_FORMS": "0",
            "Lista_ips-MAX_NUM_FORMS": "5",
            "Lista_ips-0-id": ip_existente.pk,
            "Lista_ips-0-cliente": self.cliente.pk,
            "Lista_ips-0-endereco_ip": ip_existente.endereco_ip,
            "Lista_ips-1-id": "",
            "Lista_ips-1-endereco_ip": "10.0.0.0/24",
        }
        self.client.post(self.url_editar, data)
        self.assertEqual(self.cliente.Lista_ips.count(), 2)
        self.assertTrue(self.cliente.Lista_ips.filter(endereco_ip="10.0.0.0/24").exists())

    # ── Desativar
    def test_gerenciar_desativar_post_muda_status_para_inativo(self):
        self.assertEqual(self.cliente.status, "ativo")
        response = self.client.post(self.url_desativar)
        self.cliente.refresh_from_db()
        self.assertEqual(self.cliente.status, "inativo")
        self.assertRedirects(
            response,
            self.url_gerenciar,
            fetch_redirect_response=False,
        )

    def test_gerenciar_desativar_via_get_bloqueado(self):
        """GerenciarDesativar deve rejeitar GET — apenas POST é permitido."""
        response = self.client.get(self.url_desativar)
        self.assertEqual(response.status_code, 405)

    def test_gerenciar_desativar_token_invalido_retorna_404(self):
        url = reverse("gerenciar_desativar", kwargs={"token": uuid.uuid4()})
        response = self.client.post(url)
        self.assertEqual(response.status_code, 404)

    def test_management_token_nao_muda_apos_edicao(self):
        """O token de gerenciamento não deve ser alterado ao editar o cliente."""
        token_original = self.cliente.management_token
        self.cliente.nome = "Novo Nome"
        self.cliente.save()
        self.cliente.refresh_from_db()
        self.assertEqual(self.cliente.management_token, token_original)


# ──────────────────────────────────────────────────────────────
# 6. TESTES DE SEGURANÇA — ROTAS ANTIGAS REMOVIDAS
# ──────────────────────────────────────────────────────────────

class RotasPublicasRemovidasTest(TestCase):
    """Garante que as rotas /editar/, /desativar/ e /ativar/ por pk não existem."""

    def setUp(self):
        self.cliente = make_cliente()

    def test_rota_editar_por_pk_nao_existe(self):
        """Rota /editar/<pk>/ deve retornar 404 (removida das URLs)."""
        response = self.client.get(f"/editar/{self.cliente.pk}/")
        self.assertEqual(response.status_code, 404)

    def test_rota_desativar_por_pk_nao_existe(self):
        """Rota /desativar/<pk>/ deve retornar 404 (removida das URLs)."""
        response = self.client.post(f"/desativar/{self.cliente.pk}/")
        self.assertEqual(response.status_code, 404)

    def test_rota_ativar_por_pk_nao_existe(self):
        """Rota /ativar/<pk>/ deve retornar 404 (removida das URLs)."""
        response = self.client.get(f"/ativar/{self.cliente.pk}/")
        self.assertEqual(response.status_code, 404)


# ──────────────────────────────────────────────────────────────
# 7. TESTES DA API BillingAccounting
# ──────────────────────────────────────────────────────────────

class BillingAccountingTest(TestCase):
    """Testa o endpoint de API para billing."""

    def setUp(self):
        self.url = reverse("billing_accounting")
        self.token_valido = "token-secreto-teste"

    @patch.dict("os.environ", {"BILLING_API_TOKEN": "token-secreto-teste"})
    def test_sem_token_retorna_401(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 401)
        self.assertFalse(response.json()["success"])

    @patch.dict("os.environ", {"BILLING_API_TOKEN": "token-secreto-teste"})
    def test_token_invalido_retorna_401(self):
        response = self.client.get(self.url, HTTP_AUTHORIZATION="Bearer token-errado")
        self.assertEqual(response.status_code, 401)

    @patch.dict("os.environ", {"BILLING_API_TOKEN": "token-secreto-teste"})
    def test_token_valido_bearer_retorna_200(self):
        response = self.client.get(
            self.url, HTTP_AUTHORIZATION="Bearer token-secreto-teste"
        )
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertTrue(data["success"])
        self.assertIn("data", data)

    @patch.dict("os.environ", {"BILLING_API_TOKEN": "token-secreto-teste"})
    def test_token_valido_querystring_retorna_200(self):
        response = self.client.get(self.url, {"token": "token-secreto-teste"})
        self.assertEqual(response.status_code, 200)

    @patch.dict("os.environ", {"BILLING_API_TOKEN": "token-secreto-teste"})
    def test_cliente_inexistente_retorna_404_json(self):
        response = self.client.get(
            self.url,
            {"token": "token-secreto-teste", "cliente_id": "99999"},
        )
        self.assertEqual(response.status_code, 404)
        self.assertFalse(response.json()["success"])


# ──────────────────────────────────────────────────────────────
# 8. TESTES DE EXPIRAÇÃO AUTOMÁTICA
# ──────────────────────────────────────────────────────────────

class ExpiracaoAutomaticaTest(TestCase):
    """Testa se clientes expirados são detectados corretamente pela Home."""

    def test_home_marca_clientes_expirados(self):
        """
        Um cliente ativo com data_expiracao no passado deve ter seu
        status alterado para 'expirado' quando a Home é acessada.
        """
        # Cria diretamente no banco sem passar pelo save() do model
        # para simular que o tempo passou após o cadastro
        c = Cliente.objects.create(
            nome="Para Expirar",
            data_expiracao=timezone.now() + timedelta(seconds=1),
            status="ativo",
        )
        # Força data para o passado sem acionar o save()
        Cliente.objects.filter(pk=c.pk).update(
            data_expiracao=timezone.now() - timedelta(hours=1)
        )

        self.client.get(reverse("home"))
        c.refresh_from_db()
        self.assertEqual(c.status, "expirado")

    def test_cliente_expirado_nao_aparece_na_home(self):
        """Cliente com status 'expirado' não deve estar na listagem da home."""
        make_cliente(nome="Expirado", dias=-1)
        response = self.client.get(reverse("home"))
        nomes = [c.nome for c in response.context["clientes"]]
        self.assertNotIn("Expirado", nomes)


# ──────────────────────────────────────────────────────────────
# 9. TESTES DE VIEWS — LOGS AAA
# ──────────────────────────────────────────────────────────────

class LogsAAAViewTest(TestCase):
    """Testa a view de logs de autenticação/contabilidade (filtro por UUID)."""

    def test_logs_aaa_retorna_200(self):
        response = self.client.get(reverse("logs_aaa"))
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "coringa/logs.html")

    def test_logs_aaa_uuid_invalido_sinaliza_erro(self):
        response = self.client.get(reverse("logs_aaa"), {"uuid": "nao-e-um-uuid"})
        self.assertTrue(response.context["uuid_invalido"])

    def test_logs_aaa_uuid_valido_identifica_cliente(self):
        cliente = make_cliente(nome="Provedor Logs")
        response = self.client.get(reverse("logs_aaa"), {"uuid": str(cliente.management_token)})
        self.assertEqual(response.context["cliente_filtrado"], cliente)

    def test_logs_aaa_campo_username_usa_estilo_filled(self):
        """Regressão: o campo Usuário deve ter md-field--filled, como os
        demais campos do formulário de filtros (senão o label fica
        desalinhado dos vizinhos em telas largas)."""
        response = self.client.get(reverse("logs_aaa"))
        self.assertContains(
            response,
            '<div class="md-field md-field--filled">\n'
            '                    <input type="text" name="username"',
        )
