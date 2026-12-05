from calendar import Calendar
from datetime import datetime, timedelta

from django import forms
from django.utils import timezone

from ..models import HealthRecord


class HealthRecordForm(forms.ModelForm):
    calendar_month_names = (
        'Січень', 'Лютий', 'Березень', 'Квітень', 'Травень', 'Червень',
        'Липень', 'Серпень', 'Вересень', 'Жовтень', 'Листопад', 'Грудень',
    )
    record_day = forms.DateField(
        label='Дата запису',
        input_formats=['%d.%m.%Y', '%Y-%m-%d'],
        widget=forms.DateInput(
            format='%d.%m.%Y',
            attrs={'placeholder': 'ДД.ММ.РРРР'},
        ),
        error_messages={'invalid': 'Введіть дату у форматі ДД.ММ.РРРР.'},
        help_text='Сьогодні або до 7 днів тому.',
    )
       
    class Meta:
        model = HealthRecord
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
        self.earliest_day = self.today - timedelta(days=7)
        self.original_day = timezone.localdate(self.instance.date) if self.instance.pk else self.today
        date_field = self.fields['record_day']
        if self.earliest_day <= self.original_day <= self.today:
            self.initial['record_day'] = self.original_day
        else:
            date_field.required = False
            date_field.help_text += (
                f' Поточна дата запису — {self.original_day:%d.%m.%Y}. '
                'Залиште поле порожнім, щоб зберегти її.'
            )

    @property
    def calendar_months(self):
        months = dict.fromkeys((day.year, day.month) for day in (self.earliest_day, self.today))
        return [
            (self.calendar_month_names[month - 1], month, year, Calendar().monthdatescalendar(year, month))
            for year, month in months
        ]

    def clean_record_day(self):
        day = self.cleaned_data['record_day']
        if day is not None and not self.earliest_day <= day <= self.today:
            raise forms.ValidationError('Виберіть сьогоднішню дату або один із попередніх 7 днів.')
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
        
        if not has_data:
            raise forms.ValidationError("Заповніть хоча б один показник, щоб запис мав сенс.")
        
        return cleaned_data
