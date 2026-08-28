from django.core.management.base import BaseCommand

from coringa import radsec
from coringa.models import Cliente


class Command(BaseCommand):
    help = (
        "Gera a CA privada e o certificado do servidor do RadSec (se ainda "
        "não existirem) e emite o certificado de cliente de cada Provedor "
        "já cadastrado que ainda não tenha um. Idempotente — seguro rodar "
        "de novo em qualquer deploy."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--server-ip",
            default=None,
            help="IP do servidor a incluir no SAN do certificado (default: settings.RADIUS_SERVER_IP).",
        )

    def handle(self, *args, **options):
        senha_configurada = bool(radsec._ca_key_password())
        cifrada_antes = radsec._ca_key_is_encrypted()

        criou_ca = radsec.bootstrap_ca_and_server(server_ip=options["server_ip"])
        if criou_ca:
            msg = f"CA e certificado do servidor gerados em {radsec._certs_dir()}"
            if senha_configurada:
                msg += " (ca.key cifrada com RADSEC_CA_KEY_PASSWORD)."
            self.stdout.write(self.style.SUCCESS(msg))
        elif senha_configurada and not cifrada_antes and radsec._ca_key_is_encrypted():
            self.stdout.write(
                self.style.SUCCESS(
                    "ca.key existente foi cifrada agora com RADSEC_CA_KEY_PASSWORD "
                    "(certificados já emitidos continuam válidos)."
                )
            )
        else:
            self.stdout.write("CA e certificado do servidor já existiam — nada a fazer.")

        emitidos = 0
        for cliente in Cliente.objects.all():
            cn = str(cliente.management_token)
            if not radsec.client_cert_exists(cn):
                radsec.issue_client_cert(cn)
                emitidos += 1

        if emitidos:
            self.stdout.write(self.style.SUCCESS(f"Certificado de cliente emitido para {emitidos} provedor(es)."))
        else:
            self.stdout.write("Todos os provedores já tinham certificado de cliente.")
