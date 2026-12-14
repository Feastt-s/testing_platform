from django.contrib.auth.decorators import user_passes_test

TEACHER_GROUP = 'Преподаватели'


def is_admin(user):
    return bool(user.is_authenticated and (user.is_staff or user.is_superuser))


def is_teacher(user):
    return bool(
        user.is_authenticated
        and user.groups.filter(name=TEACHER_GROUP).exists()
    )


def is_manager(user):
    return is_admin(user) or is_teacher(user)


def manager_required(view_func):
    """Доступ только для преподавателей и администраторов."""
    return user_passes_test(is_manager, login_url='login')(view_func)


def admin_required(view_func):
    """Доступ только для администраторов."""
    return user_passes_test(is_admin, login_url='login')(view_func)
