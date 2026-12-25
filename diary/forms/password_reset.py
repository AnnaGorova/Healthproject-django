import logging

from django.contrib.auth.forms import PasswordResetForm, SetPasswordForm
from django.utils import translation

from ..emails import send_password_email


logger = logging.getLogger(__name__)


class BrandedPasswordResetForm(PasswordResetForm):
    def send_mail(self, subject_template_name, email_template_name, context, from_email,
                  to_email, html_email_template_name=None):
        try:
            send_password_email(context, to_email, from_email=from_email)
        except Exception:
            logger.exception('Failed to send password reset email for user %s', context['user'].pk)


class CabinetSetPasswordForm(SetPasswordForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        labels = {'new_password1': 'Новий пароль', 'new_password2': 'Повторіть пароль'}
        for name, label in labels.items():
            self.fields[name].label = label
            self.fields[name].help_text = ''

    def full_clean(self):
        with translation.override('uk'):
            super().full_clean()
