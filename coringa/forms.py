from django import forms
from django.forms import BaseInlineFormSet, inlineformset_factory

from .models import Cliente, ClienteIP, redes_se_sobrepoem


class ClienteForm(forms.ModelForm):
    class Meta:
        model = Cliente
        fields = ["nome", "data_expiracao", "observacao"]
        widgets = {
            "nome": forms.TextInput(attrs={"class": "ui-field__input"}),
            "data_expiracao": forms.DateTimeInput(
                format="%Y-%m-%dT%H:%M", attrs={"class": "ui-field__input", "type": "datetime-local"}
            ),
            "observacao": forms.Textarea(attrs={"class": "ui-field__textarea", "rows": 3}),
        }

    def clean_data_expiracao(self):
        from django.utils import timezone

        data = self.cleaned_data.get("data_expiracao")
        if data:
            if data <= timezone.now():
                raise forms.ValidationError("A data de expiração deve ser uma data futura.")
            if data > timezone.now() + timezone.timedelta(days=30):
                raise forms.ValidationError("A expiração máxima permitida é de 30 dias a partir de hoje.")
        return data


class DeleteCheckboxInput(forms.CheckboxInput):
    def __init__(self, attrs=None, check_test=None):
        default_attrs = {"class": "ui-checkbox ui-checkbox--error"}
        if attrs:
            default_attrs.update(attrs)
        super().__init__(default_attrs, check_test)


class BaseIPFormSet(BaseInlineFormSet):
    deletion_widget = DeleteCheckboxInput

    def clean(self):
        super().clean()
        if any(self.errors):
            return

        outros_ips_qs = ClienteIP.objects.filter(cliente__status="ativo")
        if self.instance.pk:
            outros_ips_qs = outros_ips_qs.exclude(cliente_id=self.instance.pk)
        outros_ips = list(outros_ips_qs.values_list("endereco_ip", flat=True))

        total_ips = 0
        ips_do_formset = []
        for form in self.forms:
            if not form.cleaned_data or form.cleaned_data.get("DELETE", False):
                continue

            total_ips += 1
            ip_str = form.cleaned_data.get("endereco_ip")
            if not ip_str:
                continue

            for ip_existente in ips_do_formset:
                if redes_se_sobrepoem(ip_str, ip_existente):
                    form.add_error("endereco_ip", "Este IP/rede se sobrepõe a outro informado neste mesmo cadastro.")
                    break
            ips_do_formset.append(ip_str)

            for ip_de_outro in outros_ips:
                if redes_se_sobrepoem(ip_str, ip_de_outro):
                    form.add_error(
                        "endereco_ip",
                        "Este IP/rede já está em uso (ou se sobrepõe a um IP/rede em uso) por outro provedor.",
                    )
                    break

        if total_ips > 5:
            raise forms.ValidationError("Um provedor pode registrar no máximo 5 IPs públicos de CCR.")


IPFormSet = inlineformset_factory(
    Cliente,
    ClienteIP,
    formset=BaseIPFormSet,
    fields=["endereco_ip"],
    extra=5,
    can_delete=True,
    widgets={
        "endereco_ip": forms.TextInput(attrs={"class": "ui-field__input"}),
    },
)
