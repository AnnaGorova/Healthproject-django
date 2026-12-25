import json
from datetime import date, datetime, time, timedelta
from pathlib import Path

from django.contrib.auth.models import User
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from diary.models import (
    Appointment, DoctorProfile, HealthRecord, ICD10Code, MedicalConclusion, Question, QuestionMessage, Schedule,
    UserProfile,
)
from diary.views.slots import get_available_slots


DEMO_NOTE = 'Демонстрація: головна сторінка лікаря.'
DEMO_QUESTION = 'Навчальне звернення: чи можна переглянути показники за тиждень у кабінеті?'
QUESTION_TEXTS = (
    'Добрий день! Де в кабінеті подивитися всі мої вимірювання за останній тиждень?',
    'Чи бачите ви новий запис щоденника, який я додала сьогодні?',
    'Підкажіть, будь ласка, чи можна доповнити вчорашній запис у щоденнику?',
    'Де в кабінеті перевірити дату й час мого наступного прийому?',
    'Чи потрібно приносити на прийом попередні результати обстежень?',
    'Я записала тиск двічі за день. Чи можна додати обидва вимірювання?',
    'Як знайти висновок після попереднього прийому в моєму кабінеті?',
    'Добрий день! Хочу обговорити на прийомі, як змінювалися мої показники за тиждень.',
    'Чи можна показати записи щоденника з телефона під час консультації?',
    'Підкажіть, чи зберігається в кабінеті історія завершених прийомів?',
    'У щоденнику додала тривалість сну за кілька днів. Чи видно вам ці записи?',
    'Чи можна перенести прийом через кабінет, якщо зміняться мої плани?',
    'Де подивитися графік вимірювань тиску за попередній місяць?',
    'Добрий день! Чи варто підготувати список запитань перед консультацією?',
    'Підкажіть, будь ласка, чи бачите ви останні записи перед нашим прийомом?',
)


