# DOCUMENTAÇÃO COMPLETA DO PROJETO: RADCoringa

Esta documentação fornece uma visão holística e detalhada sobre o **RADCoringa**, um sistema integrado de gerenciamento de provedores (ISPs) e controle de autenticação/contabilidade utilizando o protocolo **RADIUS**. O ecossistema engloba um painel de gerenciamento web baseado em **Django**, integração direta e dinâmica com o **FreeRADIUS (MariaDB)**, regras automáticas de provisionamento e um **Simulador de CPEs** desenvolvido para automatizar testes de carga e validação utilizando transporte **TCP** e proxies **SOCKS5**.

---

## 1. Concepção do Projeto

### 1.1 Definição do Projeto
O **RADCoringa** foi concebido para resolver o problema de gestão centralizada de autenticação, autorização e contabilidade (AAA) de múltiplos provedores de internet (ISPs) de forma segura e auditável. O sistema permite cadastrar ISPs, monitorar seu tempo de atividade e seus IPs de Concentradores de Acesso (CCRs / NAS). O diferencial do projeto é o controle dinâmico que sincroniza automaticamente os IPs cadastrados no banco de dados e recarrega os clientes do RADIUS em tempo de execução, garantindo que somente os concentradores cadastrados e ativos consigam trafegar no servidor RADIUS.

### 1.2 Identificação das Funcionalidades
*   **Autenticação Flexível**: Suporte nativo a múltiplos protocolos RADIUS (PAP, CHAP, MS-CHAPv2 e EAP).
*   **Gestão de Provedores (ISPs)**: Cadastro completo contendo Razão Social, data de expiração da assinatura, status do provedor e observações.
*   **Validação de IPs de CCRs**: Cada ISP pode gerenciar até 5 IPs públicos ou blocos CIDR correspondentes aos seus concentradores (CCRs). Apenas blocos a partir de `/16` (ex: `/16` a `/32`) são aceitos para evitar cadastros acidentais de sub-redes excessivamente grandes.
*   **Sincronização Dinâmica (Django $\rightarrow$ FreeRADIUS)**: Sempre que um ISP é cadastrado, alterado ou excluído (ou seus IPs de CCRs modificados), disparadores do Django (Signals) sincronizam os registros da tabela `nas` do FreeRADIUS.
*   **Reload Automatizado da Infraestrutura**: No momento em que os IPs do ISP são atualizados, o Django inicia uma thread em segundo plano que dispara um reinício do container do FreeRADIUS (ou envia um sinal de reload) para atualizar a tabela de clients autorizados em memória, sem interromper as operações críticas.
*   **Contabilização Dinâmica & Estatísticas de Pool**: Alocação dinâmica de IPs por meio de Pools do RADIUS configuradas no Django (`radippool`). O painel expõe a quantidade de IPs livres, ocupados e totais por provedor.
*   **Log de Auditoria Unificado (Logs AAA)**: Painel centralizado que une os logs de autenticação (`radpostauth`) e contabilidade (`radacct`). Permite filtros avançados por Provedor, Usuário, período de tempo, tipo de log e exportação completa para arquivo CSV delimitado por ponto e vírgula com cabeçalho UTF-8 BOM para leitura no Excel.
*   **API de Faturamento (Billing)**: Endpoint REST exposto sob autenticação segura por token (Bearer Token ou Query Param) que permite a sistemas de faturamento externos consultar logs detalhados de contabilidade (Accounting sessions start/stop/interim) filtrados por provedor, IP e data.
*   **Controle de Acesso Administrativo**: Hierarquia de permissões baseada nos grupos nativos do Django, isolando usuários comuns (privilégios reduzidos) de administradores (acesso total).
*   **Simulador de Clientes Avançado (CPE Simulator)**: Uma ferramenta Streamlit separada que emula múltiplos CPEs iniciando sessões de autenticação e contabilização (Start, Interim, Stop) concorrentes através de proxies SOCKS5 públicos e transporte RADIUS sobre TCP.

---

## 2. Modelagem do Banco de Dados

