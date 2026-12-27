from datetime import date, datetime, time, timedelta
from io import StringIO
from unittest.mock import patch

from django.contrib.auth.models import User
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from .forms import HealthRecordForm

from .models import Appointment, HealthRecord, ICD10Code, MedicalConclusion, Question, QuestionMessage, Schedule


class MeasurementInputTests(TestCase):
    def test_glucose_precision(self):
        for value in ('4,91', '4.91'):
            form = HealthRecordForm(dict(record_day=timezone.localdate(), blood_sugar=value))
            self.assertIn('blood_sugar', form.errors)
        form = HealthRecordForm(instance=HealthRecord(blood_sugar=4.8 + 0.1))
        self.assertEqual(form['blood_sugar'].value(), 4.9)

    def test_create_and_edit_with_both_separators(self):
        patient = User.objects.create(username='measurement_patient').userprofile
        record = None
        for separator, temperature in [(',', 36.6), ('.', 37.1), (',', 39.5)]:
            values = dict(temperature=temperature, blood_sugar=5.2, weight=65.7, sleep_hours=7.5)
            data = {key: str(value).replace('.', separator) for key, value in values.items()}
            form = HealthRecordForm(dict(data, record_day=timezone.localdate()), instance=record)
            self.assertTrue(form.is_valid(), form.errors)
            record = form.save(commit=False)
            record.user = patient
            record.save()
            record.refresh_from_db()
            for name, value in values.items():
                self.assertEqual(getattr(record, name), value)
                self.assertIn('inputmode="decimal"', str(form[name]))
                self.assertIn('type="text"', str(form[name]))
        self.assertEqual(HealthRecord.objects.count(), 1)
        self.assertEqual(record.temperature_risk, 'red')

    def test_invalid_values_still_rejected(self):
        for value in ('36,6.1', '36,,6', 'abc', '100,0', '29.9'):
            form = HealthRecordForm({'record_day': timezone.localdate(), 'temperature': value})
            self.assertIn('temperature', form.errors)
            self.assertFalse(form.non_field_errors())


@override_settings(STORAGES={'staticfiles': {'BACKEND': 'django.contrib.staticfiles.storage.StaticFilesStorage'}})
class RescheduleTests(TestCase):
    def setUp(self):
        self.now = timezone.make_aware(datetime(2026, 12, 26, 13, 47))
        clock = patch('django.utils.timezone.now', return_value=self.now)
        clock.start()
        self.addCleanup(clock.stop)
        user = User.objects.create(username='test_patient')
        self.client.force_login(user)
        session = self.client.session
        session.set_expiry(30 * 86400)
        session.save()
        self.doctor = User.objects.create(username='test_doctor').userprofile
        self.doctor.role = 'doctor'
        self.doctor.save()
        self.old = Appointment.objects.create(
            doctor=self.doctor, patient=user.userprofile, complaints='Контроль тиску',
            date=timezone.make_aware(datetime(2027, 1, 14, 16, 30)),
        )
        self.url = reverse('reschedule_appointment', args=[self.old.pk])
        self.data = {'date': '2027-01-15', 'time': '10:00', 'complaints': self.old.complaints}

    def test_patient_notice_after_appointment_ends(self):
        for minutes in (60, -15, -30, -31):
            with self.subTest(minutes=minutes):
                self.old.date = self.now + timedelta(minutes=minutes)
                self.old.save()
                page = self.client.get(reverse('my_appointments'), {'status': 'all'})
                if minutes < -30:
                    self.assertContains(page, 'Очікується висновок лікаря')
                    self.assertNotContains(page, 'Перенесення та скасування вже недоступні')
                else:
                    self.assertNotContains(page, 'Очікується висновок лікаря')
                    self.assertContains(page, 'Перенесення та скасування вже недоступні')

    def test_elapsed_visit_moves_only_for_patient(self):
        self.old.date = self.now - timedelta(hours=1)
        self.old.save()
        url = reverse('my_appointments')
        active = self.client.get(url)
        self.assertNotContains(active, f'id="appointment-{self.old.pk}"')
        self.assertEqual(active.context['counts'], dict(total=1, scheduled=0, completed=1, cancelled=0))
        completed = self.client.get(url, {'status': 'completed'})
        self.assertContains(completed, 'Очікується висновок лікаря')
        self.assertContains(completed, 'Час минув')
        self.client.force_login(self.doctor.user)
        doctor = self.client.get(reverse('doctor_appointments'))
        self.assertContains(doctor, 'Минув, очікує висновку')

    def test_no_overdue_notice_for_cancelled_or_completed_visits(self):
        self.old.date = self.now - timedelta(days=1)
        for status in ('cancelled', 'completed'):
            with self.subTest(status=status):
                self.old.status = status
                self.old.save()
                page = self.client.get(reverse('my_appointments'), {'status': status})
                self.assertContains(page, f'id="appointment-{self.old.pk}"')
                self.assertNotContains(page, 'Очікується висновок лікаря')

    def test_open_filter_confirm_and_repeat(self):
        for query in ({}, {'start_date': '15.01.2027'}):
            response = self.client.get(self.url, query)
            self.assertContains(response, 'Підтвердити перенесення')
            self.assertContains(response, self.old.complaints)
            self.old.refresh_from_db()
            self.assertEqual(self.old.status, 'scheduled')
        self.client.post(self.url, self.data)
        self.old.refresh_from_db()
        self.assertEqual(self.old.status, 'cancelled')
        self.assertEqual(self.old.cancelled_by, self.old.patient)
        response = self.client.post(self.url, self.data, follow=True)
        self.assertContains(response, 'Цей запис уже не активний')
        new = Appointment.objects.get(status='scheduled')
        self.assertEqual(timezone.localtime(new.date).strftime('%Y-%m-%d %H:%M'), '2027-01-15 10:00')
        self.assertEqual(new.complaints, self.old.complaints)

    def test_unavailable_slot_keeps_original(self):
        for value in ('16:30', '07:00'):
            self.client.post(self.url, {'date': '2027-01-14', 'time': value})
            self.old.refresh_from_db()
            self.assertEqual(self.old.status, 'scheduled')
            self.assertEqual(Appointment.objects.count(), 1)

    def test_recheck_deadline_when_submitting(self):
        with patch('django.utils.timezone.now', return_value=timezone.make_aware(datetime(2027, 1, 13, 16, 30))):
            self.assertEqual(self.client.get(self.url).status_code, 200)
        with patch('django.utils.timezone.now', return_value=timezone.make_aware(datetime(2027, 1, 13, 16, 31))):
            response = self.client.post(self.url, self.data, follow=True)
            self.assertContains(response, 'щонайменше 24 години')
            self.old.refresh_from_db()
            self.assertEqual(self.old.status, 'scheduled')


