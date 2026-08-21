# RADCoringa - Sistema de Gestão de Autenticação Radius

Sistema web para gerenciamento de clientes e autenticação RADIUS, automatizando o cadastro de usuários e autenticação com RADIUS (RAdm).

## Documentação Completa do Projeto

A documentação técnica detalhada do projeto — abrangendo a modelagem de banco de dados (MER/DER), o histórico de sprints, a análise detalhada dos requisitos do backlog, a justificativa e inovação de engenharia (como a conversão de RADIUS para TCP para uso de proxies SOCKS5) e os detalhes de deploy na Oracle Cloud com Cloudflare — está disponível no arquivo:
*   [DOCUMENTACAO.md](DOCUMENTACAO.md)
 

##  Instalação e Execução com Docker

O projeto utiliza Docker Compose para facilitar a implantação. Siga os passos abaixo para configurar e executar o sistema:

### Pré-requisitos

- [Docker](https://www.docker.com/get-started/)
- [Git](https://git-scm.com/)
- [uv](https://github.com/astral-sh/uv)

### 1. Clonar o repositório
```bash
git clone https://github.com/EmersonComar/radcoringa.git
cd radcoringa
```

### 2. Configurar variáveis de ambiente
Crie um arquivo `.env` na raiz do projeto:
```bash
cp .env-example .env
```

Edite o arquivo `.env` com as configurações do seu ambiente.


### 3. Sincronizar dependências
```bash
uv sync
```

### 4. Subir o banco de dados
```bash
docker compose up -d mariadb
```

### 5. Executar migrações
```bash
uv run python manage.py migrate
```

### 6. Inicializar a CA e os certificados do RadSec
A autenticação RADIUS deste projeto é feita **exclusivamente via RadSec**
(RADIUS sobre TLS, RFC 6614, porta 2083/tcp — sem UDP/TCP em texto claro).
O FreeRADIUS não sobe sem esse passo, pois ele espera encontrar o
certificado do servidor em `freeradius/certs/` (bind mount, gerado aqui):
```bash
uv run python manage.py radsec_bootstrap
```
Isso gera a CA privada + o certificado do servidor (se ainda não existirem)
e emite o certificado de cliente (CN = `management_token`) de cada Provedor
já cadastrado. É idempotente — seguro rodar de novo a qualquer momento
(ex.: depois de importar clientes por fora do fluxo normal de cadastro).

**Opcional — senha na chave da CA:** defina `RADSEC_CA_KEY_PASSWORD` no
`.env` (veja `.env-example`) antes de rodar o `radsec_bootstrap` pra gerar
`freeradius/certs/ca.key` já cifrada. Se a `ca.key` já existir sem senha,
rodar o comando de novo depois de definir a variável cifra a chave existente
no lugar (não invalida `ca.pem` nem nenhum certificado já emitido). Só a
`ca.key` aceita senha — ela só é usada aqui, pelo Django, pra assinar/revogar
certificados; a `server.pem` que o FreeRADIUS lê direto nunca tem senha.

### 7. Subir o FreeRADIUS
```bash
docker compose up -d --build freeradius
```

### 8. Criar superusuário
```bash
uv run python manage.py createsuperuser
```

### 9. Executar servidor de desenvolvimento
```bash
uv run python manage.py runserver
```

### Certificado de cliente por Provedor
Cada Provedor cadastrado recebe automaticamente seu próprio certificado de
cliente RadSec (emitido/revogado nos signals do model `Cliente` — ver
`coringa/radsec.py`). O próprio Provedor baixa o pacote (CA + certificado +
chave, um único `.pem`) na página de gerenciamento dele (link enviado no
cadastro), para configurar no NAS. Desativar ou excluir o Provedor revoga o
certificado (via CRL, checada pelo FreeRADIUS a cada 300s — não é instantâneo
nessa camada, mas a autorização por certificado no `authorize` do FreeRADIUS
já rejeita imediatamente qualquer provedor com `status != 'ativo'`,
independente da CRL).
