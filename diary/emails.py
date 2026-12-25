from email.policy import default
from pathlib import Path

from django.conf import settings
from django.contrib.auth.tokens import default_token_generator
from django.core.mail import EmailMultiAlternatives
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_encode


class PasswordSetupEmail(EmailMultiAlternatives):
    def message(self, *, policy=default):
        message = super().message(policy=policy)
        html = message.get_body(preferencelist=('html',))
        logo_path = Path(__file__).parent / 'static' / 'diary' / 'images' / 'email-logo.png'
        html.add_related(logo_path.read_bytes(), maintype='image', subtype='png',
                         disposition='inline', cid='<smart-health-bridge-logo>')
        return message


def send_password_setup_email(user):
    send_password_email({
        'user': user,
        'uid': urlsafe_base64_encode(force_bytes(user.pk)),
        'token': default_token_generator.make_token(user),
        'protocol': settings.PROTOCOL,
        'domain': settings.DOMAIN,
    }, user.email, setup=True)


def send_password_email(context, recipient, *, from_email=None, setup=False):
    reset_path = reverse('password_reset_confirm', kwargs={
        'uidb64': context['uid'],
        'token': context['token'],
    })
    reset_url = f"{context['protocol']}://{context['domain']}{reset_path}"
    purpose = 'Встановлення пароля' if setup else 'Відновлення пароля'
    message = PasswordSetupEmail(
        subject=f'{purpose} для Smart Health Bridge',
        body=f'{purpose} для Smart Health Bridge. Відкрийте посилання:\n{reset_url}',
        from_email=from_email or settings.DEFAULT_FROM_EMAIL,
        to=[recipient],
    )
    message.attach_alternative(render_to_string('diary/registration/password_reset_email.html', {
        'user': context['user'], 'reset_url': reset_url, 'setup': setup, 'purpose': purpose,
    }), 'text/html')

    message.send()
