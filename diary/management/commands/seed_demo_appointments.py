from datetime import date, timedelta

from django.contrib.auth.models import User
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from diary.models import Appointment, ICD10Code, MedicalConclusion, UserProfile
from diary.views.slots import get_available_slots


PATIENT_NAMES = (
    ('Марія', 'Калина', 'F'),
    ('Олена', 'Верба', 'F'),
    ('Наталія', 'Левицька', 'F'),
    ('Ірина', 'Сонячна', 'F'),
    ('Софія', 'Малиновська', 'F'),
    ('Андрій', 'Ясен', 'M'),
    ('Максим', 'Діброва', 'M'),
    ('Олексій', 'Клен', 'M'),
    ('Богдан', 'Литовченко', 'M'),
    ('Тарас', 'Горобець', 'M'),
)


class Command(BaseCommand):
    help = 'Prepare synthetic appointments and conclusions in the staging database.'

    def add_arguments(self, parser):
        parser.add_argument('--start', type=date.fromisoformat)
        parser.add_argument('--apply', action='store_true')

    @transaction.atomic
    def handle(self, *args, **options):
        start = options['start'] or timezone.localdate()
        if start < timezone.localdate():
            raise CommandError('Choose today or a future start date.')

        doctors = list(UserProfile.objects.filter(role='doctor', user__is_active=True).order_by('pk'))
        ivanovs = [
            doctor for doctor in doctors
            if sorted(doctor.username.casefold().replace('и', 'і').split())
            == sorted('іванов іван івановіч'.split())
        ]
        if len(ivanovs) != 1:
            raise CommandError('Could not uniquely identify the active demo doctor Ivan Ivanov.')
        ivanov = ivanovs[0]
        try:
            olga = UserProfile.objects.get(role='patient', username__iexact='Olga Ivanova')
        except (UserProfile.DoesNotExist, UserProfile.MultipleObjectsReturned) as exc:
            raise CommandError(f'Missing or ambiguous demo reference: {exc}') from exc
        code = ICD10Code.objects.filter(code='Z09').first()
        if code is None:
            # The existing staging demo fixture uses this catalog row for a general exam.
            code = ICD10Code.objects.filter(pk=17092).first()
        if code is None:
            raise CommandError('No ICD-10 entry for the demo conclusion is available.')
        patients = []
        created_patients = 0
        for index, (first, last, gender) in enumerate(PATIENT_NAMES, start=1):
            login = f'demo_schedule_patient_{index:02d}'
            email = f'{login}@example.com'
            user = User.objects.filter(username=login).first()
            created = user is None
            if created:
                user = User(username=login, first_name=first, last_name=last, email=email)
                user.set_unusable_password()
                # As with loaddata, create the profile explicitly and suppress setup emails.
                user.save_base(raw=True, force_insert=True)
            if user.email != email or user.has_usable_password() or user.is_staff or user.is_superuser:
                raise CommandError(f'Unexpected account already uses {login}.')
            profile, _ = UserProfile.objects.get_or_create(
                user=user, defaults={'username': f'{last} {first}', 'role': 'patient', 'gender': gender},
            )
            if profile.role != 'patient':
                raise CommandError(f'Unexpected role for {login}.')
            patients.append(profile)
            created_patients += created

        now = timezone.now()
        duration = timedelta(minutes=30)
        visits = Appointment.objects.filter(
            doctor=ivanov, patient=olga, status__in=['scheduled', 'completed'],
            date__lte=now - duration, conclusion__isnull=True,
        )
        conclusions = 0
        for visit in visits:
            MedicalConclusion.objects.create(
                appointment=visit, doctor=ivanov, patient=olga, icd10=code,
                complaints='Навчальний приклад контрольного прийому.',
                objective_data='Демонстраційний запис для перегляду форми висновку.',
                diagnosis=f'{code.name} (навчальний приклад).',
                prescriptions='У навчальному прикладі призначення відсутні.',
                recommendations='На наступному прийомі переглянути записи щоденника.',
            )
            if visit.status != 'completed':
                visit.status = 'completed'
                visit.save(update_fields=['status'])
            conclusions += 1

        created_visits = 0
        for doctor in doctors:
            for day in get_available_slots(doctor, days=7, start_date=start, include_completed=True):
                pool = patients.copy()
                if doctor == ivanov and not Appointment.objects.filter(
                    patient=olga, doctor=doctor, date__date=day['date'],
                    status='scheduled',
                ).exists():
                    pool.insert(0, olga)
                limit = 3 if doctor == ivanov else 2
                scheduled = Appointment.objects.filter(
                    doctor=doctor, date__date=day['date'], status='scheduled',
                    comment='Демонстраційний прийом для захисту.',
                ).count()
                for slot in day['slots']:
                    if scheduled >= limit or not pool:
                        break
                    when = timezone.make_aware(slot['datetime'])
                    if slot['is_booked'] or Appointment.objects.filter(
                        doctor=doctor, status__in=['scheduled', 'completed'],
                        date__gt=when - duration, date__lt=when + duration,
                    ).exists():
                        continue
                    busy = set(Appointment.objects.filter(
                        patient__in=pool, status__in=['scheduled', 'completed'],
                        date__gt=when - duration, date__lt=when + duration,
                    ).values_list('patient_id', flat=True))
                    patient = next((profile for profile in pool if profile.pk not in busy), None)
                    if patient is None:
                        continue
                    Appointment.objects.create(
                        doctor=doctor, patient=patient, date=when,
                        complaints='Планова консультація та огляд записів щоденника.',
                        comment='Демонстраційний прийом для захисту.',
                    )
                    pool.remove(patient)
                    scheduled += 1
                    created_visits += 1

        if not options['apply']:
            transaction.set_rollback(True)
        mode = 'Applied' if options['apply'] else 'DRY RUN OK'
        self.stdout.write(f'{mode}: patients={created_patients}, visits={created_visits}, '
                          f'conclusions={conclusions}, doctors={len(doctors)}')