class MonthlyDemoTests(TestCase):
    def setUp(self):
        doctor = User.objects.create(username='doctor').userprofile
        doctor.username = 'Іванов Іван Іванович'
        doctor.role = 'doctor'
        doctor.save()
        self.patient = User.objects.create(username='patient').userprofile
        self.patient.username = 'Olga Ivanova'
        self.patient.save()
        ICD10Code.objects.create(code='Z00.0', name='Огляд')

    def seed(self, apply):
        call_command('seed_demo_work_stats', create_patients=True, apply=apply, stdout=StringIO())

    def test_future_schedule(self):
        doctor = User.objects.get(username='doctor').userprofile
        User.objects.create(username='second_patient')
        short = date(2027, 1, 2)
        off = date(2027, 1, 1)
        Schedule.objects.create(doctor=doctor, date=short, start_time=time(10), end_time=time(11))
        Schedule.objects.create(doctor=doctor, date=off, is_day_off=True)
        existing = Appointment.objects.create(
            doctor=doctor, patient=self.patient, status='completed',
            date=timezone.make_aware(datetime(2026, 12, 29, 10)),
        )
        with patch('django.utils.timezone.now', return_value=timezone.make_aware(datetime(2026, 12, 25, 10))):
            call_command('seed_demo_schedule', stdout=StringIO())
            self.assertEqual(Appointment.objects.count(), 1)
            call_command('seed_demo_schedule', apply=True, stdout=StringIO())
            count = Appointment.objects.count()
            call_command('seed_demo_schedule', apply=True, stdout=StringIO())
            self.assertEqual(Appointment.objects.count(), count)
        visits = Appointment.objects.exclude(pk=existing.pk)
        self.assertFalse(visits.exclude(status='scheduled').exists())
        self.assertEqual(visits.filter(date__date=short).count(), 1)
        self.assertFalse(visits.filter(date__date=off).exists())
        self.assertFalse(visits.filter(date=existing.date).exists())
        self.assertEqual(visits.dates('date', 'day').last(), date(2027, 1, 27))
        self.assertFalse(MedicalConclusion.objects.exists())

    def test_preview_rolls_back(self):
        self.seed(False)
        self.assertEqual(User.objects.count(), 2)
        self.assertFalse(HealthRecord.objects.exists())
        self.assertFalse(Appointment.objects.exists())
        self.assertFalse(Question.objects.exists())

    def test_defense_includes_other_patients_and_ends_on_december_29(self):
        other = User.objects.create(username='another_patient').userprofile
        with patch('django.utils.timezone.now', return_value=timezone.make_aware(datetime(2026, 12, 25, 10))):
            for _ in range(2):
                call_command('seed_demo_work_stats', defense=True, apply=True, stdout=StringIO())
                for patient in (self.patient, other):
                    records = HealthRecord.objects.filter(user=patient)
                    self.assertEqual(records.count(), 30)
                    dates = records.dates('date', 'day')
                    self.assertEqual(dates.first(), date(2026, 11, 30))
                    self.assertEqual(dates.last(), date(2026, 12, 29))
                    self.assertEqual(Question.objects.filter(patient=patient).count(), 30)
                    self.assertTrue(MedicalConclusion.objects.filter(patient=patient).exists())
                    self.assertTrue(Appointment.objects.filter(patient=patient, date__date=date(2026, 12, 29)).exists())

    def test_rolling_month_and_repeat(self):
        now = timezone.make_aware(datetime(2027, 1, 12, 15, 30))
        models = (HealthRecord, Appointment, MedicalConclusion, Question, QuestionMessage)
        with patch('django.utils.timezone.now', return_value=now):
            self.seed(True)
            counts = [model.objects.count() for model in models]
            self.assertTrue(all(counts))
            self.assertEqual(HealthRecord.objects.filter(user=self.patient).dates('date', 'day').count(), 30)
            self.assertEqual(Question.objects.dates('created_at', 'day').count(), 30)
            self.assertFalse(Appointment.objects.filter(status='completed', conclusion__isnull=True).exists())
            self.assertFalse(Appointment.objects.filter(status='cancelled', conclusion__isnull=False).exists())
            for model in models:
                field = 'date' if model in (HealthRecord, Appointment) else 'created_at'
                self.assertFalse(model.objects.filter(**{f'{field}__gt': now}).exists())
            self.seed(True)
            self.assertEqual(counts, [model.objects.count() for model in models])