O banco de dados do RADCoringa é misto:
1.  **Tabelas Django (Gerenciadas)**: Armazenam as entidades administrativas, as regras de ISPs e os IPs permitidos de seus CCRs.
2.  **Tabelas FreeRADIUS (Não-Gerenciadas no Django / Schema RADIUS)**: Tabelas padrão do FreeRADIUS que residem na mesma base de dados. O Django possui modelos mapeados como `managed = False` para realizar leitura, escrita e associação lógica.

### 2.1 Diagrama Entidade-Relacionamento (DER)

Abaixo está a representação visual do relacionamento de todas as tabelas e entidades do sistema através de um diagrama Mermaid:

```mermaid
erDiagram
    auth_user {
        int id PK
        string username
        string password
        string email
        boolean is_superuser
        boolean is_staff
    }

    coringa_cliente {
        int id PK
        string nome "Razão Social"
        datetime data_expiracao
        string secret "Chave automática"
        string observacao
        int responsavel_cadastro_id FK
        datetime data_cadastro
        datetime data_update
        string status "ativo/inativo/expirado/desativado"
        boolean habilitar_pool
        string pool_name_input
        string pool_block
    }

    coringa_clienteip {
        int id PK
        int cliente_id FK
        string endereco_ip "IP/Rede (validação /16+)"
    }

    nas {
        int id PK
        string nasname "IP/Rede do CCR"
        string shortname "Nome Provedor"
        string type "Default: other"
        int ports
        string secret "Chave do RADIUS Client"
        string server
        string community
        string description
    }

    radcheck {
        int id PK
        string username
        string attribute
        string op
        string value
    }

    radpostauth {
        int id PK
        string username
        string pass_field "Senha enviada"
        string reply "Access-Accept/Reject"
        string nas_ip_address "IP de origem do NAS"
        datetime authdate
        string class_field
    }

    radacct {
        bigint radacctid PK
        string acctsessionid
        string acctuniqueid UK
        string username
        string nasipaddress
        string framedipaddress
        datetime acctstarttime
        datetime acctupdatetime
        datetime acctstoptime
        int acctsessiontime
        bigint acctinputoctets "Upload bytes"
        bigint acctoutputoctets "Download bytes"
        string acctterminatecause
    }

    nasreload {
        string nasipaddress PK
        datetime reloadtime
    }

    radippool {
        int id PK
        string pool_name
        string framedipaddress
        string nasipaddress
        string calledstationid
        string callingstationid
        datetime expiry_time
        string username
        string pool_key
    }

    auth_user ||--o{ coringa_cliente : "cadastra/gerencia"
    coringa_cliente ||--o{ coringa_clienteip : "possui (limite 5)"
    coringa_cliente ||--o{ radippool : "aloca IPs do bloco da pool"
    coringa_clienteip ||--o| nas : "sincroniza IP físico com nasname"
    nas ||--o{ radpostauth : "origina logs de autenticação"
    nas ||--o{ radacct : "origina sessões de contabilidade"
    nas ||--o| nasreload : "solicita recarregamento"
```

### 2.2 Entidades e Dicionário de Dados

#### A. Cliente (`coringa_cliente`)
Representa a empresa de provimento de internet cadastrada no sistema.
*   `id` (int, PK, autoincremento): Identificador único do provedor.
*   `nome` (varchar(100)): Razão social do provedor.
*   `data_expiracao` (datetime): Data e hora limite de vigência do contrato.
*   `secret` (varchar(16), unique): Secret exclusiva gerada automaticamente para o provedor autenticar suas requisições RADIUS.
*   `observacao` (text, opcional): Campo de anotações livres de até 100 caracteres.
*   `responsavel_cadastro_id` (int, FK $\rightarrow$ `auth_user`): Usuário administrador do Django que realizou o cadastro.
*   `data_cadastro` (datetime, automática): Data de criação do registro.
*   `data_update` (datetime, automática): Data da última modificação do registro.
*   `status` (varchar(10)): Opções de status (`ativo`, `expirado`, `desativado`, `inativo`).
*   `habilitar_pool` (boolean): Flag que indica se o provedor distribui IPs dinâmicos a seus CPEs via IP Pool.
*   `pool_name_input` (varchar(50), opcional): Nome para identificação da pool.
*   `pool_block` (varchar(18), opcional): Rede IPv4 em formato CIDR (ex: `192.168.100.0/24`) da pool.

