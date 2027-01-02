from django.db.models.signals import post_save
from django.dispatch import receiver
from django.contrib.auth.models import User
from .emails import send_password_setup_email
from .models import UserProfile, DoctorProfile


@receiver(post_save, sender=User)
def create_user_profile(sender, instance, created, raw=False, **kwargs):
    """Автоматично створює UserProfile при створенні User"""
    if raw:       
        return    
    if created:
        # Роль — з форми (якщо є) або за замовчуванням
        role = getattr(instance, '_pending_role', None)
        
        if role is None:
            if instance.is_superuser or instance.is_staff:
                role = 'admin'
            else:
                role = 'patient'
        
        # Формуємо ПІБ
        full_name = f"{instance.last_name} {instance.first_name}".strip()
        if not full_name:
            full_name = instance.username
        
        profile = UserProfile.objects.create(
            user=instance,
            username=full_name,
            gender=getattr(instance, '_pending_gender', ''),
            role=role,
        )
        
        # Для лікаря — створити DoctorProfile
        if role == 'doctor':
            DoctorProfile.objects.create(
                user=profile,
                specialty='Терапевт',
                year_of_experience=0,
                phone='',
            )


@receiver(post_save, sender=User)
def notify_password_setup(sender, instance, created, raw=False, **kwargs):
    """Надсилає лист при створенні User без пароля"""
    if raw:
        return
    if created and not instance.is_staff and not instance.has_usable_password():
        send_password_setup_email(instance)
