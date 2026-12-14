from django.db import models
from django.contrib.auth.models import User
from django.db.models.signals import post_save
from django.dispatch import receiver


class Profile(models.Model):
    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name='profile')
    avatar = models.ImageField(upload_to='avatars/', blank=True, null=True)
    last_name = models.CharField('Фамилия', max_length=100, blank=True, default='')
    first_name = models.CharField('Имя', max_length=100, blank=True, default='')
    middle_name = models.CharField('Отчество', max_length=100, blank=True, default='')
    group = models.CharField('Группа', max_length=50, blank=True, default='')
    institute = models.CharField('Институт', max_length=150, blank=True, default='')
    total_score = models.IntegerField(default=0)  # накопленные баллы

    @property
    def full_name(self):
        parts = [self.last_name, self.first_name, self.middle_name]
        return ' '.join(p for p in parts if p).strip()

    @property
    def short_name(self):
        return self.first_name or self.last_name or self.user.username

    def __str__(self):
        return self.full_name or self.user.username


@receiver(post_save, sender=User)
def create_profile(sender, instance, created, **kwargs):
    if created:
        Profile.objects.create(user=instance)