#### B. ClienteIP (`coringa_clienteip`)
Armazena a lista de IPs de concentradores (CCRs) associados a um determinado provedor.
*   `id` (int, PK, autoincremento): Identificador único do IP.
*   `cliente_id` (int, FK $\rightarrow$ `coringa_cliente`): Provedor ao qual este IP pertence.
*   `endereco_ip` (varchar(18)): IP público do concentrador ou rede em formato CIDR. Possui validação para recusar blocos maiores que `/16`.

#### C. Nas (`nas`)
Tabela padrão do FreeRADIUS. O Django popula esta tabela com base nos IPs e Secrets dos clientes ativos para que o RADIUS saiba quem está autorizado a se comunicar com ele.
*   `id` (int, PK): Identificador do NAS.
*   `nasname` (varchar(128)): Endereço IP do concentrador que faz as consultas RADIUS. Sincronizado diretamente com `endereco_ip` do `ClienteIP`.
*   `shortname` (varchar(32)): Nome amigável do cliente. Sincronizado com os primeiros 32 caracteres do `nome` do `Cliente`.
*   `secret` (varchar(60)): A secret usada para autenticar a conexão RADIUS entre a CCR e o servidor. Sincronizado com `secret` do `Cliente`.
*   `description` (varchar(200)): Descrição informativa ("Cliente: Nome do Cliente").

#### D. Radpostauth (`radpostauth`)
Registra o histórico de todas as tentativas de autenticação processadas pelo FreeRADIUS.
*   `id` (int, PK): Identificador único da tentativa de login.
*   `username` (varchar(64)): Nome de usuário enviado pelo CPE.
*   `pass` (varchar(64)): Senha enviada no Access-Request (oculta ou explícita a depender do método).
*   `reply` (varchar(32)): Resposta emitida pelo servidor (`Access-Accept` ou `Access-Reject`).
*   `nas_ip_address` (varchar(45)): IP do concentrador (CCR) que encaminhou a requisição.
*   `authdate` (datetime): Data e hora da tentativa de autenticação.

#### E. Radacct (`radacct`)
Registra as sessões de contabilidade enviadas pelos concentradores.
*   `radacctid` (bigint, PK): Identificador único do registro de accounting.
*   `acctsessionid` (varchar(64)): ID da sessão gerado pelo concentrador.
*   `acctuniqueid` (varchar(32), unique): ID de sessão único gerado pelo RADIUS.
*   `username` (varchar(64)): Nome do usuário conectado.
*   `nasipaddress` (varchar(15)): IP do concentrador que originou a sessão.
*   `framedipaddress` (varchar(15)): IP concedido ao usuário final (CPE).
*   `acctstarttime` (datetime): Data de início da conexão (Start).
*   `acctupdatetime` (datetime): Data da última atualização periódica (Interim).
*   `acctstoptime` (datetime): Data de término da conexão (Stop).
*   `acctsessiontime` (int): Duração da sessão em segundos.
*   `acctinputoctets` (bigint): Total de bytes de upload.
*   `acctoutputoctets` (bigint): Total de bytes de download.
*   `acctterminatecause` (varchar(32)): Causa do término da conexão (ex: User-Request, Lost-Carrier).

#### F. Radippool (`radippool`)
Tabela auxiliar do FreeRADIUS para controle de alocação de IPs dinâmicos de pools.
*   `id` (int, PK): Identificador do registro.
*   `pool_name` (varchar(30)): Nome da pool, construída como `[NomeProvedor]_[NomePoolInput]`.
*   `framedipaddress` (varchar(15)): Endereço IP disponível para alocação.
*   `nasipaddress` (varchar(15)): IP do NAS que alocou o endereço.
*   `expiry_time` (datetime): Data de expiração da alocação de IP.
*   `username` (varchar(64)): Usuário que está utilizando o IP.

---