class Command(BaseCommand):
    help = 'Seed dated dashboard examples for Ivan Ivanov in the demo database.'

    def add_arguments(self, parser):
        parser.add_argument('--start', type=date.fromisoformat, required=True)
        parser.add_argument('--end', type=date.fromisoformat, required=True)
        parser.add_argument('--apply', action='store_true')
        parser.add_argument('--scenario', type=Path)

    @transaction.atomic
    def handle(self, *args, **options):
        start, end = options['start'], options['end']
        days = (end - start).days + 1
        if not 1 <= days <= 15:
            raise CommandError('Choose a date range of 1 to 15 days.')
        cases = {}
        scenario = {}
        if options['scenario']:
            scenario = json.loads(options['scenario'].read_text(encoding='utf-8'))
            cases = scenario['days']
            expected = {(start + timedelta(days=i)).isoformat() for i in range(days)}
            if set(cases) != expected:
                raise CommandError('The scenario must cover every selected date.')

        try:
            doctor = UserProfile.objects.get(
                role='doctor', username__iexact='Іванов Іван Іванович',
            )
            olga = UserProfile.objects.get(role='patient', username__iexact='Olga Ivanova')
        except (UserProfile.DoesNotExist, UserProfile.MultipleObjectsReturned) as exc:
            raise CommandError('Could not identify the demo doctor and patient.') from exc

        if scenario:
            self.complete_doctor_cards(doctor, scenario)
            if scenario.get('remove_demo_activity_after_end'):
                self.trim_dashboard_examples(doctor, olga, end, scenario['retired_questions'])

        appointments = Appointment.objects.filter(doctor=doctor).exclude(status='cancelled')
        spare_patients = iter(UserProfile.objects.filter(
            role='patient', user__username__startswith='demo_schedule_patient_',
            user__email__endswith='@example.com',
        ).exclude(pk__in=appointments.values('patient_id')).order_by('pk'))
        new_accounts = 0
        for index in range(days):
            day = start + timedelta(days=index)
            midnight = timezone.make_aware(datetime.combine(day, time.min))
            next_midnight = timezone.make_aware(datetime.combine(day + timedelta(days=1), time.min))
            window = {'created_at__gte': midnight, 'created_at__lt': next_midnight}
            if not appointments.filter(comment=DEMO_NOTE, **window).exists():
                self.ensure_visit_slot(doctor, day)
                slots = get_available_slots(
                    doctor, days=1, start_date=day, include_past=True, include_completed=True,
                )
                patient = next(spare_patients, None)
                if patient is None:
                    if new_accounts == 10:
                        raise CommandError('Not enough demo patients who are new to Ivanov.')
                    login = f'demo_dashboard_{day:%Y%m%d}'
                    user = User(username=login, email=f'{login}@example.com')
                    user.set_unusable_password()
                    user.save_base(raw=True, force_insert=True)
                    patient = UserProfile.objects.create(
                        user=user, username=f'Демопацієнт {day:%d.%m}', role='patient',
                    )
                    new_accounts += 1
                busy = list(Appointment.objects.filter(
                    patient=patient, status__in=['scheduled', 'completed'], date__date=day,
                ).values_list('date', flat=True))
                candidates = (
                    timezone.make_aware(row['datetime'])
                    for group in slots for row in group['slots'] if not row['is_booked']
                )
                when = next((candidate for candidate in candidates
                             if all(abs(candidate - booked) >= timedelta(minutes=30)
                                    for booked in busy)), None)
                if when is None:
                    raise CommandError(f'{day}: no free slot for Ivanov and the demo patient.')
                visit = Appointment.objects.create(
                    patient=patient, doctor=doctor, date=when, comment=DEMO_NOTE,
                    complaints='Навчальний приклад планового прийому.',
                )
                Appointment.objects.filter(pk=visit.pk).update(created_at=midnight)

            question_text = QUESTION_TEXTS[day.toordinal() % len(QUESTION_TEXTS)]
            questions = Question.objects.filter(
                patient=olga, doctor=doctor, phone='+380000000000', **window,
            )
            upgraded = questions.filter(question=DEMO_QUESTION).update(question=question_text)
            if not upgraded and not questions.filter(question=question_text).exists():
                question = Question.objects.create(
                    patient=olga, doctor=doctor, phone='+380000000000', question=question_text,
                )
                Question.objects.filter(pk=question.pk).update(created_at=midnight)

            record, _ = HealthRecord.objects.get_or_create(
                user=olga, date=midnight, comment=DEMO_NOTE,
                defaults={
                    'well_being': 'Добре', 'temperature': 36.5 + (index % 4) / 10,
                    'heart_rate': 70 + index % 8, 'spo2': 97 + index % 3,
                    'pressure_systolic': 115 + index % 9, 'pressure_diastolic': 74 + index % 6,
                    'blood_sugar': 4.8 + (index % 6) / 10, 'weight': 65 + (index % 4) / 10,
                    'sleep_hours': 7 + (index % 3) / 2, 'steps': 5700 + (index % 8) * 400,
                    'water_intake': 1600 + (index % 5) * 100, 'calories': 1850 + (index % 5) * 75,
                    'mood': 'good', 'pain_level': index % 2, 'energy_level': 6 + index % 4,
                    'complaints': 'Скарг немає (демонстраційний запис).',
                },
            )
            if cases:
                visit = appointments.select_related('patient__user').get(
                    comment=DEMO_NOTE, **window,
                )
                self.apply_case(visit, cases[day.isoformat()], record, midnight, window)

        if not options['apply']:
            transaction.set_rollback(True)
        mode = 'Applied' if options['apply'] else 'DRY RUN OK'
        self.stdout.write(f'{mode}: dashboard days={days}, new demo accounts={new_accounts}')

    def trim_dashboard_examples(self, doctor, olga, end, retired_questions):
        # This only trims the dates covered by the previous dashboard seed.
        previous_end = date(2027, 1, 5)
        demo_profiles = UserProfile.objects.filter(
            role='patient', user__username__startswith='demo_', user__email__endswith='@example.com',
        )
        appointments = Appointment.objects.filter(
            doctor=doctor, patient__in=demo_profiles, comment=DEMO_NOTE,
            date__date__gt=end, date__date__lte=previous_end, status='scheduled',
            conclusion__isnull=True,
        )
        patients = list(appointments.values_list('patient_id', flat=True)) + [olga.pk]
        questions = Question.objects.filter(
            doctor=doctor, patient_id__in=patients, phone='+380000000000',
            created_at__date__gt=end, created_at__date__lte=previous_end,
            question__in=[DEMO_QUESTION, *QUESTION_TEXTS, *retired_questions],
            status='new', answer='', messages__isnull=True,
        )
        records = HealthRecord.objects.filter(
            user_id__in=patients, comment=DEMO_NOTE, date__date__gt=end, date__date__lte=previous_end,
        )
        self.stdout.write(
            f'Trim after {end}: visits={appointments.count()}, '
            f'questions={questions.count()}, diary records={records.count()}'
        )
        questions.delete()
        records.delete()
        appointments.delete()

    def complete_doctor_cards(self, ivanov, scenario):
        patronymics = scenario.get('doctor_patronymics', {})
        profiles = UserProfile.objects.filter(
            role='doctor', user__username__startswith='demo_shb_',
            user__username__in=patronymics, user__email__endswith='@example.com',
            middle_name='',
        ).select_related('user')
        for profile in profiles:
            middle = patronymics[profile.user.username]
            profile.middle_name = middle
            if not profile.username.endswith(f' {middle}'):
                profile.username = f'{profile.username.strip()} {middle}'
            profile.save(update_fields=['username', 'middle_name'])

        description = scenario.get('ivanov_description')
        if description:
            DoctorProfile.objects.filter(user=ivanov, description='').update(description=description)

    def apply_case(self, visit, case, record, midnight, window):
        patient = visit.patient
        if not patient.user.username.startswith(('demo_dashboard_', 'demo_schedule_patient_')):
            raise CommandError('A demo visit points to an account outside the demo patient list.')
        first, last, middle = case['first_name'], case['last_name'], case['middle_name']
        User.objects.filter(pk=patient.user_id).update(first_name=first, last_name=last)
        UserProfile.objects.filter(pk=patient.pk).update(
            username=f'{last} {first} {middle}', middle_name=middle, gender=case['gender'],
        )
        Appointment.objects.filter(pk=visit.pk).update(complaints=case['complaints'])

        questions = Question.objects.filter(
            patient=patient, doctor=visit.doctor, phone='+380000000000', **window,
        )
        question = questions.filter(question=case['question']).order_by('pk').first()
        if question is None:
            question = Question.objects.create(
                patient=patient, doctor=visit.doctor, phone='+380000000000',
                question=case['question'],
            )
            Question.objects.filter(pk=question.pk).update(created_at=midnight)
        reply_at = midnight + timedelta(hours=9)
        if (
            case.get('answer') and reply_at <= timezone.now()
            and question.status == 'new' and not question.answer
            and not question.messages.filter(author=visit.doctor).exists()
        ):
            reply = QuestionMessage.objects.create(
                question=question, author=visit.doctor, text=case['answer'],
            )
            QuestionMessage.objects.filter(pk=reply.pk).update(created_at=reply_at)
            Question.objects.filter(pk=question.pk).update(
                status='answered', answered_at=reply_at,
            )

        fields = (
            'well_being', 'temperature', 'heart_rate', 'spo2', 'pressure_systolic',
            'pressure_diastolic', 'blood_sugar', 'weight', 'sleep_hours', 'steps',
            'water_intake', 'calories', 'mood', 'pain_level', 'energy_level',
        )
        defaults = {field: getattr(record, field) for field in fields}
        defaults.update(case['measurements'], complaints=case['complaints'])
        HealthRecord.objects.get_or_create(
            user=patient, date=midnight, comment=DEMO_NOTE, defaults=defaults,
        )

        if visit.date + timedelta(minutes=30) <= timezone.now() and visit.status == 'scheduled':
            code = ICD10Code.objects.filter(pk=17092).first()
            if code is None:
                raise CommandError('The staging catalog entry for the demo exam is missing.')
            MedicalConclusion.objects.get_or_create(
                appointment=visit,
                defaults={
                    'doctor': visit.doctor, 'patient': patient, 'icd10': code,
                    'complaints': case['complaints'], 'diagnosis': f'{code.name} (навчальний приклад).',
                    'objective_data': case['summary'], 'prescriptions': 'Навчальний приклад без призначень.',
                    'recommendations': 'Переглянути записи щоденника на наступній консультації.',
                },
            )
            Appointment.objects.filter(pk=visit.pk).update(status='completed')

    def ensure_visit_slot(self, doctor, day):
        # The default schedule has no weekend hours. Keep manually configured days intact.
        if day.weekday() >= 5 and not Schedule.objects.filter(doctor=doctor, date=day).exists():
            Schedule.objects.create(doctor=doctor, date=day, start_time=time(10), end_time=time(11))
