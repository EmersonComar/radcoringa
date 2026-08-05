from django import forms
from django.forms import inlineformset_factory, BaseInlineFormSet
from .models import Cliente, ClienteIP

class ClienteForm(forms.ModelForm):
    class Meta:
        model = Cliente
        fields = ['nome', 'data_expiracao', 'observacao', 'habilitar_pool', 'pool_name_input', 'pool_block']
        widgets = {
            'nome': forms.TextInput(attrs={'class': 'md-field__input'}),
            'data_expiracao': forms.DateTimeInput(
                format='%Y-%m-%dT%H:%M',
                attrs={'class': 'md-field__input', 'type': 'datetime-local'}
            ),
            'observacao': forms.Textarea(attrs={'class': 'md-field__textarea', 'rows': 3}),
            'habilitar_pool': forms.CheckboxInput(attrs={'class': 'md-switch__input'}),
            'pool_name_input': forms.TextInput(attrs={'class': 'md-field__input'}),
            'pool_block': forms.TextInput(attrs={'class': 'md-field__input'}),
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

    def clean(self):
        cleaned_data = super().clean()
        habilitar_pool = cleaned_data.get('habilitar_pool')
        pool_name_input = cleaned_data.get('pool_name_input')
        pool_block = cleaned_data.get('pool_block')

        if habilitar_pool:
            if not pool_name_input:
                self.add_error('pool_name_input', 'Este campo é obrigatório quando a entrega de IP por pool está habilitada.')
            if not pool_block:
                self.add_error('pool_block', 'Este campo é obrigatório quando a entrega de IP por pool está habilitada.')
        return cleaned_data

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
