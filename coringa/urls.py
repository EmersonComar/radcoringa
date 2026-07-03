from django.urls import path
from coringa.views import (
    Home, Cadastro, Detalhes, Historico, HistoricoDetalhes,
    BillingAccounting, LogsAAA,
    Gerenciar, GerenciarEditar, GerenciarDesativar,
)

urlpatterns = [
    path('', Home, name='home'),
    path('cadastro/', Cadastro, name='Cadastro'),
    path('detalhes/<int:pk>/', Detalhes, name="detalhes"),
    path('historico/', Historico, name="historico"),
    path('historico/detalhes/<int:pk>/', HistoricoDetalhes, name="historico_detalhes"),
    path('logs/', LogsAAA, name="logs_aaa"),
    path('api/billing/accounting/', BillingAccounting, name="billing_accounting"),

    # Gerenciamento por token secreto (gerado no cadastro)
    path('gerenciar/<uuid:token>/', Gerenciar, name='gerenciar'),
    path('gerenciar/<uuid:token>/editar/', GerenciarEditar, name='gerenciar_editar'),
    path('gerenciar/<uuid:token>/desativar/', GerenciarDesativar, name='gerenciar_desativar'),
]