### 2.3 Regras de Integridade e Mecanismo de CRUD
O ecossistema Django manipula as tabelas gerenciadas de forma a garantir a consistência das tabelas do FreeRADIUS:
1.  **Validação dos IPs de CCR por Cliente**: O Django faz a checagem no formulário (`BaseIPFormSet.clean`) e na validação interna do modelo (`ClienteIP.clean`) para garantir que o limite de 5 registros seja rigidamente respeitado. O salvamento é rejeitado imediatamente com uma mensagem amigável de erro caso o limite de 5 IPs seja ultrapassado.
2.  **Sincronização Ativa via Signals**:
    *   **Cadastro/Atualização de Cliente (`sync_cliente_nas`)**: Se o status for alterado para `ativo`, o sistema cria/atualiza os registros de `Nas` para cada IP cadastrado na lista de IPs daquele cliente. Se o status for alterado para `inativo`/`desativado`/`expirado`, todos os IPs do cliente correspondente são expurgados da tabela `nas`.
    *   **Remoção de Cliente (`clean_leftover_nas_on_cliente_delete`)**: Remove todas as entradas de `Nas` e todas as entradas de `radippool` vinculadas ao cliente excluído.
    *   **Gerenciamento Dinâmico de IP (`sync_clienteip_save` e `sync_clienteip_delete`)**: Alterações individuais nos IPs ou exclusões refletem diretamente na tabela `nas`, adicionando ou removendo os registros correspondentes e acionando o reload em background.
3.  **Geração Dinâmica de IP Pool (`sync_cliente_pool`)**: Caso `habilitar_pool` esteja marcado no cliente, o Django parseia a rede cadastrada (ex: `192.168.100.0/24`) em IPs individuais de hosts (usando a lib nativa `ipaddress`) e faz o cadastro em lote (`bulk_create`) na tabela `radippool`. Se desativada ou alterada, a pool anterior correspondente é removida de imediato da tabela.

---

## 3. Historicidade das Sprints

O desenvolvimento do projeto seguiu uma metodologia ágil dividida em 5 sprints incrementais:

```mermaid
gantt
    title Histórico de Desenvolvimento do Projeto
    dateFormat  YYYY-MM-DD
    section Sprints
    Sprint 1 - Autenticação & Setup Geral        :done, des1, 2026-05-15, 2026-05-22
    Sprint 2 - Gestão de Provedores e IPs        :done, des2, 2026-05-23, 2026-05-30
    Sprint 3 - Integração RADIUS & Docker Sync   :done, des3, 2026-05-31, 2026-06-07
    Sprint 4 - Pool de IPs & API de Billing      :done, des4, 2026-06-08, 2026-06-14
    Sprint 5 - Simulador de CPEs & Ajustes       :done, des5, 2026-06-15, 2026-06-20
```

### Detalhamento das Sprints

*   **Sprint 1: Setup do Projeto e Estrutura de Autenticação (15/05/2026 a 22/05/2026)**
    *   Setup inicial do projeto Django com Docker.
    *   Configuração do banco de dados relacional MariaDB no Docker Compose.
    *   Criação das visões e formulários de autenticação administrativa.
    *   Configuração do mecanismo de bloqueio de força bruta no login administrativo (`CoringaLoginView` limitando a no máximo 5 tentativas por minuto por endereço IP via cache em memória).

*   **Sprint 2: Gestão de Provedores e IPs de Concentradores (23/05/2026 a 30/05/2026)**
    *   Criação das classes de modelo `Cliente` e `ClienteIP`.
    *   Implementação de formulários alinhados com `inlineformset_factory` para gerenciar dinamicamente múltiplos IPs.
    *   Desenvolvimento das validações de IP e rede CIDR, limitando a no máximo 5 endereços por provedor e rejeitando blocos maiores que `/16`.
    *   Construção das telas de listagem, cadastro e edição utilizando componentes responsivos e polidos com CSS moderno.

*   **Sprint 3: Integração FreeRADIUS e Sincronização Dinâmica (31/05/2026 a 07/06/2026)**
    *   Acoplamento do serviço FreeRADIUS ao docker-compose, compartilhando o banco de dados.
    *   Configuração das tabelas padrão (`nas`, `radcheck`, `radpostauth`, `radacct`, `nasreload`).
    *   Implementação de Signals no Django (`post_save`, `post_delete`) para sincronizar a tabela `nas` em tempo real sempre que ocorrem alterações no Django.
    *   Desenvolvimento do mecanismo de reload do container do FreeRADIUS disparado por thread em segundo plano para ler as atualizações de clients.

