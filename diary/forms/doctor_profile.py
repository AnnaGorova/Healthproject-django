from django import forms
from ..models import DoctorProfile


class DoctorProfileForm(forms.ModelForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Стару текстову підказку показуємо як порожнє поле.
        if not self.is_bound and str(self.initial.get('phone') or '').strip() in ('+380...', '+380…'):
            self.initial['phone'] = ''

    class Meta:
        model = DoctorProfile
        fields = ['specialty', 'year_of_experience', 'phone', 'description']
        widgets = {
            'description': forms.Textarea(attrs={
                'class': 'form-control',
                'rows': 4,
                'placeholder': 'Коротко опишіть, із чим ви допомагаєте пацієнтам',
            }),
            'specialty': forms.TextInput(attrs={
                'class': 'form-control',
                'placeholder': 'Наприклад: Терапевт'
            }),
            'year_of_experience': forms.NumberInput(attrs={
                'class': 'form-control',
                'min': 0,
                'placeholder': '0'
            }),
            'phone': forms.TextInput(attrs={
                'class': 'form-control',
                'placeholder': '+380XXXXXXXXX',
                'type': 'tel',                            # ← HTML5
                'pattern': r'^\+380[0-9]{9}$',   # ← HTML5 pattern
                'maxlength': '13',
                'title': 'Введіть +380 та 9 цифр, без пробілів'
            }),
        }
        labels = {
            'specialty': 'Спеціалізація',
            'year_of_experience': 'Стаж роботи (років)',
            'phone': 'Робочий телефон',
        }
        help_texts = {
            'phone': 'Формат: +380XXXXXXXXX',
            'description': 'До 500 символів. Опис буде видно пацієнтам у списку лікарів.',
        }
