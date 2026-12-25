from collections import Counter
from datetime import datetime, time, timedelta
from math import sin
from random import Random

from django.contrib.auth.models import User
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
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
    ('Аналіз змін маси тіла за місяць.',
     'Чи можна порівняти вагу на початку та наприкінці місяця?',
     'Оберіть 30 днів у розділі аналітики та перегляньте графік ваги.'),
    ('Обговорення записів про самопочуття та рівень енергії.',
     'Як підготуватися до обговорення самопочуття?',
     'Позначте дати, коли помітили зміни, щоб разом переглянути записи.'),
    ('Плановий перегляд щоденника харчування.',
     'Чи можна обговорити записи про харчування на наступному прийомі?',
     'Так, підготуйте дати записів, які хочете розглянути.'),
    ('Повторний огляд за результатами ведення щоденника.',
     'Де знайти рекомендації після огляду?',
     'Відкрийте висновок лікаря за датою завершеного прийому.'),
)
MARKER = 'Демонстрація: огляд роботи лікаря'
DIARY_MARKER = 'Демонстрація: динаміка показників за 7 і 30 днів.'
DURATION = timedelta(minutes=30)


class Command(BaseCommand):
    help = 'Seed historical synthetic visits and questions for the staging doctor dashboard.'

    def add_arguments(self, parser):
        parser.add_argument('--defense', action='store_true',
                            help='Demo DB only: seed ALL patients for 30 Nov – 29 Dec 2026, including future days.')
        parser.add_argument('--create-patients', action='store_true',
                            help='Add up to 12 synthetic patient accounts without login or email notifications.')
        parser.add_argument('--apply', action='store_true')

    @transaction.atomic
    def handle(self, *args, **options):
        self.now = (timezone.make_aware(datetime(2026, 12, 29, 18))
                    if options['defense'] else timezone.localtime())
        end = self.now.date()
        start = end - timedelta(days=29)
        try:
            doctor = UserProfile.objects.get(role='doctor', username__iexact='Іванов Іван Іванович')
            if not options['defense']:
                olga = UserProfile.objects.get(role='patient', username__iexact='Olga Ivanova')
            code = ICD10Code.objects.get(code='Z00.0')
        except (UserProfile.DoesNotExist, UserProfile.MultipleObjectsReturned,
                ICD10Code.DoesNotExist) as exc:
            raise CommandError('Required demo profiles or ICD-10 entry are missing.') from exc

        demos = UserProfile.objects.filter(
            role='patient', user__username__startswith='demo_', user__email__endswith='@example.com',
        ).order_by('pk')
        if options['create_patients']:
            for index in range(demos.count(), 12):
                login = f'demo_month_{index + 1:02d}'
                if User.objects.filter(username=login).exists():
                    raise CommandError(f'Account already exists: {login}')
                user = User(username=login, email=f'{login}@example.com')
                user.set_unusable_password()
                # Skip the project's automatic registration email for synthetic accounts.
                user.save_base(raw=True, force_insert=True)
                UserProfile.objects.create(
                    user=user, username=f'Демопацієнт №{index + 1:02d}', role='patient', doctor=doctor,
                )
        if options['defense']:
            patients = list(UserProfile.objects.filter(role='patient').order_by('pk'))
        else:
            patients = [olga, *demos.exclude(pk=olga.pk)]
        if len(patients) < 2:
            raise CommandError('No demo patients found. Use --create-patients on a demo database.')
        created_records = self.seed_diaries(patients, start, end)
        completed = Counter(Appointment.objects.filter(
            doctor=doctor, status='completed', date__date__range=(start, end),
        ).values_list('patient_id', flat=True))
        threads = Counter(Question.objects.filter(
            doctor=doctor, created_at__date__range=(start, end),
        ).values_list('patient_id', flat=True))
        created_visits = created_questions = created_conclusions = 0
        for day in get_available_slots(
            doctor, days=30, start_date=start, include_past=True, include_completed=True,
        ):
            day_date = day['date']
            n = day_date.toordinal()
            used = set(Appointment.objects.filter(
                doctor=doctor, date__date=day_date,
            ).values_list('patient_id', flat=True))
            target = 6 + (n * 3 + n // 7) % 5
            if options['defense']:
                target += 2
            offset = (n * 7 + n // 5) % len(patients)
            candidates = patients[offset:] + patients[:offset]
            candidates.sort(key=lambda patient: completed[patient.pk])
            for patient in candidates:
                if len(used) >= target:
                    break
                if patient.pk in used:
                    continue
                when = self.free_time(day, doctor, patient, len(used))
                if when is None:
                    continue
                key = f'{MARKER} · {day_date.isoformat()} · p{patient.pk}'
                status = 'cancelled' if (n + len(used)) % 9 == 0 else 'completed'
                if not completed[patient.pk]:
                    status = 'completed'
                if status == 'completed':
                    completed[patient.pk] += 1
                visit = Appointment.objects.create(
                    doctor=doctor, patient=patient, date=when, status=status,
                    complaints=SCENARIOS[(n + patient.pk) % len(SCENARIOS)][0], comment=key,
                    cancelled_by=patient if status == 'cancelled' else None,
                )
                Appointment.objects.filter(pk=visit.pk).update(created_at=when - timedelta(days=1))
                used.add(patient.pk)
                created_visits += 1

        visits = Appointment.objects.filter(
            doctor=doctor, patient__in=patients, comment__startswith=MARKER, status='completed',
            date__date__gte=start, date__lte=self.now - DURATION, conclusion__isnull=True,
        ).select_related('patient')
        for visit in visits:
            conclusion = MedicalConclusion.objects.create(
                appointment=visit, doctor=doctor, patient=visit.patient, icd10=code,
                complaints=visit.complaints, diagnosis=f'{code.name} (навчальний приклад).',
                objective_data=f'Переглянуто записи щоденника. Мета візиту: {visit.complaints}',
                laboratory_results='Лабораторні дослідження не проводилися.',
                instrumental_results='Додаткових обстежень не проводили.',
                prescriptions='Навчальний приклад без призначень.',
                recommendations='Підготувати записи про зміни самопочуття до наступної консультації.',
            )
            MedicalConclusion.objects.filter(pk=conclusion.pk).update(created_at=visit.date + DURATION)
            created_conclusions += 1

        for offset in range(30):
            day = start + timedelta(days=offset)
            created_questions += self.seed_questions(doctor, patients, day, threads, options['defense'])

        stats = [get_doctor_work_stats(doctor, days, end_date=end) for days in (7, 30)]
        self.stdout.write(
            f'{start} – {end}: patients with completed visits={sum(bool(completed[p.pk]) for p in patients)}, '
            f'patients with questions={sum(bool(threads[p.pk]) for p in patients)}'
        )
        if not options['apply']:
            transaction.set_rollback(True)
        mode = 'Applied' if options['apply'] else 'DRY RUN OK'
        self.stdout.write(f'{mode}: new visits={created_visits}, new questions={created_questions}')
        self.stdout.write(f'Diaries: patients={len(patients)}, new conclusions={created_conclusions}, new records={created_records}')
        for period in stats:
            self.stdout.write(
                f"Overview {period['days']} days: visits={period['status_total']}, "
                f"questions={period['question_total']}"
            )

    def seed_questions(self, doctor, patients, day, threads, defense):
        n = day.toordinal()
        existing = set(Question.objects.filter(
            doctor=doctor, created_at__date=day,
        ).values_list('patient_id', flat=True))
        target = 2 + n % 3 if day.weekday() >= 5 else 4 + (n + n // 7) % 5
        if defense:
            target += 2
        count = 0
        offset = (n * 5) % len(patients)
        candidates = patients[offset:] + patients[:offset]
        candidates.sort(key=lambda patient: threads[patient.pk])
        for i, patient in enumerate(candidates):
            if len(existing) >= target:
                break
            if patient.pk in existing:
                continue
            received = timezone.make_aware(datetime.combine(day, time(8, 10))) + timedelta(
                minutes=len(existing) * 81 + n % 29,
            )
            if received > self.now:
                break
            _, question, answer = SCENARIOS[(n + i + n // 7) % len(SCENARIOS)]
            answered = received + timedelta(minutes=20 + (n + i * 13) % 47)
            status = 'closed' if (n + i) % 3 == 0 else 'answered'
            if answered > self.now or (day == self.now.date() and i % 3 == 0):
                status = 'new'
            thread = Question.objects.create(
                doctor=doctor, patient=patient, phone=patient.phone or '+380000000000',
                question=f'{question} (Демонстраційне звернення)', status=status,
                answered_at=answered if status != 'new' else None,
            )
            Question.objects.filter(pk=thread.pk).update(created_at=received)
            if status != 'new':
                reply = QuestionMessage.objects.create(question=thread, author=doctor, text=answer)
                QuestionMessage.objects.filter(pk=reply.pk).update(created_at=answered)
                if status == 'closed' and answered + DURATION <= self.now:
                    thanks = QuestionMessage.objects.create(
                        question=thread, author=patient, text='Дякую, питання вирішено!',
                    )
                    QuestionMessage.objects.filter(pk=thanks.pk).update(created_at=answered + DURATION)
            existing.add(patient.pk)
            threads[patient.pk] += 1
            count += 1
        return count

    def seed_diaries(self, patients, start, end):
        fields = (
            'temperature', 'heart_rate', 'spo2', 'pressure_systolic', 'pressure_diastolic',
            'blood_sugar', 'weight', 'sleep_hours', 'steps', 'water_intake', 'calories',
            'pain_level', 'energy_level',
        )
        dates = [
            start + timedelta(days=offset) for offset in range((end - start).days + 1)
        ]
        total = 0
        for patient in patients:
            current = HealthRecord.objects.filter(user=patient, is_active=True, date__date__range=(start, end))
            complete = current.filter(**{f'{field}__isnull': False for field in fields})
            existing_days = set(complete.dates('date', 'day'))
            for day in dates:
                if day in existing_days:
                    continue
                # Stable daily variation even when filling only a few missing dates.
                phase = day.toordinal() + patient.pk
                rng = Random(f'{patient.pk}:{day}')
                wave = round(5 + 3 * sin(phase / 3) + rng.uniform(-2, 2))
                baseline = patient.pk % 29
                HealthRecord.objects.create(
                    user=patient, date=min(self.now, timezone.make_aware(datetime.combine(day, time(7, 30)))),
                    well_being='Добре' if wave < 8 else 'Помірна втома',
                    temperature=round(rng.uniform(36.4, 36.9), 1),
                    heart_rate=68 + baseline % 8 + wave, spo2=rng.randint(97, 99),
                    pressure_systolic=111 + baseline % 7 + wave,
                    pressure_diastolic=70 + baseline % 5 + wave // 2 + rng.randint(-2, 2),
                    blood_sugar=round(rng.uniform(4.6, 5.5), 1),
                    weight=round(55 + baseline + 0.5 * sin(phase / 6) + rng.uniform(-0.2, 0.2), 1),
                    sleep_hours=round(rng.uniform(6, 8.8), 1), steps=rng.randint(3500, 12500),
                    water_intake=rng.randrange(1400, 2600, 50), calories=rng.randrange(1650, 2400, 10),
                    mood='good' if wave < 8 else 'okay',
                    pain_level=wave % 3, energy_level=5 + wave % 5,
                    complaints='Скарг немає.' if wave < 8 else 'Наприкінці дня відчувалася втома.',
                    comment=DIARY_MARKER,
                )
                total += 1
        return total

    def free_time(self, day, doctor, patient, index):
        slots = day['slots']
        if not slots:
            return None
        offset = (index * 4 + 2) % len(slots)
        for slot in slots[offset:] + slots[:offset]:
            if slot['is_booked']:
                continue
            when = timezone.make_aware(slot['datetime'])
            if when + DURATION > self.now:
                continue
            conflicts = Appointment.objects.filter(
                date__gt=when - DURATION, date__lt=when + DURATION,
            ).exclude(status='cancelled')
            if not conflicts.filter(doctor=doctor).exists() and not conflicts.filter(patient=patient).exists():
                return when
        return None
