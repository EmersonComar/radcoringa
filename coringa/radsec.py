"""RadSec (RADIUS sobre TLS, RFC 6614) — CA privada e certificados.

O FreeRADIUS não precisa (e não deve) ter acesso à chave privada da CA: ele
só lê `ca.pem`/`server.pem`/`ca.crl` (via bind mount, ver docker-compose.yml).
`server.pem` é chave + certificado do servidor num único arquivo — a mesma
convenção que o próprio FreeRADIUS usa em mods-available/eap e no
sites-available/tls de referência (private_key_file e certificate_file
apontando para o mesmo arquivo). Toda a emissão/revogação de certificado
roda aqui, no Django, direto no host, chamando o binário `openssl` com
`cwd` apontando para `settings.RADSEC_CERTS_DIR`.

O `openssl-ca.cnf` é escrito a partir de `_CNF_CONTENT` (embutido neste
módulo) se ainda não existir em RADSEC_CERTS_DIR — NÃO depende de nenhum
arquivo versionado no repo sobreviver até o deploy. `freeradius/certs/`
inteiro é gitignored (nunca versionar chave privada), então uma implantação
nova sempre parte de um diretório vazio — `bootstrap_ca_and_server()`
precisa se virar sozinho a partir do zero, o que é exatamente o que
`manage.py radsec_bootstrap` espera dele.

Cada Cliente cadastrado recebe seu próprio certificado (CN = seu
management_token) — é assim que `sites-enabled/default` identifica qual
provedor está conectando em cada sessão TLS (ver `TLS-Client-Cert-Common-
Name` no `authorize`). Nunca reaproveite CN entre clientes.
"""

import contextlib
import os
import subprocess
from pathlib import Path

from django.conf import settings

CNF_NAME = "openssl-ca.cnf"
_WORLD_READABLE = ("ca.pem", "server.pem", "ca.crl")

# Nome da env var que carrega a senha da ca.key (settings.RADSEC_CA_KEY_PASSWORD,
# lida do .env). Só a CA é protegida por senha — nunca a server.pem, que o
# próprio FreeRADIUS lê direto (ver docstring do módulo).
_CA_KEY_PASSWORD_ENV = "RADSEC_CA_KEY_PASSWORD"

# Config da CA usada tanto pelo bootstrap (CA + certificado do servidor)
# quanto pela emissão/revogação de certificado de cliente. `dir = .` — só
# funciona porque `_run()` sempre invoca o openssl com cwd = certs dir.
_CNF_CONTENT = """\
[ ca ]
default_ca = CA_default

[ CA_default ]
dir              = .
certs            = $dir
new_certs_dir    = $dir/newcerts
database         = $dir/index.txt
serial           = $dir/serial
crlnumber        = $dir/crlnumber
crl              = $dir/ca.crl
private_key      = $dir/ca.key
certificate      = $dir/ca.pem
default_md       = sha256
default_days     = 1825
default_crl_days = 365
policy           = policy_loose
copy_extensions  = none
unique_subject   = no
email_in_dn      = no

[ policy_loose ]
countryName            = optional
stateOrProvinceName    = optional
organizationName       = optional
organizationalUnitName = optional
commonName             = supplied
emailAddress           = optional

[ req ]
default_bits       = 4096
default_md          = sha256
distinguished_name  = req_distinguished_name
x509_extensions     = v3_ca
string_mask         = utf8only
prompt              = no

[ req_distinguished_name ]
O  = RADCoringa
OU = RadSec CA
CN = RADCoringa RadSec Root CA

# Extensões da própria CA (autoassinada no bootstrap).
[ v3_ca ]
basicConstraints       = critical, CA:true
keyUsage                = critical, digitalSignature, cRLSign, keyCertSign
subjectKeyIdentifier    = hash

# Extensões do certificado do servidor FreeRADIUS (assinado pela CA acima).
[ server_ext ]
basicConstraints        = CA:FALSE
keyUsage                = digitalSignature, keyEncipherment
extendedKeyUsage         = serverAuth
subjectKeyIdentifier    = hash
authorityKeyIdentifier  = keyid,issuer:always

# Extensões dos certificados de cliente (um por Provedor/NAS), CN = UUID do
# management_token do Cliente — é assim que o FreeRADIUS identifica qual
# provedor está conectando (ver `authorize` em sites-enabled/default).
[ client_ext ]
basicConstraints        = CA:FALSE
keyUsage                = digitalSignature, keyEncipherment
extendedKeyUsage         = clientAuth
subjectKeyIdentifier    = hash
authorityKeyIdentifier  = keyid,issuer:always
"""