*   **Sprint 4: Pool de IPs e API de Billing (08/06/2026 a 14/06/2026)**
    *   Criação do modelo `Radippool` com carregamento automático de blocos de IPs no banco de dados.
    *   Criação das estatísticas dinâmicas de IP Pool na tela de detalhes do provedor (percentual e volumetria de IPs livres/ocupados).
    *   Desenvolvimento da view e lógica de Logs AAA unificados (Autenticação + Contabilidade) com filtros avançados e exportação de CSV customizada.
    *   Desenvolvimento do endpoint seguro `/billing/accounting/` autenticado via token de acesso para integrar sistemas externos de faturamento ao consumo dos provedores.

*   **Sprint 5: Simulador de CPEs e Ajustes Finais (15/06/2026 a 20/06/2026)**
    *   Modificação da camada de transporte do FreeRADIUS para TCP (portas 1812/1813) para suporte a proxies SOCKS5.
    *   Desenvolvimento de um simulador visual de CPEs com Streamlit, PySocks e Threads Python.
    *   Resolução de bugs na lógica de criação de CPEs (distribuição aleatória entre múltiplos proxies selecionados ao invés de resetar a quantidade).
    *   Correção de erro crítico de inicialização de UI (`StreamlitAPIException` causado por emoji inválido no `st.toast`).

---

## 4. Análise de Requisitos e Backlog

Esta seção mapeia os requisitos e regras de negócio do backlog do projeto e apresenta o status atual de implementação de cada um.

### 4.1 Requisitos Funcionais

| Código | Descrição | Status | Detalhamento da Implementação |
| :--- | :--- | :---: | :--- |
| **RF01** | Suportar os métodos de autenticação usados pelos provedores: PAP, CHAP, MS-CHAPv2 e EAP. | **Atendido** | Módulos PAP, CHAP, MS-CHAP e EAP habilitados e configurados no arquivo `/etc/freeradius/sites-enabled/default`. |
| **RF02** | Aplicar política de acesso por ISP, podendo registrar e validar: razão social, tempo de atividade (data de cadastro/ativação) e até 5 IPs públicos de CCR por ISP. | **Atendido** | Modelo `Cliente` controla razão social e data de expiração. O formulário integrado `IPFormSet` impede o cadastro de mais de 5 IPs através de validações no backend (`models.py` e `forms.py`). |
| **RF03** | Realizar contabilização individual por ISP, registrando sessões start/stop/interim e expondo dados para sistemas de billing. | **Atendido** | Sessões de accounting gravadas em tempo real na tabela `radacct`. O endpoint `/billing/accounting/` expõe os dados de consumo em formato JSON estruturado sob autenticação por token. |
| **RF04** | Manter histórico e logs AAA completos de todos os provedores que utilizaram o serviço, com busca e exportação por período e ISP. | **Atendido** | View `LogsAAA` unifica registros de `radpostauth` e `radacct`. Permite exportação em CSV com codificação UTF-8 BOM e delimitador `;`. |
| **RF05** | Gestão de usuários e grupos administrativos: provisionamento inicial com um grupo e um usuário administrador (permissões totais); permitir criação de usuários com privilégios reduzidos para tarefas específicas. | **Atendido** | Integração total com o sistema de autenticação e autorização nativo do Django (`django.contrib.auth`), permitindo criar grupos operacionais com acesso limitado ao Django Admin e às views. |

### 4.2 Requisitos Não-Funcionais

