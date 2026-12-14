from users.permissions import is_admin, is_teacher, is_manager


def roles(request):
    user = request.user
    return {
        'is_admin': is_admin(user),
        'is_teacher': is_teacher(user),
        'is_manager': is_manager(user),
    }
