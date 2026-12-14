from django.db import migrations, models


def split_full_name(apps, schema_editor):
    Profile = apps.get_model('users', 'Profile')
    for profile in Profile.objects.all():
        parts = (profile.full_name or '').split()
        if parts:
            profile.last_name = parts[0]
            profile.first_name = parts[1] if len(parts) > 1 else ''
            profile.middle_name = ' '.join(parts[2:]) if len(parts) > 2 else ''
            profile.save(update_fields=['last_name', 'first_name', 'middle_name'])


class Migration(migrations.Migration):

    dependencies = [
        ('users', '0003_teacher_group'),
    ]

    operations = [
        migrations.AddField(
            model_name='profile',
            name='last_name',
            field=models.CharField(blank=True, default='', max_length=100, verbose_name='Фамилия'),
        ),
        migrations.AddField(
            model_name='profile',
            name='first_name',
            field=models.CharField(blank=True, default='', max_length=100, verbose_name='Имя'),
        ),
        migrations.AddField(
            model_name='profile',
            name='middle_name',
            field=models.CharField(blank=True, default='', max_length=100, verbose_name='Отчество'),
        ),
        migrations.RunPython(split_full_name, migrations.RunPython.noop),
        migrations.RemoveField(
            model_name='profile',
            name='full_name',
        ),
    ]