| Código | Descrição | Status | Detalhamento da Implementação |
| :--- | :--- | :---: | :--- |
| **RNF01** | Registrar auditoria sempre que um usuário cadastrar um novo provedor (quem, quando, dados cadastrados), mantendo estes logs para consultas futuras. | **Atendido** | Tabela `Cliente` salva o `responsavel_cadastro` e a data de criação `data_cadastro`. Adicionalmente, as ações são catalogadas no histórico nativo de Logs do Django Admin (`LogEntry`). |
| **RNF02** | Enviar atributos RADIUS específicos para controle de banda e plano de velocidade; suportar ao menos um plano fixo inicial (50M/50M) por configuração de atributo. | **Atendido** | Configurado no bloco de resposta pós-autenticação do FreeRADIUS (`sites-enabled/default`), que injeta o atributo de controle de banda `Mikrotik-Rate-Limit := "50M/50M"` no pacote de aceitação. |
| **RNF03** | Gerar automaticamente uma secret exclusiva para cada provedor no momento do cadastro. | **Atendido** | Função `gerar_secret` configurada como valor padrão (`default`) no campo `secret` da entidade `Cliente` em `models.py`, utilizando a biblioteca criptográfica `secrets` para gerar 16 caracteres alfanuméricos aleatórios. |
| **RNF04** | Implementar filtragem de rede via nftables para bloquear todo o tráfego nas portas UDP 1812 (RADIUS Authentication) e UDP 1813 (RADIUS Accounting), permitindo tráfego somente dos IPs de CCRs ativos cadastrados por ISP. | **Parcialmente Atendido (Adaptado)** | A regra de segurança principal foi mantida na infraestrutura de rede da VM, porém adaptada para operar sobre **TCP** (ao invés de UDP). Essa adaptação foi vital para suportar a simulação transparente via proxies SOCKS5. O controle de acesso é realizado na camada do RADIUS através do registro dinâmico no banco de dados (`nas`), onde requisições vindas de IPs não-cadastrados ou inativos são imediatamente dropadas pelo motor do FreeRADIUS. |

### 4.3 Regras de Negócio

| Código | Descrição | Status | Detalhamento da Implementação |
| :--- | :--- | :---: | :--- |
| **RN01** | Cada provedor pode registrar até 5 IPs públicos de CCR; entradas além do limite são rejeitadas por validação no momento do cadastro. | **Atendido** | O método `clean()` no modelo `ClienteIP` valida no banco se o total de IPs daquele cliente ultrapassa 5, e a mesma checagem é executada no `BaseIPFormSet` da interface web. |
| **RN02** | Somente CCRs com status "ativo" (validados) e cujos IPs estejam no cadastro são automaticamente autorizados no nftables para trafegar nas portas UDP 1812/1813; qualquer alteração de status atualiza imediatamente as regras de firewall. | **Atendido** | Implementado de maneira dinâmica. Modificações de status ativam os signals do Django, inserindo ou deletando os IPs na tabela `nas` do FreeRADIUS. Com o reload em background automático do container, apenas as CCRs de ISPs ativos são reconhecidas e autorizadas a se comunicar com o RADIUS. |
| **RN03** | Cada registro de start/stop/interim será associado ao provedor correspondente. | **Atendido** | As consultas do Django associam o IP do NAS (`nasipaddress`) aos IPs cadastrados na tabela `coringa_clienteip` para mapear de forma correta e inequívoca a qual provedor pertence a sessão de consumo. |
| **RN04** | Existe um usuário administrador inicial com permissões totais; criação de usuários com privilégios reduzidos deve seguir princípio de menor privilégio. | **Atendido** | O superusuário padrão tem poderes totais. Operadores comuns e analistas são criados com permissões restritas aos módulos de visualização e edição parcial, sem permissão para gerenciar grupos, permissões ou outros usuários. |

---

## 5. Justificativa, Criatividade e Inovação

### 5.1 Justificativa do Projeto
No cenário de telecomunicações, gerenciar servidores RADIUS para múltiplos clientes tradicionalmente exige configurações manuais em arquivos estáticos de texto (`clients.conf`) ou recargas manuais de serviços que geram quedas momentâneas de conexão (downtime). O **RADCoringa** justifica-se ao automatizar essa ponte por meio de um portal web intuitivo voltado para administradores de rede, permitindo que as equipes comerciais ou de suporte ativem, suspendam e auditem conexões de ISPs sem a necessidade de acessar o shell do sistema operacional ou editar arquivos conf complexos de infraestrutura.