class RadSecError(RuntimeError):
    """Erro ao gerar/assinar/revogar um certificado do RadSec."""


def _certs_dir() -> Path:
    d = Path(settings.RADSEC_CERTS_DIR)
    d.mkdir(parents=True, exist_ok=True)
    cnf = d / CNF_NAME
    if not cnf.exists():
        cnf.write_text(_CNF_CONTENT)
    return d


def _clients_dir() -> Path:
    d = _certs_dir() / "clients"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _ca_key_password():
    """Senha da ca.key (settings.RADSEC_CA_KEY_PASSWORD), ou None se não
    configurada — nesse caso a ca.key fica sem senha, como sempre foi."""
    return getattr(settings, "RADSEC_CA_KEY_PASSWORD", "") or None


def _passin_args():
    """Args pra apontar o openssl pra senha da ca.key, se configurada.
    Sempre via variável de ambiente — nunca no argv, que fica visível pra
    qualquer um rodando `ps aux` na mesma máquina."""
    return ["-passin", f"env:{_CA_KEY_PASSWORD_ENV}"] if _ca_key_password() else []


def _ca_key_is_encrypted() -> bool:
    ca_key = _certs_dir() / "ca.key"
    return ca_key.exists() and "ENCRYPTED" in ca_key.read_text()


def _run(args):
    """Executa openssl com cwd = certs dir. Levanta RadSecError com o
    stderr real do openssl em caso de falha (mais útil que o traceback
    genérico do CalledProcessError).

    A senha da ca.key (se configurada) vai pro ambiente do subprocesso a
    partir de `settings.RADSEC_CA_KEY_PASSWORD` — não do `os.environ`
    ambiente — pra funcionar certinho com `override_settings` nos testes."""
    env = os.environ.copy()
    password = _ca_key_password()
    if password:
        env[_CA_KEY_PASSWORD_ENV] = password
    result = subprocess.run(
        args,
        cwd=_certs_dir(),
        capture_output=True,
        text=True,
        env=env,
    )
    if result.returncode != 0:
        raise RadSecError(f"Falha ao executar {' '.join(args)}: {result.stderr.strip()}")
    return result


def _genrsa(out_name: str, bits: int):
    """Gera uma chave RSA em formato PKCS1 tradicional (`BEGIN RSA PRIVATE
    KEY`). OpenSSL 3.x, por padrão, gera `genrsa` em PKCS8 (`BEGIN PRIVATE
    KEY`) — o rlm_eap_tls do FreeRADIUS 3.2 não lê esse formato (falha com
    um erro enganoso de "senha", já que ele tenta reinterpretar a chave como
    se estivesse cifrada). `-traditional` força o formato antigo de volta.

    Usada para server.key/client keys — nunca cifradas (ver _generate_ca_key
    para a única chave que pode ter senha, a da CA)."""
    _run(["openssl", "genrsa", "-out", out_name, str(bits)])
    _run(["openssl", "rsa", "-traditional", "-in", out_name, "-out", out_name])


def _generate_ca_key():
    """Gera ca.key — cifrada com RADSEC_CA_KEY_PASSWORD se configurada,
    senão em texto claro (comportamento padrão, igual a qualquer outra
    chave). Só a ca.key aceita senha: ela nunca é lida pelo FreeRADIUS
    (só pelas chamadas openssl daqui), então cifrar não tem o risco de
    reabrir os problemas de parsing de server.pem."""
    if not _ca_key_password():
        _genrsa("ca.key", 4096)
        return
    _run(
        [
            "openssl",
            "genrsa",
            "-aes256",
            "-passout",
            f"env:{_CA_KEY_PASSWORD_ENV}",
            "-out",
            "ca.key",
            "4096",
        ]
    )
    _run(
        [
            "openssl",
            "rsa",
            "-traditional",
            "-aes256",
            "-passin",
            f"env:{_CA_KEY_PASSWORD_ENV}",
            "-passout",
            f"env:{_CA_KEY_PASSWORD_ENV}",
            "-in",
            "ca.key",
            "-out",
            "ca.key",
        ]
    )


