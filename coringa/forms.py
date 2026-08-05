from django import forms
from django.forms import inlineformset_factory, BaseInlineFormSet
from .models import Cliente, ClienteIP

class ClienteForm(forms.ModelForm):
    class Meta:
        model = Cliente
        fields = ['nome', 'data_expiracao', 'observacao']
        widgets = {
            'nome': forms.TextInput(attrs={'class': 'md-field__input'}),
            'data_expiracao': forms.DateTimeInput(
                format='%Y-%m-%dT%H:%M',
                attrs={'class': 'md-field__input', 'type': 'datetime-local'}
            ),
            'observacao': forms.Textarea(attrs={'class': 'md-field__textarea', 'rows': 3}),
        }

    def clean_data_expiracao(self):
        from django.utils import timezone
        data = self.cleaned_data.get('data_expiracao')
        if data:
            if data <= timezone.now():
                raise forms.ValidationError('A data de expiração deve ser uma data futura.')
            if data > timezone.now() + timezone.timedelta(days=30):
                raise forms.ValidationError('A expiração máxima permitida é de 30 dias a partir de hoje.')
        return data

class DeleteCheckboxInput(forms.CheckboxInput):
    def __init__(self, attrs=None, check_test=None):
        default_attrs = {'class': 'md-checkbox md-checkbox--error'}
        if attrs:
            default_attrs.update(attrs)
        super().__init__(default_attrs, check_test)

class BaseIPFormSet(BaseInlineFormSet):
    deletion_widget = DeleteCheckboxInput

    def clean(self):
        super().clean()
        if any(self.errors):
            return
        
        total_ips = 0
        for form in self.forms:
            if form.cleaned_data and not form.cleaned_data.get('DELETE', False):
                total_ips += 1
        
        if total_ips > 5:
            raise forms.ValidationError("Um provedor pode registrar no máximo 5 IPs públicos de CCR.")

IPFormSet = inlineformset_factory(
    Cliente,
    ClienteIP,
    formset=BaseIPFormSet,
    fields=['endereco_ip'],
    extra=5,
    can_delete=True,
    widgets={
        'endereco_ip': forms.TextInput(attrs={'class': 'md-field__input'}),
    }
)