### 5.2 Criatividade e Inovação: O Dilema do RADIUS UDP vs. TCP e Proxies SOCKS5
A principal inovação arquitetural e de engenharia de testes do projeto foi a **modificação da camada de transporte padrão do RADIUS de UDP para TCP** aliada ao **uso de proxies SOCKS5 públicos** para simulação de múltiplas origens IP.

#### O Problema das Simulações de IPs de Origem com UDP
Originalmente, o protocolo RADIUS trafega sobre pacotes UDP (portas 1812/1813). Para simular cenários reais onde o servidor precisasse autenticar e gerenciar acessos originados de 5 ou mais provedores geográficos distintos (cada um com seu IP de CCR público), os desenvolvedores teriam que configurar complexas regras de roteamento, VPNs reais ou contratar múltiplas instâncias de nuvem em locais diferentes.

Tentar usar proxies SOCKS5 comerciais comuns para rotear tráfego UDP é extremamente instável e comumente falha, pois a maioria dos servidores SOCKS5 públicos e comerciais não suporta de maneira adequada o comando `UDP ASSOCIATE` do protocolo SOCKS5 devido a restrições de firewall e vazamento de banda.

#### A Solução Inovadora: RFC 6613 (RADIUS sobre TCP)
Para contornar essa barreira física de testes, realizou-se o seguinte ajuste de engenharia:
1.  **Ajuste no FreeRADIUS**: Configuração do serviço para escutar conexões nas portas 1812 e 1813 utilizando o protocolo de transporte **TCP** (em total conformidade com a especificação da **RFC 6613**).
2.  **Uso de Proxies SOCKS5**: Por se tratar de conexões baseadas em TCP, tornou-se viável a utilização de proxies SOCKS5 comerciais e públicos comuns para tunelar e rotear as requisições RADIUS. Cada proxy SOCKS5 atua como a saída pública (o IP de origem da CCR simulada) para o servidor central.
3.  **Encapsulamento de Sockets em Python**: O simulador de CPEs foi desenvolvido usando a biblioteca `PySocks`, que encapsula dinamicamente a conexão de socket TCP nativa. Dessa forma, as mensagens `Access-Request`, `Accounting-Start`, `Interim` e `Stop` são transmitidas de forma transparente pelo canal do proxy SOCKS5 correspondente.
4.  **Automação Robusta**: Esta inovação permitiu simular, de dentro de um único ambiente local de desenvolvimento, centenas de roteadores virtuais (CPEs) conectando de dezenas de ASN/IPs mundiais diferentes para testar as políticas de autorização do RADCoringa sob condições idênticas de produção.

---

## 6. Bibliotecas, APIs e Recursos Inovadores

Abaixo estão listadas as principais tecnologias externas e APIs empregadas no ecossistema e sua finalidade:

*   **Django Framework (Python)**: Utilizado como núcleo da aplicação administrativa web por fornecer segurança nativa contra SQL Injection, CSRF e Cross-Site Scripting, além do sistema completo de ORM e Authentication.
*   **FreeRADIUS 3.2.6**: O motor AAA de código aberto líder de mercado. Foi integrado ao banco MariaDB e estendido com queries personalizadas para buscar as credenciais de IP e alocação de pools de forma dinâmica diretamente nas tabelas customizadas do Django.
*   **Streamlit**: Utilizado para criar a interface administrativa rica do **CPE Simulator**. Ele gerencia o estado da simulação e exibe gráficos interativos de tráfego consumido em tempo real.
*   **PySocks**: Biblioteca crucial utilizada para estender as capacidades do módulo `socket` padrão do Python, permitindo rotear o fluxo de dados RADIUS TCP através de servidores SOCKS5 transparentemente.
*   **ipaddress (Python Standard Library)**: Usada para validar a consistência sintática e semântica de IPs cadastrados no painel Django e desmembrar blocos CIDR em IPs de host válidos para popular a tabela de `radippool`.
*   **Token Authentication**: Camada de proteção na API de Billing, validando um Bearer Token configurado via variáveis de ambiente (`.env`) para impedir o vazamento ou escaneamento não autorizado de sessões ativas de clientes.
*   **Threading em Python**: Utilizado para realizar operações assíncronas em duas frentes:
    1.  No painel Django, ao disparar uma thread daemon encarregada de executar o restart do container FreeRADIUS em background para evitar travamentos de tela (gargalos de I/O) para o administrador do sistema.
    2.  No simulador Streamlit, onde cada CPE simulado é executado sob sua própria thread (`CPESession(threading.Thread)`), permitindo simular centanas de conexões em paralelo.

