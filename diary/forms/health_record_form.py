from datetime import datetime

from django import forms
from django.utils import timezone

from ..models import HealthRecord


class MeasurementField(forms.FloatField):
    # Number inputs can discard commas before the form reaches Django.
    widget = forms.TextInput(attrs={'inputmode': 'decimal'})
    default_error_messages = {'invalid': 'Введіть число, наприклад 5,5 або 5.5.'}

    def prepare_value(self, value):
        if isinstance(value, float) and abs(value - round(value, 1)) < 1e-12:
            return round(value, 1)
        return super().prepare_value(value)

    def to_python(self, value):
        if isinstance(value, str):
            value = value.replace(',', '.')
        return super().to_python(value)


class HealthRecordForm(forms.ModelForm):
    record_day = forms.DateField(
        label='Дата запису',
        input_formats=['%d.%m.%Y', '%Y-%m-%d'],
        widget=forms.DateInput(
            format='%d.%m.%Y',
            attrs={'placeholder': 'ДД.ММ.РРРР'},
        ),
        error_messages={'invalid': 'Введіть дату у форматі ДД.ММ.РРРР.'},
    )
       
    class Meta:
        model = HealthRecord
        field_classes = {
            name: MeasurementField
            for name in ('temperature', 'blood_sugar', 'weight', 'sleep_hours')
        }
        fields = [
            'well_being', 
            'temperature', 
            'pressure_systolic',
            'pressure_diastolic',
            'heart_rate', 
            'spo2',
            'blood_sugar',       
            'weight',            
            'sleep_hours',       
            'steps',             
            'mood',              
            'energy_level',      
            'pain_level',        
            'water_intake',      
            'calories',                      
            'complaints', 
            'comment', 
           
            ]
        

        widgets = {
            'well_being': forms.TextInput(attrs={'autocomplete': 'off'}),
            'mood': forms.Select(attrs={'class': 'health-styled-select'}),
            'energy_level': forms.Select(attrs={'class': 'health-styled-select'}),
            'pain_level': forms.Select(attrs={'class': 'health-styled-select'}),
        }

        labels = {
            'well_being': 'Самопочуття',
            'temperature': 'Температура (°C)',
            'pressure_systolic': 'Артеріальний тиск (систолічний) мм рт.ст.',
            'pressure_diastolic': 'Артеріальний тиск (діастолічний) мм рт.ст.',
            'heart_rate': 'Пульс (удари/хв)',
            'spo2': 'Сатурація (SpO2) %',
            'blood_sugar': 'Рівень цукру (ммоль/л)',
            'weight': 'Вага (кг)',
            'sleep_hours': 'Сон (години)',
            'steps': 'Кроки за день',
            'mood': 'Настрій',
            'energy_level': 'Рівень енергії (1-10)',
            'pain_level': 'Рівень болю (0-10)',
            'water_intake': 'Вода (мл)',
            'calories': 'Калорії за день',       
            'complaints': 'Скарги',
            'comment': 'Коментар',
            
        }


    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.today = timezone.localdate()
        self.original_day = timezone.localdate(self.instance.date) if self.instance.pk else self.today
        self.initial['record_day'] = self.original_day

    def clean_blood_sugar(self):
        value = self.cleaned_data['blood_sugar']
        if value is not None and value != round(value, 1):
            raise forms.ValidationError('Вкажіть глюкозу з точністю до десятих, наприклад 4,9.')
        return value

    def clean_record_day(self):
        day = self.cleaned_data['record_day']
        if day > self.today:
            raise forms.ValidationError('Дата запису не може бути в майбутньому.', code='future_date')
        return day

    def save(self, commit=True):
        day = self.cleaned_data.get('record_day')
        if day is not None and day != self.original_day:
            local_now = timezone.localtime()
            self.instance.date = timezone.make_aware(datetime.combine(day, local_now.time()))
        return super().save(commit=commit)

    def clean(self):
        cleaned_data = super().clean()
        
        fields_to_check = [
            'well_being',
            'temperature', 
            'pressure_systolic', 
            'pressure_diastolic',
            'heart_rate', 
            'spo2',
            'blood_sugar',       
            'weight',            
            'sleep_hours',       
            'steps',             
            'mood',              
            'energy_level',      
            'pain_level',        
            'water_intake',      
            'calories',                      
            'complaints', 
            'comment',
        ]
        
        
        has_data = False
        for field in fields_to_check:
            value = cleaned_data.get(field)
            if value:  
                has_data = True
                break
        
        if not has_data and not self.errors:
            raise forms.ValidationError("Заповніть хоча б один показник, щоб запис мав сенс.")
        
        return cleaned_data