def _fix_permissions():
    certs_dir = _certs_dir()
    os.chmod(certs_dir, 0o755)
    for name in _WORLD_READABLE:
        path = certs_dir / name
        if path.exists():
            os.chmod(path, 0o644)


def _ca_bootstrapped() -> bool:
    d = _certs_dir()
    return (d / "ca.pem").exists() and (d / "ca.key").exists()


def _server_bootstrapped() -> bool:
    return (_certs_dir() / "server.pem").exists()


def ca_and_server_ready() -> bool:
    """True se a CA e o certificado do servidor já foram gerados."""
    return _ca_bootstrapped() and _server_bootstrapped()


def bootstrap_ca_and_server(server_ip=None, days_ca=3650, days_server=1825):
    """Gera a CA privada (se ainda não existir) e o certificado do servidor
    FreeRADIUS assinado por ela (se ainda não existir). Idempotente — seguro
    chamar em todo boot/deploy.

    Retorna True se algo novo foi gerado, False se já estava tudo pronto.
    """
    certs_dir = _certs_dir()
    _clients_dir()
    (certs_dir / "newcerts").mkdir(exist_ok=True)

    index_file = certs_dir / "index.txt"
    if not index_file.exists():
        index_file.write_text("")
    serial_file = certs_dir / "serial"
    if not serial_file.exists():
        serial_file.write_text("1000\n")
    crlnumber_file = certs_dir / "crlnumber"
    if not crlnumber_file.exists():
        crlnumber_file.write_text("1000\n")

    created_something = False

    if not _ca_bootstrapped():
        _generate_ca_key()
        os.chmod(certs_dir / "ca.key", 0o600)
        _run(
            [
                "openssl",
                "req",
                "-config",
                CNF_NAME,
                "-new",
                "-x509",
                "-key",
                "ca.key",
                "-out",
                "ca.pem",
                "-days",
                str(days_ca),
                "-extensions",
                "v3_ca",
            ]
            + _passin_args()
        )
        created_something = True
    elif _ca_key_password() and not _ca_key_is_encrypted():
        # ca.key já existia sem senha e uma senha acabou de ser configurada
        # (RADSEC_CA_KEY_PASSWORD) — cifra em cima da chave existente, sem
        # invalidar o ca.pem nem nenhum certificado já emitido por ela (o
        # conteúdo matemático da chave não muda, só a proteção em disco).
        _run(
            [
                "openssl",
                "rsa",
                "-traditional",
                "-aes256",
                "-passout",
                f"env:{_CA_KEY_PASSWORD_ENV}",
                "-in",
                "ca.key",
                "-out",
                "ca.key",
            ]
        )
        os.chmod(certs_dir / "ca.key", 0o600)

    if not _server_bootstrapped():
        server_ip = server_ip or getattr(settings, "RADIUS_SERVER_IP", "127.0.0.1")
        _genrsa("server.key", 2048)
        os.chmod(certs_dir / "server.key", 0o600)
        req_args = [
            "openssl",
            "req",
            "-config",
            CNF_NAME,
            "-new",
            "-key",
            "server.key",
            "-out",
            "server.csr",
            "-subj",
            "/O=RADCoringa/OU=RadSec Server/CN=radcoringa-radius",
        ]
        if server_ip:
            req_args += ["-addext", f"subjectAltName=IP:{server_ip}"]
        _run(req_args)
        _run(
            [
                "openssl",
                "ca",
                "-config",
                CNF_NAME,
                "-batch",
                "-days",
                str(days_server),
                "-extensions",
                "server_ext",
                "-in",
                "server.csr",
                "-out",
                "server.crt",
            ]
            + _passin_args()
        )
        (certs_dir / "server.csr").unlink(missing_ok=True)
        # Ordem importa: certificado primeiro, chave depois — é assim que o
        # cert de demonstração do próprio FreeRADIUS vem montado, e a
        # ordem invertida faz o OpenSSL tentar interpretar a chave como se
        # estivesse cifrada (erro "bad decrypt" / "PEM lib" no boot).
        (certs_dir / "server.pem").write_text(
            (certs_dir / "server.crt").read_text() + (certs_dir / "server.key").read_text()
        )
        (certs_dir / "server.key").unlink(missing_ok=True)
        (certs_dir / "server.crt").unlink(missing_ok=True)
        created_something = True

    if created_something:
        generate_crl()
    _fix_permissions()
    return created_something


