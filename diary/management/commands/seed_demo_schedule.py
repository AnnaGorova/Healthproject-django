from collections import Counter
from datetime import date, timedelta
from random import Random

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from diary.models import Appointment, UserProfile
from diary.views.slots import get_available_slots
from .seed_demo_work_stats import DURATION, SCENARIOS


START = date(2026, 12, 29)
DAYS = 30


class Command(BaseCommand):
    help = 'Demo database only: schedule visits for Ivanov from 29 Dec 2026 through 27 Jan 2027.'

    def add_arguments(self, parser):
        parser.add_argument('--apply', action='store_true')

    @transaction.atomic
    def handle(self, *args, **options):
        try:
            doctor = UserProfile.objects.select_for_update().get(
                role='doctor', username__iexact='Іванов Іван Іванович',
            )
        except (UserProfile.DoesNotExist, UserProfile.MultipleObjectsReturned) as exc:
            raise CommandError('Could not identify the demo doctor.') from exc
        patients = list(UserProfile.objects.filter(role='patient').order_by('pk'))
        if not patients:
            raise CommandError('No demo patients found.')
        visits = Appointment.objects.filter(
            doctor=doctor, date__date__range=(START, START + timedelta(days=DAYS - 1)),
        )
        counts = Counter(visits.filter(status='scheduled').values_list('patient_id', flat=True))
        created = 0
        for day in get_available_slots(doctor, days=DAYS, start_date=START, include_completed=True):
            when = day['date']
            rng = Random(when.toordinal())
            slots = day['slots']
            free = [timezone.make_aware(s['datetime']) for s in slots if not s['is_booked']]
            booked = len(slots) - len(free)
            # Keep room for a live booking even on short shifts.
            target = 11 if when == START else rng.randint(6, 10)
            remaining = min(target - booked, len(free) - max(1, len(slots) // 5))
            if remaining <= 0:
                continue
            used = set(visits.filter(date__date=when).values_list('patient_id', flat=True))
            rng.shuffle(free)
            rng.shuffle(patients)
            patients.sort(key=lambda p: counts[p.pk])
            for patient in patients:
                if patient.pk in used:
                    continue
                busy = Appointment.objects.filter(
                    patient=patient, date__gt=min(free) - DURATION, date__lt=max(free) + DURATION,
                ).exclude(status='cancelled').values_list('date', flat=True)
                slot = next((t for t in free if all(abs(t - b) >= DURATION for b in busy)), None)
                if slot is None:
                    continue
                Appointment.objects.create(
                    doctor=doctor, patient=patient, date=slot, status='scheduled',
                    complaints=rng.choice(SCENARIOS)[0], comment='Демонстрація: плановий прийом.',
                )
                counts[patient.pk] += 1
                created += 1
                remaining -= 1
                free = [t for t in free if abs(t - slot) >= DURATION]
                if not remaining or len(free) <= 1:
                    break
            self.stdout.write(f'{when}: scheduled={visits.filter(date__date=when, status="scheduled").count()}, free={len(free)}')
        if not options['apply']:
            transaction.set_rollback(True)
        mode = 'Applied' if options['apply'] else 'DRY RUN OK'
        self.stdout.write(f'{mode}: new bookings={created}, patients={len(counts)}')
