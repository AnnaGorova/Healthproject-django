from datetime import date, datetime, time, timedelta

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from diary.models import (
    Appointment, HealthRecord, ICD10Code, MedicalConclusion, Question, QuestionMessage, UserProfile,
)
from diary.views.doctors import get_doctor_work_stats
from diary.views.slots import get_available_slots


SCENARIOS = (
    ('Плановий огляд показників тиску.',
     'Де можна переглянути графік тиску за тиждень?',
     'Відкрийте «Моя аналітика» й оберіть період «7 днів».'),
    ('Обговорення тривалості сну та ранкового самопочуття.',
     'Чи видно в кабінеті мої записи про сон?',
     'Так, записи можна відкрити в щоденнику самопочуття.'),
    ('Перегляд домашніх вимірювань пульсу.',
     'Як відкрити деталі окремого вимірювання?',
     'У щоденнику відкрийте відповідний запис за датою.'),
    ('Консультація щодо змін у щоденнику активності.',
     'Чи можна показати графік активності під час консультації?',
     'Так, відкрийте графік на телефоні або в кабінеті.'),
)
MARKER = 'Демонстрація: огляд роботи лікаря'
DIARY_MARKER = 'Демонстрація: динаміка показників за 7 і 30 днів.'
DURATION = timedelta(minutes=30)


