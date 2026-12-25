from django.shortcuts import render, redirect
from django import forms
from ..models import UserProfile, HealthRecord, Question
from django.shortcuts import get_object_or_404
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.paginator import Paginator
from ..models import Appointment
from datetime import date, timedelta
from django.utils import timezone
from django.db import models
from django.db.models.functions import TruncDate
from .access import doctor_can_access_patient, get_accessible_patients
from .records import records


@login_required
def doctor_dashboard(request):
    """Статистика роботи поточного лікаря."""
    user_profile = request.user.userprofile

    if user_profile.role != 'doctor':
        raise PermissionDenied("Тільки лікарі можуть бачити огляд роботи")

    if 'patient' in request.GET:
        patient_field = forms.ModelChoiceField(queryset=get_accessible_patients(user_profile))
        try:
            patient = patient_field.clean(request.GET.get('patient'))
        except ValidationError:
            raise PermissionDenied('Пацієнт недоступний.')
        else:
            return redirect('patient_analytics', patient_id=patient.pk)

    work_days = 30 if request.GET.get('work_days') == '30' else 7
    return render(request, 'diary/doctor_dashboard.html', {
        'work_stats': get_doctor_work_stats(user_profile, work_days),
    })


def summarize_daily_statuses(queryset, date_field, status_labels, first_day, days):
    daily_counts = {}
    statuses = dict.fromkeys(status_labels, 0)
    for day, status, count in (
        queryset.filter(status__in=status_labels).order_by().annotate(day=TruncDate(date_field))
        .values('day', 'status').annotate(total=models.Count('pk')).values_list('day', 'status', 'total')
    ):
        daily_counts.setdefault(day, {})[status] = count
        statuses[status] += count

    peak = max((sum(counts.values()) for counts in daily_counts.values()), default=0)
    chart = []
    for offset in range(days):
        day = first_day + timedelta(days=offset)
        counts = daily_counts.get(day, {})
        count = sum(counts.values())
        chart.append({
            'day': day, 'count': count, 'height': round(100 * count / peak) if peak else 0,
            'segments': [
                {'status': status, 'label': label, 'count': counts.get(status, 0)}
                for status, label in status_labels.items()
            ],
        })
    return chart, [
        {'status': status, 'label': label, 'count': statuses[status]}
        for status, label in status_labels.items()
    ]


def get_doctor_work_stats(doctor, days, *, end_date=None):
    today = end_date or timezone.localdate()
    first_day = today - timedelta(days=days - 1)
    appointments = Appointment.objects.filter(doctor=doctor, date__date__range=(first_day, today))
    completed = appointments.filter(status='completed')
    chart, status_chart = summarize_daily_statuses(
        appointments, 'date',
        {'completed': 'Завершені', 'scheduled': 'Активні', 'cancelled': 'Скасовані'},
        first_day, days,
    )
    statuses = {entry['status']: entry['count'] for entry in status_chart}
    total = sum(statuses.values())
    questions = Question.objects.filter(doctor=doctor, created_at__date__range=(first_day, today))
    question_chart, question_statuses = summarize_daily_statuses(
        questions, 'created_at',
        {'new': 'Очікують відповіді', 'answered': 'Відповідь надано', 'closed': 'Закриті'},
        first_day, days,
    )
    return {
        'days': days,
        'first_day': first_day,
        'last_day': today,
        'completed': statuses['completed'],
        'patients': completed.order_by().values('patient_id').distinct().count(),
        'cancelled': statuses['cancelled'],
        'chart': chart,
        'status_chart': status_chart,
        'status_total': total,
        'completed_share': round(100 * statuses['completed'] / total) if total else 0,
        'active_boundary': round(100 * (statuses['completed'] + statuses['scheduled']) / total) if total else 0,
        'question_statuses': question_statuses,
        'question_chart': question_chart,
        'question_total': sum(entry['count'] for entry in question_statuses),
    }


