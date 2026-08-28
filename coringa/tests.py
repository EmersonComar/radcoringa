"""
Suite de testes automatizados — RADCoringa
==========================================
Cobertura:
  - Models: Cliente (criação, expiração automática, management_token, validações)
  - Forms: ClienteForm (validação de data) e IPFormSet (limite de 5 IPs)
  - Views públicas: Home, Detalhes, Historico, LogsAAA
  - Views protegidas: Gerenciar, GerenciarEditar, GerenciarDesativar (token UUID)
  - Segurança: rate limiting, token inválido, desativar via GET bloqueado
  - API: BillingAccounting (token Bearer)
  - Templates: sistema visual atual (classes ui-*, label estático) e
    controles do formset dinâmico de IPs (botão "Inserir mais" / remover)
    em cadastro.html
  - RadSec: CA/certificados (coringa/radsec.py), emissão/revogação
    automática por Cliente (signals) e download do pacote de certificado
  - Validação de IP/bloco duplicado: redes_se_sobrepoem(), ClienteIP.clean()
    e BaseIPFormSet.clean() bloqueando cadastro/edição com IP já em uso por
    outro provedor ativo
"""

import shutil
import tempfile
import uuid
from datetime import timedelta
from unittest.mock import patch

from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from coringa import radsec
from coringa.models import Cliente, ClienteIP

# ──────────────────────────────────────────────────────────────
# Setup/teardown do módulo — RadSec
# ──────────────────────────────────────────────────────────────

_radsec_tmp_dir = None
_radsec_override = None


def setUpModule():
    global _radsec_tmp_dir, _radsec_override
    _radsec_tmp_dir = tempfile.mkdtemp(prefix="radcoringa_radsec_tests_")
    _radsec_override = override_settings(RADSEC_CERTS_DIR=_radsec_tmp_dir)
    _radsec_override.enable()
    radsec.bootstrap_ca_and_server(server_ip="127.0.0.1")


