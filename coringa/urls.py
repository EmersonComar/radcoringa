from django.urls import path
from coringa.views import (
    Home, Cadastro, Historico, HistoricoDetalhes,
    BillingAccounting, LogsAAA,
    Gerenciar, GerenciarEditar, GerenciarDesativar, GerenciarDetalhes,
    GerenciarRadsecCert,
)

urlpatterns = [
    path('', Home, name='home'),
    path('cadastro/', Cadastro, name='Cadastro'),
    path('historico/', Historico, name="historico"),
    path('historico/detalhes/<uuid:token>/', HistoricoDetalhes, name="historico_detalhes"),
    path('logs/', LogsAAA, name="logs_aaa"),
    path('api/billing/accounting/', BillingAccounting, name="billing_accounting"),

    # Gerenciamento por token secreto (gerado no cadastro)
    path('gerenciar/<uuid:token>/', Gerenciar, name='gerenciar'),
    path('gerenciar/<uuid:token>/editar/', GerenciarEditar, name='gerenciar_editar'),
    path('gerenciar/<uuid:token>/desativar/', GerenciarDesativar, name='gerenciar_desativar'),
    path('gerenciar/<uuid:token>/detalhes/', GerenciarDetalhes, name='gerenciar_detalhes'),
    path('gerenciar/<uuid:token>/radsec/', GerenciarRadsecCert, name='gerenciar_radsec_cert'),
]