def get_doctor_home_context(user_profile):
    now = timezone.now()
    today = timezone.localdate()
    notifications_from = now - timedelta(hours=24)
    accessible_patients = get_accessible_patients(user_profile)
    new_records = HealthRecord.objects.filter(
        user__in=accessible_patients,
        is_active=True,
        date__gte=notifications_from,
        date__lte=now,
    ).select_related('user').order_by('-date', '-pk')
    # Новий пацієнт — за першим нескасованим записом саме до цього лікаря,
    # незалежно від дати реєстрації та запланованої дати прийому.
    first_appointment = Appointment.objects.filter(
        doctor=user_profile,
        patient_id=models.OuterRef('pk'),
        status__in=['scheduled', 'completed'],
    ).order_by('created_at', 'pk').values('created_at')[:1]
    new_patients = accessible_patients.select_related('user').annotate(
        first_appointment_created_at=models.Subquery(first_appointment),
    ).filter(
        first_appointment_created_at__gte=notifications_from,
        first_appointment_created_at__lte=now,
    ).order_by('-first_appointment_created_at', '-pk')

    # Прийоми на сьогодні (крім скасованих)
    today_appointments = Appointment.objects.filter(
        doctor=user_profile,
        date__date=today,
    ).exclude(
        status='cancelled'
    ).select_related('patient').order_by('date', 'pk')

    new_questions = Question.objects.filter(
        doctor=user_profile,
        status='new',
        created_at__range=(notifications_from, now),
    ).select_related('patient').order_by('-created_at', '-pk')

    return {
        'today_appointments': today_appointments,
        'new_questions': new_questions,
        'new_records_count': new_records.count(),
        'new_records': new_records[:10],
        'new_patients_count': new_patients.count(),
        'new_patients': new_patients[:10],
    }


@login_required
def doctor_patients(request):
    """Список пацієнтів лікаря з пошуком"""
    user_profile = request.user.userprofile
    
    if user_profile.role != 'doctor':
        raise PermissionDenied("Тільки лікарі можуть бачити пацієнтів")
    
    patients = (
        get_accessible_patients(user_profile)
        .select_related('user')
        .order_by('username', 'pk')
    )
    
    search = request.GET.get('search', '').strip()
    if search:
        patients = patients.filter(
            models.Q(username__icontains=search) |
            models.Q(phone__icontains=search)
        )

    # Фільтр: стать
    gender = request.GET.get('gender', '').strip()
    if gender:
        patients = patients.filter(gender=gender)
    
    # Фільтр: вік
    age_from = request.GET.get('age_from', '').strip()
    age_to = request.GET.get('age_to', '').strip()
    
    today = date.today()
    
    if age_from:
        try:
            max_date = today.replace(year=today.year - int(age_from))
            patients = patients.filter(date_of_birth__lte=max_date)
        except ValueError:
            pass
    
    if age_to:
        try:
            min_date = today.replace(year=today.year - int(age_to) - 1)
            patients = patients.filter(date_of_birth__gt=min_date)
        except ValueError:
            pass
    
    patients_page = Paginator(patients, 10).get_page(request.GET.get('page'))
    pagination_params = request.GET.copy()
    pagination_params.pop('page', None)

    return render(request, 'diary/doctor_patients.html', {
        'patients': patients_page.object_list,
        'patients_page': patients_page,
        'pagination_query': pagination_params.urlencode(),
        'search': search,
        'gender': gender,
        'age_from': age_from,
        'age_to': age_to,
    })


@login_required   
def users_list(request):
    current_user = request.user.userprofile

    if current_user.role == 'admin':
        patients = UserProfile.objects.filter(role='patient')
        doctors = UserProfile.objects.filter(role="doctor")
        admins = UserProfile.objects.filter(role ='admin')
    elif current_user.role == 'doctor':
        patients = (
            get_accessible_patients(current_user)
            .select_related('user')
            .order_by('username')
        )
        doctors = UserProfile.objects.filter(id=current_user.id)
        admins = []
    else:
        patients = UserProfile.objects.filter(id=current_user.id)
        doctors = UserProfile.objects.filter(role='doctor')
        admins = []

    context = {
        'patients': patients,
        'doctors': doctors,
        'admins': admins,
        'users_count': UserProfile.objects.count(),
    }
    
    return render(request, 'diary/users_list.html', context)