def tearDownModule():
    _radsec_override.disable()
    shutil.rmtree(_radsec_tmp_dir, ignore_errors=True)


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
            "data_expiracao": (local_now + timedelta(days=5)).strftime("%Y-%m-%dT%H:%M"),
            "observacao": "",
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
        data = self._base_data(data_expiracao=(local_now - timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M"))
        form = ClienteForm(data=data)
        self.assertFalse(form.is_valid(), "Formulário aceitou incorretamente data no passado.")
        self.assertIn("data_expiracao", form.errors)

    def test_data_expiracao_acima_de_30_dias_invalida(self):
        from coringa.forms import ClienteForm

        local_now = timezone.localtime(timezone.now())
        data = self._base_data(data_expiracao=(local_now + timedelta(days=31)).strftime("%Y-%m-%dT%H:%M"))
        form = ClienteForm(data=data)
        self.assertFalse(form.is_valid())
        self.assertIn("data_expiracao", form.errors)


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

    def test_formset_bloqueia_ip_ja_usado_por_outro_provedor_ativo(self):
        outro = make_cliente(nome="Outro Provedor")
        make_ip(outro, "192.168.50.0/24")
        from coringa.forms import IPFormSet

        formset = IPFormSet(data=self._formset_data(["192.168.50.0/24"]))
        self.assertFalse(formset.is_valid())

    def test_formset_bloqueia_sobreposicao_cidr_com_outro_provedor(self):
        outro = make_cliente(nome="Outro Provedor")
        make_ip(outro, "192.168.50.0/24")
        from coringa.forms import IPFormSet

        formset = IPFormSet(data=self._formset_data(["192.168.50.16/28"]))
        self.assertFalse(formset.is_valid())

    def test_formset_bloqueia_duas_linhas_sobrepostas_no_mesmo_envio(self):
        from coringa.forms import IPFormSet

        formset = IPFormSet(data=self._formset_data(["192.168.60.0/24", "192.168.60.16/28"]))
        self.assertFalse(formset.is_valid())

    def test_formset_permite_ips_sem_conflito(self):
        outro = make_cliente(nome="Outro Provedor")
        make_ip(outro, "192.168.50.0/24")
        from coringa.forms import IPFormSet

        formset = IPFormSet(data=self._formset_data(["10.0.0.0/24"]))
        self.assertTrue(formset.is_valid(), formset.errors)

    def test_formset_permite_reaproveitar_ip_de_provedor_inativo(self):
        outro = make_cliente(nome="Outro Provedor", status="inativo")
        make_ip(outro, "192.168.50.0/24")
        from coringa.forms import IPFormSet

        formset = IPFormSet(data=self._formset_data(["192.168.50.0/24"]))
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


class RedesSeSobrepoemTest(TestCase):
    """Testa redes_se_sobrepoem() isoladamente."""

    def test_ips_identicos_se_sobrepoem(self):
        from coringa.models import redes_se_sobrepoem

        self.assertTrue(redes_se_sobrepoem("192.168.1.0/24", "192.168.1.0/24"))

    def test_ips_diferentes_nao_se_sobrepoem(self):
        from coringa.models import redes_se_sobrepoem

        self.assertFalse(redes_se_sobrepoem("192.168.1.0/24", "192.168.2.0/24"))

    def test_bloco_28_contido_em_bloco_24_se_sobrepoe(self):
        from coringa.models import redes_se_sobrepoem

        self.assertTrue(redes_se_sobrepoem("192.168.1.16/28", "192.168.1.0/24"))

    def test_bloco_28_contido_em_bloco_24_se_sobrepoe_ordem_inversa(self):
        from coringa.models import redes_se_sobrepoem

        self.assertTrue(redes_se_sobrepoem("192.168.1.0/24", "192.168.1.16/28"))

    def test_blocos_24_vizinhos_nao_se_sobrepoem(self):
        from coringa.models import redes_se_sobrepoem

        self.assertFalse(redes_se_sobrepoem("192.168.1.0/24", "192.168.2.0/24"))

    def test_valor_invalido_retorna_false_sem_lancar_excecao(self):
        from coringa.models import redes_se_sobrepoem

        self.assertFalse(redes_se_sobrepoem("nao_e_um_ip", "192.168.1.0/24"))


class ClienteIPSobreposicaoTest(TestCase):
    """Regressão do bug relatado: dois provedores cadastrando o mesmo IP (ou
    bloco sobreposto) de concentrador acabavam compartilhando o mesmo
    NAS/secret RADIUS entre si."""

    def test_bloqueia_ip_identico_de_outro_provedor_ativo(self):
        from django.core.exceptions import ValidationError

        c1 = make_cliente(nome="Provedor A")
        make_ip(c1, "192.168.1.0/24")
        c2 = make_cliente(nome="Provedor B")
        with self.assertRaises(ValidationError):
            make_ip(c2, "192.168.1.0/24")

    def test_bloqueia_bloco_28_sobreposto_a_24_de_outro_provedor(self):
        from django.core.exceptions import ValidationError

        c1 = make_cliente(nome="Provedor A")
        make_ip(c1, "192.168.1.0/24")
        c2 = make_cliente(nome="Provedor B")
        with self.assertRaises(ValidationError):
            make_ip(c2, "192.168.1.16/28")

    def test_bloqueia_bloco_24_sobreposto_a_28_de_outro_provedor_ordem_inversa(self):
        from django.core.exceptions import ValidationError

        c1 = make_cliente(nome="Provedor A")
        make_ip(c1, "192.168.1.16/28")
        c2 = make_cliente(nome="Provedor B")
        with self.assertRaises(ValidationError):
            make_ip(c2, "192.168.1.0/24")

    def test_permite_ip_sem_conflito(self):
        c1 = make_cliente(nome="Provedor A")
        make_ip(c1, "192.168.1.0/24")
        c2 = make_cliente(nome="Provedor B")
        make_ip(c2, "10.0.0.0/24")
        self.assertEqual(c2.Lista_ips.count(), 1)

    def test_bloqueia_repeticao_para_o_mesmo_provedor(self):
        from django.core.exceptions import ValidationError

        c1 = make_cliente(nome="Provedor A")
        make_ip(c1, "192.168.1.0/24")
        with self.assertRaises(ValidationError):
            make_ip(c1, "192.168.1.0/24")

    def test_nao_se_autobloqueia_ao_resalvar_sem_mudar_o_ip(self):
        c1 = make_cliente(nome="Provedor A")
        ip = make_ip(c1, "192.168.1.0/24")
        ip.save()  # não deve levantar — exclui o próprio pk da checagem

    def test_libera_ip_quando_dono_original_esta_inativo(self):
        c1 = make_cliente(nome="Provedor A", status="inativo")
        make_ip(c1, "192.168.1.0/24")
        c2 = make_cliente(nome="Provedor B")
        make_ip(c2, "192.168.1.0/24")  # não deve levantar
        self.assertEqual(c2.Lista_ips.count(), 1)

    def test_libera_ip_quando_dono_original_esta_expirado(self):
        c1 = make_cliente(nome="Provedor A", status="expirado", dias=-1)
        make_ip(c1, "192.168.1.0/24")
        c2 = make_cliente(nome="Provedor B")
        make_ip(c2, "192.168.1.0/24")  # não deve levantar
        self.assertEqual(c2.Lista_ips.count(), 1)

    def test_continua_bloqueando_quando_dono_original_esta_ativo(self):
        from django.core.exceptions import ValidationError

        c1 = make_cliente(nome="Provedor A", status="ativo")
        make_ip(c1, "192.168.1.0/24")
        c2 = make_cliente(nome="Provedor B")
        with self.assertRaises(ValidationError):
            make_ip(c2, "192.168.1.0/24")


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

    def test_cadastro_template_campo_razao_social_tem_label_antes_do_input(self):
        """Regressão: no sistema visual atual (label estático, não flutuante,
        estilo HIG), o label do campo Razão Social deve vir ANTES do input
        no HTML — ao contrário do antigo estilo Material "filled"."""
        response = self.client.get(reverse("Cadastro"))
        content = response.content.decode()
        label_idx = content.find('for="id_nome"')
        input_idx = content.find('name="nome"')
        self.assertNotEqual(label_idx, -1, 'Não encontrou o label do campo nome (for="id_nome").')
        self.assertNotEqual(input_idx, -1, "Não encontrou o input do campo nome.")
        self.assertLess(label_idx, input_idx, "O label deveria vir antes do input no layout atual.")

    def test_cadastro_template_contem_controles_de_ip_dinamico(self):
        """Regressão: o botão "Inserir mais" e o botão de remover de cada
        linha do formset de IPs devem estar presentes no HTML."""
        response = self.client.get(reverse("Cadastro"))
        self.assertContains(response, 'id="add-ip-btn"')
        self.assertContains(response, 'class="ui-icon-button ip-form-remove"')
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
        self.assertEqual(set(cliente.Lista_ips.values_list("endereco_ip", flat=True)), set(ips))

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

    def test_cadastro_com_ip_ja_usado_por_outro_provedor_nao_salva(self):
        """POST de cadastro com IP já em uso por outro provedor ativo não deve criar o Cliente."""
        make_cliente(nome="Provedor Existente")
        make_ip(Cliente.objects.get(nome="Provedor Existente"), "192.168.77.0/24")
        response = self._post_cadastro(nome="Provedor Novo", ips=["192.168.77.0/24"])
        self.assertEqual(response.status_code, 200)
        self.assertEqual(Cliente.objects.count(), 1)  # só o "Provedor Existente"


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

    def test_gerenciar_editar_bloqueia_ip_ja_usado_por_outro_provedor_ativo(self):
        """Editar um cadastro para um IP já em uso por outro provedor ativo deve ser bloqueado."""
        outro = make_cliente(nome="Outro Provedor")
        make_ip(outro, "192.168.88.0/24")

        ip_existente = self.cliente.Lista_ips.first()
        local_now = timezone.localtime(timezone.now())
        expiracao = (local_now + timedelta(days=10)).strftime("%Y-%m-%dT%H:%M")
        data = {
            "nome": self.cliente.nome,
            "data_expiracao": expiracao,
            "observacao": "",
            "Lista_ips-TOTAL_FORMS": "1",
            "Lista_ips-INITIAL_FORMS": "1",
            "Lista_ips-MIN_NUM_FORMS": "0",
            "Lista_ips-MAX_NUM_FORMS": "5",
            "Lista_ips-0-id": ip_existente.pk,
            "Lista_ips-0-cliente": self.cliente.pk,
            "Lista_ips-0-endereco_ip": "192.168.88.0/24",
        }
        response = self.client.post(self.url_editar, data)
        self.assertEqual(response.status_code, 200)  # form re-renderizado com erro
        ip_existente.refresh_from_db()
        self.assertEqual(ip_existente.endereco_ip, "192.168.100.0/24")  # não foi alterado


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
        response = self.client.get(self.url, HTTP_AUTHORIZATION="Bearer token-secreto-teste")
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
        Cliente.objects.filter(pk=c.pk).update(data_expiracao=timezone.now() - timedelta(hours=1))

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

    def test_logs_aaa_campo_username_tem_label_antes_do_input(self):
        """Regressão: no sistema visual atual (label estático, estilo HIG),
        o label do campo Usuário deve vir ANTES do input no HTML."""
        response = self.client.get(reverse("logs_aaa"))
        content = response.content.decode()
        label_idx = content.find('for="username"')
        input_idx = content.find('name="username"')
        self.assertNotEqual(label_idx, -1, 'Não encontrou o label do campo username (for="username").')
        self.assertNotEqual(input_idx, -1, "Não encontrou o input do campo username.")
        self.assertLess(label_idx, input_idx, "O label deveria vir antes do input no layout atual.")


# ──────────────────────────────────────────────────────────────
# 10. TESTES DE RADSEC (CA privada, certificados por cliente)
# ──────────────────────────────────────────────────────────────


class RadSecHelperTest(TestCase):
    """Testa coringa/radsec.py isoladamente (CA já vem pronta de setUpModule)."""

    def test_ca_e_servidor_prontos_apos_bootstrap(self):
        self.assertTrue(radsec.ca_and_server_ready())

    def test_bootstrap_e_idempotente(self):
        """Rodar o bootstrap de novo não deve gerar uma CA/servidor novos."""
        ca_antes = (radsec._certs_dir() / "ca.pem").read_bytes()
        criou_algo = radsec.bootstrap_ca_and_server()
        self.assertFalse(criou_algo)
        self.assertEqual((radsec._certs_dir() / "ca.pem").read_bytes(), ca_antes)

    def test_server_pem_contem_chave_e_certificado(self):
        """server.pem precisa ter chave + certificado juntos (convenção que
        o próprio FreeRADIUS usa em mods-available/eap e sites-available/tls)."""
        conteudo = (radsec._certs_dir() / "server.pem").read_text()
        self.assertIn("BEGIN RSA PRIVATE KEY", conteudo)
        self.assertIn("BEGIN CERTIFICATE", conteudo)

    def test_issue_client_cert_cria_arquivos(self):
        cn = str(uuid.uuid4())
        self.assertFalse(radsec.client_cert_exists(cn))
        radsec.issue_client_cert(cn)
        self.assertTrue(radsec.client_cert_exists(cn))

    def test_issue_client_cert_e_idempotente(self):
        cn = str(uuid.uuid4())
        radsec.issue_client_cert(cn)
        crt_antes = radsec._client_paths(cn)[1].read_bytes()
        radsec.issue_client_cert(cn)  # não deve reemitir
        self.assertEqual(radsec._client_paths(cn)[1].read_bytes(), crt_antes)

    def test_revoke_client_cert_remove_arquivos(self):
        cn = str(uuid.uuid4())
        radsec.issue_client_cert(cn)
        radsec.revoke_client_cert(cn)
        self.assertFalse(radsec.client_cert_exists(cn))

    def test_revoke_client_cert_atualiza_crl(self):
        cn = str(uuid.uuid4())
        radsec.issue_client_cert(cn)
        crl_antes = (radsec._certs_dir() / "ca.crl").read_bytes()
        radsec.revoke_client_cert(cn)
        crl_depois = (radsec._certs_dir() / "ca.crl").read_bytes()
        self.assertNotEqual(crl_antes, crl_depois)

    def test_revoke_sem_certificado_nao_levanta_erro(self):
        """Revogar um CN que nunca teve certificado não deve quebrar (ex.:
        deletar um Cliente cujo certificado nunca chegou a ser emitido)."""
        try:
            radsec.revoke_client_cert(str(uuid.uuid4()))
        except radsec.RadSecError:
            self.fail("revoke_client_cert() levantou erro para CN inexistente")

    def test_client_bundle_text_contem_ca_cert_e_chave(self):
        cn = str(uuid.uuid4())
        radsec.issue_client_cert(cn)
        bundle = radsec.client_bundle_text(cn)
        self.assertIn("RADCoringa RadSec Root CA", bundle)
        self.assertEqual(bundle.count("BEGIN CERTIFICATE"), 2)  # CA + cliente
        self.assertIn("BEGIN RSA PRIVATE KEY", bundle)

    def test_issue_sem_ca_levanta_radsec_error(self):
        """Sem CA inicializada, issue_client_cert deve falhar com um erro
        claro em vez de um traceback genérico de subprocess."""
        tmp = tempfile.mkdtemp(prefix="radcoringa_radsec_sem_ca_")
        try:
            with override_settings(RADSEC_CERTS_DIR=tmp), self.assertRaises(radsec.RadSecError):
                radsec.issue_client_cert(str(uuid.uuid4()))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


class RadSecCaKeyPasswordTest(TestCase):
    """Testa a senha opcional da ca.key (RADSEC_CA_KEY_PASSWORD) — só ela
    aceita senha, nunca a server.pem (ver docstring de coringa/radsec.py)."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="radcoringa_radsec_senha_")
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)

    def test_bootstrap_sem_senha_gera_ca_key_sem_senha(self):
        """Comportamento padrão inalterado: sem RADSEC_CA_KEY_PASSWORD, a
        ca.key continua sem senha, como sempre foi."""
        with override_settings(RADSEC_CERTS_DIR=self.tmp, RADSEC_CA_KEY_PASSWORD=""):
            radsec.bootstrap_ca_and_server()
            self.assertFalse(radsec._ca_key_is_encrypted())

    def test_bootstrap_com_senha_gera_ca_key_cifrada(self):
        with override_settings(RADSEC_CERTS_DIR=self.tmp, RADSEC_CA_KEY_PASSWORD="uma-senha-forte"):
            radsec.bootstrap_ca_and_server()
            self.assertTrue(radsec._ca_key_is_encrypted())

    def test_server_pem_nunca_tem_senha_mesmo_com_ca_key_cifrada(self):
        """A regra mais importante: cifrar a ca.key não deve tocar a
        server.pem — ela é lida direto pelo FreeRADIUS e não pode exigir
        senha (é a classe de bug que já causou dor de cabeça)."""
        with override_settings(RADSEC_CERTS_DIR=self.tmp, RADSEC_CA_KEY_PASSWORD="uma-senha-forte"):
            radsec.bootstrap_ca_and_server()
            server_pem = (radsec._certs_dir() / "server.pem").read_text()
            self.assertNotIn("ENCRYPTED", server_pem)

    def test_emitir_e_revogar_certificado_de_cliente_com_ca_cifrada(self):
        """A senha não pode impedir o fluxo normal de emissão/revogação —
        só precisa ser fornecida certinho pro openssl em cada chamada."""
        with override_settings(RADSEC_CERTS_DIR=self.tmp, RADSEC_CA_KEY_PASSWORD="uma-senha-forte"):
            radsec.bootstrap_ca_and_server()
            cn = str(uuid.uuid4())
            radsec.issue_client_cert(cn)
            self.assertTrue(radsec.client_cert_exists(cn))
            radsec.revoke_client_cert(cn)
            self.assertFalse(radsec.client_cert_exists(cn))

    def test_migracao_de_ca_key_existente_sem_senha(self):
        """Uma ca.key sem senha (o padrão antes desta feature) deve ser
        cifrada em cima, sem invalidar o ca.pem nem exigir recriar tudo."""
        with override_settings(RADSEC_CERTS_DIR=self.tmp, RADSEC_CA_KEY_PASSWORD=""):
            radsec.bootstrap_ca_and_server()
            self.assertFalse(radsec._ca_key_is_encrypted())
            ca_pem_antes = (radsec._certs_dir() / "ca.pem").read_bytes()

        with override_settings(RADSEC_CERTS_DIR=self.tmp, RADSEC_CA_KEY_PASSWORD="senha-nova"):
            radsec.bootstrap_ca_and_server()
            self.assertTrue(radsec._ca_key_is_encrypted())
            # ca.pem não muda — é a mesma chave, só protegida agora.
            self.assertEqual((radsec._certs_dir() / "ca.pem").read_bytes(), ca_pem_antes)
            # e a CA migrada continua funcionando pra emitir certificados.
            cn = str(uuid.uuid4())
            radsec.issue_client_cert(cn)
            self.assertTrue(radsec.client_cert_exists(cn))

    def test_senha_errada_falha_ao_assinar(self):
        """Se a senha configurada não bate com a que cifrou a ca.key, as
        operações da CA devem falhar (RadSecError), não silenciosamente
        usar uma chave errada ou travar esperando entrada interativa."""
        with override_settings(RADSEC_CERTS_DIR=self.tmp, RADSEC_CA_KEY_PASSWORD="senha-certa"):
            radsec.bootstrap_ca_and_server()

        with (
            override_settings(RADSEC_CERTS_DIR=self.tmp, RADSEC_CA_KEY_PASSWORD="senha-errada"),
            self.assertRaises(radsec.RadSecError),
        ):
            radsec.issue_client_cert(str(uuid.uuid4()))


class ClienteRadsecSignalTest(TestCase):
    """Testa a emissão/revogação automática de certificado via signals do Cliente."""

    def test_criar_cliente_ativo_emite_certificado(self):
        cliente = make_cliente(status="ativo")
        self.assertTrue(radsec.client_cert_exists(str(cliente.management_token)))

    def test_criar_cliente_inativo_nao_emite_certificado(self):
        cliente = make_cliente(status="inativo")
        self.assertFalse(radsec.client_cert_exists(str(cliente.management_token)))

    def test_desativar_cliente_revoga_certificado(self):
        cliente = make_cliente(status="ativo")
        cn = str(cliente.management_token)
        self.assertTrue(radsec.client_cert_exists(cn))
        cliente.status = "inativo"
        cliente.save()
        self.assertFalse(radsec.client_cert_exists(cn))

    def test_reativar_cliente_reemite_certificado(self):
        cliente = make_cliente(status="inativo")
        cn = str(cliente.management_token)
        self.assertFalse(radsec.client_cert_exists(cn))
        cliente.status = "ativo"
        cliente.save()
        self.assertTrue(radsec.client_cert_exists(cn))

    def test_deletar_cliente_revoga_certificado(self):
        cliente = make_cliente(status="ativo")
        cn = str(cliente.management_token)
        self.assertTrue(radsec.client_cert_exists(cn))
        cliente.delete()
        self.assertFalse(radsec.client_cert_exists(cn))


class GerenciarRadsecCertViewTest(TestCase):
    """Testa a view de download do pacote de certificado RadSec."""

    def setUp(self):
        self.cliente = make_cliente(status="ativo")
        self.url = reverse("gerenciar_radsec_cert", kwargs={"token": self.cliente.management_token})

    def test_download_retorna_bundle_pem(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "application/x-pem-file")
        conteudo = response.content.decode()
        self.assertIn(str(self.cliente.management_token), conteudo)
        self.assertIn("BEGIN RSA PRIVATE KEY", conteudo)
        self.assertEqual(conteudo.count("BEGIN CERTIFICATE"), 2)

    def test_download_token_invalido_404(self):
        url = reverse("gerenciar_radsec_cert", kwargs={"token": uuid.uuid4()})
        response = self.client.get(url)
        self.assertEqual(response.status_code, 404)

    def test_download_cliente_inativo_sem_certificado_retorna_503(self):
        self.cliente.status = "inativo"
        self.cliente.save()
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 503)

    def test_gerenciar_exibe_botao_de_download_para_cliente_ativo(self):
        response = self.client.get(reverse("gerenciar", kwargs={"token": self.cliente.management_token}))
        self.assertContains(response, reverse("gerenciar_radsec_cert", kwargs={"token": self.cliente.management_token}))
