"""Captura de datos de envío; evidencia y firma tienen validación separada."""
from django import forms

from .models import Envio


class EnvioForm(forms.ModelForm):
    class Meta:
        model = Envio
        fields = (
            "tipo", "fecha_programada", "cantidad", "cajas", "peso_kg",
            "paqueteria", "paqueteria_otra", "guia", "medio_local", "recibe", "notas",
        )
        widgets = {
            "fecha_programada": forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"}),
            "notas": forms.Textarea(attrs={"rows": 2, "placeholder": "Observaciones opcionales"}),
            "guia": forms.TextInput(attrs={"autocomplete": "off"}),
            "peso_kg": forms.NumberInput(attrs={"step": "0.01", "min": "0.01", "inputmode": "decimal"}),
            "cantidad": forms.NumberInput(attrs={"min": "1", "inputmode": "numeric"}),
            "cajas": forms.NumberInput(attrs={"min": "1", "inputmode": "numeric"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            field.widget.attrs["class"] = (
                "form-select" if isinstance(field.widget, forms.Select) else "form-control"
            )
        self.fields["tipo"].label = "Destino"
        self.fields["paqueteria_otra"].label = "Nombre de la otra paquetería"
        self.fields["medio_local"].label = "Modalidad local"
        self.fields["recibe"].label = "Quién recoge o recibe"
        self.fields["guia"].label = "Número de guía"

    def clean(self):
        data = super().clean()
        if data.get("paqueteria") == "OTRA" and not (data.get("paqueteria_otra") or "").strip():
            self.add_error("paqueteria_otra", "Escribe el nombre de la paquetería.")
        return data