@login_required
def doctors_list(request):
    """Список всіх лікарів"""
    doctors = UserProfile.objects.select_related('doctor_profile').filter(
        role='doctor',
        user__is_active=True,
    )
    specialties = (
        doctors.exclude(doctor_profile__specialty__isnull=True)
        .exclude(doctor_profile__specialty='')
        .order_by('doctor_profile__specialty')
        .values_list('doctor_profile__specialty', flat=True)
        .distinct()
    )
    specialty = request.GET.get('specialty', '').strip()
    search = request.GET.get('q', '').strip()
    if specialty:
        doctors = doctors.filter(doctor_profile__specialty=specialty)
    for term in search.split():
        doctors = doctors.filter(
            models.Q(username__icontains=term)
            | models.Q(doctor_profile__specialty__icontains=term)
        )

    return render(request, 'diary/doctors_list.html', {
        'doctors': doctors,
        'specialties': specialties,
        'selected_specialty': specialty,
        'doctor_search': search,
    })


@login_required
def patient_card(request, patient_id):
    """Картка пацієнта (для лікаря)"""
    user_profile = request.user.userprofile
    
    if user_profile.role != 'doctor':
        raise PermissionDenied("Тільки лікарі можуть переглядати картки")
    
    patient = get_object_or_404(UserProfile.objects.select_related('user'), id=patient_id, role='patient')

    # Використовуємо спільну функцію
    if not doctor_can_access_patient(user_profile, patient):
        raise PermissionDenied("Ви не маєте доступу до цього пацієнта")
    
    # Дані пацієнта
    active_records = HealthRecord.objects.filter(user=patient, is_active=True).order_by('-date', '-pk')
    records_page = Paginator(active_records, 5).get_page(request.GET.get('records_page'))
    records_pagination_query = request.GET.copy()
    records_pagination_query.pop('records_page', None)
    parameters = []
    for key, label, unit, theme, icon in [
        ('temperature', 'Температура', '°C', 'mint', 'temperature.svg'),
        ('heart_rate', 'Пульс', 'уд/хв', 'pink', 'pulse.svg'),
        ('pressure', 'Артеріальний тиск', 'мм рт. ст.', 'yellow', 'blood-pressure.svg'),
        ('spo2', 'SpO₂', '%', 'blue', 'spo2.svg'),
        ('blood_sugar', 'Глюкоза', 'ммоль/л', 'purple', 'glucose.svg'),
    ]:
        fields = ['pressure_systolic', 'pressure_diastolic'] if key == 'pressure' else [key]
        measurement = active_records.filter(**{f'{field}__isnull': False for field in fields}).first()
        value = None
        if measurement is not None:
            value = '/'.join(f'{getattr(measurement, field):g}' for field in fields)
        parameters.append({
            'key': key, 'label': label, 'value': value, 'unit': unit, 'theme': theme,
            'icon': 'diary/images/' + icon,
            'date': measurement.date if measurement else None,
        })
    appointments = Appointment.objects.filter(
        doctor=user_profile,
        patient=patient
    ).select_related('doctor', 'cancelled_by', 'conclusion').order_by('-date', '-pk')
    appointments_page = Paginator(appointments, 5).get_page(request.GET.get('appointments_page'))
    appointments_pagination_query = request.GET.copy()
    appointments_pagination_query.pop('appointments_page', None)
    
    return render(request, 'diary/patient_card.html', {
        'patient': patient,
        'records': records_page.object_list,
        'records_page': records_page,
        'records_pagination_query': records_pagination_query.urlencode(),
        'appointments': appointments_page.object_list,
        'appointments_page': appointments_page,
        'appointments_pagination_query': appointments_pagination_query.urlencode(),
        'patient_parameters': parameters,
    })
