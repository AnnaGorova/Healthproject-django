from datetime import date, datetime, time, timedelta

from django.contrib.auth.models import User
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from diary.models import Appointment, HealthRecord, Question, Schedule, UserProfile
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

    @transaction.atomic
    def handle(self, *args, **options):
        start, end = options['start'], options['end']
        days = (end - start).days + 1
        if not 1 <= days <= 15:
            raise CommandError('Choose a date range of 1 to 15 days.')

        try:
            doctor = UserProfile.objects.get(
                role='doctor', username__iexact='Іванов Іван Іванович',
            )
            olga = UserProfile.objects.get(role='patient', username__iexact='Olga Ivanova')
        except (UserProfile.DoesNotExist, UserProfile.MultipleObjectsReturned) as exc:
            raise CommandError('Could not identify the demo doctor and patient.') from exc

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

            HealthRecord.objects.get_or_create(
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

        if not options['apply']:
            transaction.set_rollback(True)
        mode = 'Applied' if options['apply'] else 'DRY RUN OK'
        self.stdout.write(f'{mode}: dashboard days={days}, new demo accounts={new_accounts}')

    def ensure_visit_slot(self, doctor, day):
        # The default schedule has no weekend hours. Keep manually configured days intact.
        if day.weekday() >= 5 and not Schedule.objects.filter(doctor=doctor, date=day).exists():
            Schedule.objects.create(doctor=doctor, date=day, start_time=time(10), end_time=time(11))