---

## 7. Arquitetura e Processo de Deploy

O deploy do ecossistema RADCoringa foi desenhado para aliar economia de custos (utilizando o nível gratuito de nuvem) a altos padrões de segurança de borda.

```
                  ┌──────────────────────┐
                  │   Internet Public    │
                  └──────────┬───────────┘
                             │
              ┌──────────────┴──────────────┐
              │      Cloudflare Proxy       │
              │       (Nuvem Laranja)       │
              └──────────────┬──────────────┘
                             │ (Somente HTTPS - Porta 443)
                             ▼
              ┌─────────────────────────────┐
              │      Oracle VM Instance     │
              │  (Firewall permite 443 do  │
              │   CF e bloqueia o restante) │
              └──────────────┬──────────────┘
                             │
                             ▼
              ┌─────────────────────────────┐
              │     Django Admin Panel      │
              │       (Porta local)         │
              └─────────────────────────────┘

       ───────────────────────────────────────────────
       Fluxo do RADIUS (Contorna a Cloudflare):

       ┌─────────────────────────────┐
       │   CPE Simulator / CCRs IPs  │
       └──────────────┬──────────────┘
                      │
                      │ (Portas 1812/1813 TCP)
                      ▼ (Direto via IP Público da VM)
       ┌─────────────────────────────┐
       │     FreeRADIUS Service      │
       └─────────────────────────────┘
```

### 7.1 Infraestrutura de Servidores (Oracle Cloud)
*   **Provedor de Cloud**: Utilizou-se uma **Máquina Virtual (VM) gratuita** da **Oracle Cloud Infrastructure (OCI)** com sistema operacional Linux.
*   **Gerenciamento de DNS e Borda**: O domínio do sistema está sob a gestão da **Cloudflare**. A zona de DNS possui o proxy ativo (indicado pela **nuvem laranja** da Cloudflare).

### 7.2 Fluxo de Requisições Web (HTTP/HTTPS)
1.  Todo o acesso ao painel administrativo web do RADCoringa ocorre sob criptografia ponta a ponta (HTTPS).
2.  A requisição web do cliente atinge primeiro a borda da Cloudflare.
3.  A Cloudflare processa a requisição, aplica regras de WAF (Web Application Firewall), oculta o IP de destino real da VM e encaminha a requisição para a VM da Oracle na porta **443**.
4.  **Regra de Segurança Estrita**: A VM da Oracle Cloud e seu firewall interno estão configurados com regras estritas que **aceitam requisições na porta 443 apenas se originadas do bloco de IPs oficiais da Cloudflare**. Qualquer tentativa de acesso HTTP/HTTPS direto ao IP público da VM é sumariamente dropada.

### 7.3 Fluxo de Integração RADIUS (Portas 1812 e 1813)
*   O tráfego de autenticação e contabilização do RADIUS (portas **1812 TCP** e **1813 TCP**) não pode passar pela nuvem laranja da Cloudflare, uma vez que a versão padrão da Cloudflare somente realiza proxy de tráfego web convencional (HTTP/HTTPS nas portas homologadas), rejeitando conexões TCP cruas.
*   Portanto, a comunicação das CCRs e os testes automatizados do Simulador de CPEs conectam-se **diretamente ao IP público da VM da Oracle Cloud** nas portas 1812 e 1813 TCP.
*   A segurança dessas portas abertas ao público é mitigada de duas formas:
    1.  **Transporte TCP**: Permite ao FreeRADIUS descartar conexões TCP malformadas logo na pilha do sistema operacional.
    2.  **Sincronização Dinâmica do NAS**: O FreeRADIUS dropa silenciosamente qualquer pacote TCP RADIUS cuja origem não esteja ativamente cadastrada com uma chave secreta correspondente na tabela `nas`.