class Command(BaseCommand):
    help = 'Seed historical synthetic visits and questions for the staging doctor dashboard.'

    def add_arguments(self, parser):
        parser.add_argument('--apply', action='store_true')

    @transaction.atomic
    def handle(self, *args, **options):
        end = min(timezone.localdate() - timedelta(days=1), date(2026, 12, 28))
        start = max(date(2026, 11, 24), end - timedelta(days=29))
        if end < start:
            raise CommandError('No historical dates available for the demo.')

        try:
            doctor = UserProfile.objects.get(role='doctor', username__iexact='Іванов Іван Іванович')
            olga = UserProfile.objects.get(role='patient', username__iexact='Olga Ivanova')
            demo_patient = UserProfile.objects.get(
                role='patient', user__username='demo_shb_patient', user__email__endswith='@example.com',
            )
            code = ICD10Code.objects.get(pk=17092)
        except (UserProfile.DoesNotExist, UserProfile.MultipleObjectsReturned,
                ICD10Code.DoesNotExist) as exc:
            raise CommandError('Required staging demo profiles or ICD-10 entry are missing.') from exc

        created_visits = created_questions = 0
        for day in get_available_slots(
            doctor, days=(end - start).days + 1, start_date=start,
            include_past=True, include_completed=True,
        ):
            day_date = day['date']
            day_index = day_date.toordinal()
            if (end - day_date).days >= 7 and day_index % 3 == 0:
                continue
            for index in range(2 + (day_index % 3)):
                patient = (olga, demo_patient)[(day_index + index) % 2]
                complaints, question, answer = SCENARIOS[(day_index + index) % len(SCENARIOS)]
                key = f'{MARKER} · {day_date.isoformat()} · {index + 1}'
                if not Appointment.objects.filter(doctor=doctor, comment=key).exists():
                    status = ('completed', 'completed', 'completed', 'cancelled', 'scheduled')[
                        (day_index + 2 * index) % 5
                    ]
                    when = self.free_time(day, doctor, patient, index)
                    if when is not None:
                        visit = Appointment.objects.create(
                            doctor=doctor, patient=patient, date=when, status=status,
                            complaints=complaints, comment=key,
                            cancelled_by=patient if status == 'cancelled' else None,
                        )
                        Appointment.objects.filter(pk=visit.pk).update(
                            created_at=when - timedelta(days=1),
                        )
                        if status == 'completed':
                            conclusion = MedicalConclusion.objects.create(
                                appointment=visit, doctor=doctor, patient=patient, icd10=code,
                                complaints=complaints, diagnosis=f'{code.name} (навчальний приклад).',
                                objective_data='Переглянуто відповідні записи щоденника самопочуття.',
                                prescriptions='Навчальний приклад без призначень.',
                                recommendations='Обговорити нові записи на наступній консультації.',
                            )
                            MedicalConclusion.objects.filter(pk=conclusion.pk).update(created_at=when + DURATION)
                        created_visits += 1

                text = f'{question} (Демонстраційне звернення)'
                if Question.objects.filter(
                    doctor=doctor, patient=patient, question=text, created_at__date=day_date,
                ).exists():
                    continue
                received = timezone.make_aware(datetime.combine(day_date, time(9, 15)))
                status = ('new', 'answered', 'answered', 'closed')[(day_index + index) % 4]
                thread = Question.objects.create(
                    doctor=doctor, patient=patient, phone='+380000000000', question=text,
                    status=status, answered_at=received + DURATION if status != 'new' else None,
                )
                Question.objects.filter(pk=thread.pk).update(created_at=received)
                if status != 'new':
                    reply = QuestionMessage.objects.create(question=thread, author=doctor, text=answer)
                    QuestionMessage.objects.filter(pk=reply.pk).update(created_at=received + DURATION)
                created_questions += 1

        patient_count, created_records = self.seed_diaries(olga, start, end)
        stats = [get_doctor_work_stats(doctor, days) for days in (7, 30)]
        if not options['apply']:
            transaction.set_rollback(True)
        mode = 'Applied' if options['apply'] else 'DRY RUN OK'
        self.stdout.write(f'{mode}: new visits={created_visits}, new questions={created_questions}')
        self.stdout.write(f'Diaries: patients={patient_count}, new records={created_records}')
        for period in stats:
            self.stdout.write(
                f"Overview {period['days']} days: visits={period['status_total']}, "
                f"questions={period['question_total']}"
            )

    def seed_diaries(self, olga, start, end):
        patients = UserProfile.objects.filter(role='patient').filter(
            Q(pk=olga.pk) | Q(user__username__startswith='demo_', user__email__endswith='@example.com'),
        ).order_by('pk')
        fields = (
            'temperature', 'heart_rate', 'spo2', 'pressure_systolic', 'pressure_diastolic',
            'blood_sugar', 'weight', 'sleep_hours', 'steps', 'water_intake', 'calories',
            'pain_level', 'energy_level',
        )
        dates = [
            start + timedelta(days=offset) for offset in range((end - start).days + 1)
            if ((end - start).days - offset) < 7 or (start.toordinal() + offset) % 3 == 0
        ]
        total = 0
        for patient in patients:
            current = HealthRecord.objects.filter(user=patient, is_active=True, date__date__range=(start, end))
            complete = current.filter(**{f'{field}__isnull': False for field in fields})
            existing_days = set(complete.dates('date', 'day'))
            for day in dates:
                if day in existing_days:
                    continue
                wave = (day.toordinal() + patient.pk) % 11
                baseline = patient.pk % 29
                HealthRecord.objects.create(
                    user=patient, date=timezone.make_aware(datetime.combine(day, time(18))),
                    well_being='Добре' if wave < 8 else 'Помірна втома',
                    temperature=round(36.4 + (wave % 6) / 10, 1),
                    heart_rate=68 + baseline % 8 + wave, spo2=97 + (wave % 3),
                    pressure_systolic=111 + baseline % 7 + wave,
                    pressure_diastolic=70 + baseline % 5 + wave % 7,
                    blood_sugar=round(4.6 + (wave % 9) / 10, 1),
                    weight=round(55 + baseline + (wave % 5) / 10, 1),
                    sleep_hours=6 + (wave % 6) / 2, steps=5100 + wave * 410,
                    water_intake=1500 + wave * 90, calories=1800 + wave * 50,
                    mood='good' if wave < 8 else 'okay',
                    pain_level=wave % 3, energy_level=5 + wave % 5,
                    complaints='Скарг немає.' if wave < 8 else 'Наприкінці дня відчувалася втома.',
                    comment=DIARY_MARKER,
                )
                total += 1
        return patients.count(), total

    def free_time(self, day, doctor, patient, index):
        slots = day['slots']
        offset = (index * 4 + 2) % len(slots)
        for slot in slots[offset:] + slots[:offset]:
            if slot['is_booked']:
                continue
            when = timezone.make_aware(slot['datetime'])
            conflicts = Appointment.objects.filter(
                date__gt=when - DURATION, date__lt=when + DURATION,
            ).exclude(status='cancelled')
            if not conflicts.filter(doctor=doctor).exists() and not conflicts.filter(patient=patient).exists():
                return when
        return None
