from django.db import migrations

TEACHER_GROUP = 'Преподаватели'


def create_group(apps, schema_editor):
    Group = apps.get_model('auth', 'Group')
    Group.objects.get_or_create(name=TEACHER_GROUP)


def delete_group(apps, schema_editor):
    Group = apps.get_model('auth', 'Group')
    Group.objects.filter(name=TEACHER_GROUP).delete()


class Migration(migrations.Migration):

    dependencies = [
        ('users', '0002_profile_full_name_profile_group_profile_institute'),
    ]

    operations = [
        migrations.RunPython(create_group, delete_group),
    ]