def _client_paths(cn: str):
    clients_dir = _clients_dir()
    return clients_dir / f"{cn}.key", clients_dir / f"{cn}.crt"


def client_cert_exists(cn: str) -> bool:
    key_path, crt_path = _client_paths(cn)
    return key_path.exists() and crt_path.exists()


def issue_client_cert(cn: str, org_unit="RadSec Client", days=1825):
    """Emite (ou reaproveita, se já existir) o certificado de cliente do
    provedor identificado por `cn` — use sempre `str(cliente.management_token)`.
    Idempotente: não reemite se já existe um certificado válido para esse CN.
    """
    if not ca_and_server_ready():
        raise RadSecError(
            "CA/certificado do servidor ainda não foram gerados — rode `manage.py radsec_bootstrap` primeiro."
        )
    if client_cert_exists(cn):
        return

    clients_dir = _clients_dir()
    key_rel = f"clients/{cn}.key"
    csr_rel = f"clients/{cn}.csr"
    crt_rel = f"clients/{cn}.crt"

    _genrsa(key_rel, 2048)
    _run(
        [
            "openssl",
            "req",
            "-config",
            CNF_NAME,
            "-new",
            "-key",
            key_rel,
            "-out",
            csr_rel,
            "-subj",
            f"/O=RADCoringa/OU={org_unit}/CN={cn}",
        ]
    )
    _run(
        [
            "openssl",
            "ca",
            "-config",
            CNF_NAME,
            "-batch",
            "-days",
            str(days),
            "-extensions",
            "client_ext",
            "-in",
            csr_rel,
            "-out",
            crt_rel,
        ]
        + _passin_args()
    )
    (clients_dir / f"{cn}.csr").unlink(missing_ok=True)
    os.chmod(clients_dir / f"{cn}.key", 0o600)
    os.chmod(clients_dir / f"{cn}.crt", 0o600)


def revoke_client_cert(cn: str):
    """Revoga (via CRL) e remove os arquivos do certificado de cliente de
    `cn`. Seguro chamar mesmo se o certificado nunca foi emitido."""
    key_path, crt_path = _client_paths(cn)
    if crt_path.exists() and ca_and_server_ready():
        with contextlib.suppress(RadSecError):
            _run(["openssl", "ca", "-config", CNF_NAME, "-revoke", f"clients/{cn}.crt"] + _passin_args())
        generate_crl()
    key_path.unlink(missing_ok=True)
    crt_path.unlink(missing_ok=True)


def generate_crl():
    _run(["openssl", "ca", "-config", CNF_NAME, "-gencrl", "-out", "ca.crl"] + _passin_args())
    _run(["openssl", "rehash", "."])
    _fix_permissions()


def client_bundle_text(cn: str) -> str:
    """Retorna CA + certificado + chave do cliente concatenados num único
    arquivo .pem — pronto para configurar no NAS (MikroTik/Cisco/etc. RadSec
    normalmente aceita o bundle inteiro num só arquivo)."""
    if not client_cert_exists(cn):
        raise RadSecError(f"Certificado de cliente para '{cn}' não existe.")
    certs_dir = _certs_dir()
    key_path, crt_path = _client_paths(cn)
    ca_pem = (certs_dir / "ca.pem").read_text()
    crt_pem = crt_path.read_text()
    key_pem = key_path.read_text()
    return (
        f"# Certificado da CA (RADCoringa RadSec Root CA)\n{ca_pem}\n"
        f"# Certificado do cliente (CN={cn})\n{crt_pem}\n"
        f"# Chave privada do cliente — mantenha em segredo\n{key_pem}"
    )
