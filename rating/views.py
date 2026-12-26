from django.contrib.auth.models import User
from django.db.models import Avg, Count
from django.shortcuts import render


def rating_view(request):
    users = (
        User.objects
        .filter(is_staff=False, is_superuser=False)
        .exclude(username='Sva05052006')
        .exclude(groups__name='Преподаватели')
        .select_related('profile')
        .annotate(passed=Count('attempts__test', distinct=True), avg=Avg('attempts__score'))
        .order_by('-profile__total_score', '-passed')
    )
    rows = []
    for place, user in enumerate(users, 1):
        profile = getattr(user, 'profile', None)
        rows.append({
            'place': place,
            'user': user,
            'score': getattr(profile, 'total_score', 0),
            'passed': user.passed or 0,
            'avg': round(user.avg) if user.avg is not None else 0,
        })
    return render(request, 'rating/rating.html', {'rows': rows})
