from django.contrib.auth.decorators import login_required
from django.contrib.auth.models import User
from django.shortcuts import get_object_or_404

from tests.models import Response
from .forms import ProfileForm
from .models import Profile

from django.shortcuts import render, redirect
from django.contrib.auth import login, logout
from django.contrib.auth.forms import AuthenticationForm
from .forms import RegisterForm


def register_view(request):
    if request.method == 'POST':
        form = RegisterForm(request.POST)
        if form.is_valid():
            user = form.save()
            login(request, user)
            return redirect('home')
    else:
        form = RegisterForm()
    return render(request, 'users/register.html', {'form': form})


def login_view(request):
    if request.method == 'POST':
        form = AuthenticationForm(data=request.POST)
        if form.is_valid():
            user = form.get_user()
            login(request, user)
            return redirect('home')
    else:
        form = AuthenticationForm()
    return render(request, 'users/login.html', {'form': form})


def logout_view(request):
    logout(request)
    return redirect('login')


def _profile_context(user_obj):
    attempts = list(user_obj.attempts.select_related('test').order_by('finished_at'))
    profile, _ = Profile.objects.get_or_create(user=user_obj)
    total_score = profile.total_score
    passed_count = len(attempts)
    avg_score = round(sum(a.score for a in attempts) / passed_count) if passed_count else 0

    better = (
        User.objects
        .filter(is_staff=False, is_superuser=False)
        .exclude(username='Sva05052006')
        .exclude(groups__name='Преподаватели')
        .filter(profile__total_score__gt=total_score)
        .count()
    )
    rank = better + 1

    chart_labels = [
        a.finished_at.strftime('%d.%m') if a.finished_at else ''
        for a in attempts
    ]
    chart_scores = [a.score for a in attempts]

    disc_stats = {}
    responses = Response.objects.filter(attempt__user=user_obj).select_related(
        'question__test__discipline'
    )
    for r in responses:
        name = r.question.test.discipline.name
        disc_stats.setdefault(name, {'correct': 0, 'incorrect': 0})
        disc_stats[name]['correct' if r.is_correct else 'incorrect'] += 1

    test_groups = []
    by_test = {}
    for a in attempts:
        by_test.setdefault(a.test, []).append(a)
    for test, atts in by_test.items():
        ordered = sorted(atts, key=lambda x: x.finished_at or x.started_at, reverse=True)
        best = max(atts, key=lambda x: x.score)
        total_weight = best.review['total_weight'] if best.review else sum(q.weight for q in test.questions.all())
        test_groups.append({
            'test': test,
            'attempts': ordered,
            'best': best,
            'count': len(atts),
            'total_weight': total_weight,
            'last': ordered[0],
        })
    test_groups.sort(key=lambda g: g['last'].finished_at or g['last'].started_at, reverse=True)

    return {
        'profile_user': user_obj,
        'profile': profile,
        'attempts': attempts,
        'test_groups': test_groups,
        'total_score': total_score,
        'passed_count': passed_count,
        'avg_score': avg_score,
        'rank': rank,
        'chart_labels': chart_labels,
        'chart_scores': chart_scores,
        'disc_labels': list(disc_stats.keys()),
        'disc_correct': [v['correct'] for v in disc_stats.values()],
        'disc_incorrect': [v['incorrect'] for v in disc_stats.values()],
    }


@login_required
def profile_view(request):
    context = _profile_context(request.user)
    context['is_own'] = True
    return render(request, 'users/profile.html', context)


def public_profile(request, user_id):
    user_obj = get_object_or_404(User, id=user_id)
    context = _profile_context(user_obj)
    context['is_own'] = request.user.is_authenticated and request.user == user_obj
    return render(request, 'users/profile.html', context)


@login_required
def edit_profile(request):
    profile, _ = Profile.objects.get_or_create(user=request.user)
    if request.method == 'POST':
        form = ProfileForm(request.POST, instance=profile)
        if form.is_valid():
            form.save()
            return redirect('profile')
    else:
        form = ProfileForm(instance=profile)
    return render(request, 'users/edit_profile.html', {'form': form})
