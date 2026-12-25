import re
from datetime import date

from django.core.management.base import BaseCommand
from django.db import transaction
from django.db.models import Q

from diary.models import UserProfile


TEST_PHONE = '+380000000000'
DOCTOR_GENDER = {
    'Іванов Іван Іванович': 'M',
    'Юлій Юліан Юліанович': 'M',
    'Коваль Анна Олександрівна': 'F',
    'Петров Петро Петрович': 'M',
}


class Command(BaseCommand):
    help = 'Fill missing contact and demographic fields in staging demo profiles.'

    def add_arguments(self, parser):
        parser.add_argument('--apply', action='store_true')

    @transaction.atomic
    def handle(self, *args, **options):
        synthetic = Q(user__username__startswith='demo_', user__email__endswith='@example.com')
        named_doctors = Q(role='doctor', username__in=DOCTOR_GENDER)
        profiles = UserProfile.objects.filter(
            synthetic | named_doctors, role__in=['patient', 'doctor'],
        ).select_related('doctor_profile', 'user').order_by('pk')
        changes = {'patient': 0, 'doctor': 0}
        for profile in profiles:
            doctor = getattr(profile, 'doctor_profile', None)
            contact = profile.phone
            if not re.fullmatch(r'\+380[0-9]{9}', contact):
                contact = doctor.phone if doctor and re.fullmatch(r'\+380[0-9]{9}', doctor.phone) else TEST_PHONE

            fields = {}
            if profile.phone != contact:
                fields['phone'] = contact
            if not profile.date_of_birth:
                base_year = 1970 if profile.role == 'doctor' else 1985
                fields['date_of_birth'] = date(base_year + profile.pk % 15, profile.pk % 12 + 1, profile.pk % 28 + 1)
            if not profile.gender:
                gender = DOCTOR_GENDER.get(profile.username)
                if not gender and profile.middle_name:
                    ending = profile.middle_name.casefold()
                    if ending.endswith(('івна', 'ївна')):
                        gender = 'F'
                    elif ending.endswith(('ович', 'йович')):
                        gender = 'M'
                if gender:
                    fields['gender'] = gender
            if not profile.middle_name and profile.username in DOCTOR_GENDER:
                fields['middle_name'] = profile.username.rsplit(' ', 1)[-1]
            if fields:
                UserProfile.objects.filter(pk=profile.pk).update(**fields)

            doctor_fields = {}
            if doctor:
                if not re.fullmatch(r'\+380[0-9]{9}', doctor.phone):
                    doctor_fields['phone'] = contact
                if not doctor.description.strip():
                    doctor_fields['description'] = (
                        f'Консультації за спеціальністю «{doctor.specialty}». '
                        'На прийомі можна обговорити самопочуття та попередні обстеження.'
                    )
                if doctor_fields:
                    type(doctor).objects.filter(pk=doctor.pk).update(**doctor_fields)
            if fields or doctor_fields:
                changes[profile.role] += 1

        if not options['apply']:
            transaction.set_rollback(True)
        mode = 'Applied' if options['apply'] else 'DRY RUN OK'
        self.stdout.write(f"{mode}: profiles updated, patients={changes['patient']}, doctors={changes['doctor']}")
