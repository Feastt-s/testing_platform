import random

from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth.decorators import login_required
from django.utils import timezone
from django.contrib.auth.models import User
from django.db.models import Count, Avg

from .models import Discipline, Test, Question, AnswerOption, Attempt, Response, Favorite, PracticeAnswer
from users.models import Profile
from users.forms import ProfileForm

MAX_SCORE_TARGET = 800


def home(request):
    return render(request, 'home.html')


def test_list(request):
    disciplines = Discipline.objects.prefetch_related('tests').all()
    favorites = set()
    if request.user.is_authenticated:
        favorites = set(
            Favorite.objects.filter(user=request.user).values_list('test_id', flat=True)
        )
    return render(request, 'tests/test_list.html', {
        'disciplines': disciplines,
        'favorites': favorites,
    })


@login_required
def start_test(request, test_id):
    test = get_object_or_404(Test, id=test_id)
    if request.method == 'POST':
        attempt = Attempt.objects.create(
            user=request.user, test=test, finished_at=timezone.now()
        )
        score = 0
        for question in test.questions.prefetch_related('options'):
            selected_ids = request.POST.getlist(f'q{question.id}')
            selected_set = {int(i) for i in selected_ids if str(i).isdigit()}
            selected = list(question.options.filter(id__in=selected_set))
            correct_ids = set(
                question.options.filter(is_correct=True).values_list('id', flat=True)
            )
            is_correct = bool(selected_set) and selected_set == correct_ids
            if is_correct:
                score += question.weight
            response = Response.objects.create(
                attempt=attempt,
                question=question,
                selected_option=selected[0] if selected else None,
                is_correct=is_correct,
            )
            response.selected_options.set(selected)

        attempt.score = score
        attempt.save(update_fields=['score'])
        profile, _ = Profile.objects.get_or_create(user=request.user)
        profile.total_score += score
        profile.save()
        return redirect('test_result', attempt_id=attempt.id)

    questions = list(test.questions.prefetch_related('options'))
    if test.shuffle_questions:
        random.shuffle(questions)
    question_data = []
    for question in questions:
        options = list(question.options.all())
        if test.shuffle_options:
            random.shuffle(options)
        question_data.append({
            'question': question,
            'options': options,
            'multiple': question.multiple,
        })
    return render(request, 'tests/test_pass.html', {
        'test': test,
        'question_data': question_data,
    })


@login_required
def test_result(request, attempt_id):
    attempt = get_object_or_404(Attempt, id=attempt_id, user=request.user)
    questions = list(attempt.test.questions.all())
    responses = list(
        attempt.responses.select_related('question')
        .prefetch_related('selected_options', 'question__options')
        .order_by('question_id')
    )
    context = {
        'attempt': attempt,
        'responses': responses,
        'question_count': len(questions),
        'correct_count': sum(1 for r in responses if r.is_correct),
        'total_weight': sum(q.weight for q in questions),
    }
    return render(request, 'tests/test_result.html', context)


@login_required
def toggle_favorite(request, test_id):
    test = get_object_or_404(Test, id=test_id)
    favorite, created = Favorite.objects.get_or_create(user=request.user, test=test)
    if not created:
        favorite.delete()
    nxt = request.POST.get('next', 'test_list')
    if not nxt.startswith('/'):
        nxt = 'test_list'
    return redirect(nxt)


@login_required
def favorites_view(request):
    favorites = Favorite.objects.filter(user=request.user).select_related(
        'test', 'test__discipline'
    )
    return render(request, 'tests/favorites.html', {'favorites': favorites})


def _mistake_question_ids(user):
    wrong = set(
        Response.objects.filter(attempt__user=user, is_correct=False)
        .values_list('question_id', flat=True)
    )
    correct = set(
        Response.objects.filter(attempt__user=user, is_correct=True)
        .values_list('question_id', flat=True)
    )
    resolved = set(
        PracticeAnswer.objects.filter(user=user).values_list('question_id', flat=True)
    )
    return wrong - correct - resolved


@login_required
def mistakes_view(request):
    qids = _mistake_question_ids(request.user)
    questions = (
        Question.objects.filter(id__in=qids)
        .select_related('test', 'test__discipline')
        .prefetch_related('options')
        .order_by('test__title', 'id')
    )
    return render(request, 'tests/mistakes.html', {'questions': questions})


@login_required
def practice_view(request):
    qids = _mistake_question_ids(request.user)
    questions = list(
        Question.objects.filter(id__in=qids).prefetch_related('options').order_by('id')
    )
    if not questions:
        return redirect('mistakes')

    if request.method == 'POST':
        results = []
        correct_count = 0
        for question in questions:
            selected_ids = request.POST.getlist(f'q{question.id}')
            selected_set = {int(i) for i in selected_ids if str(i).isdigit()}
            correct_ids = set(
                question.options.filter(is_correct=True).values_list('id', flat=True)
            )
            is_correct = bool(selected_set) and selected_set == correct_ids
            if is_correct:
                correct_count += 1
                PracticeAnswer.objects.get_or_create(
                    user=request.user, question=question
                )
            all_options = list(question.options.all())
            results.append({
                'question': question,
                'selected': [o for o in all_options if o.id in selected_set],
                'correct_options': [o for o in all_options if o.is_correct],
                'is_correct': is_correct,
            })
        return render(request, 'tests/practice.html', {
            'done': True,
            'results': results,
            'correct_count': correct_count,
            'total': len(questions),
        })

    question_data = []
    for question in questions:
        question_data.append({
            'question': question,
            'options': list(question.options.all()),
            'multiple': question.multiple,
        })
    return render(request, 'tests/practice.html', {'done': False, 'question_data': question_data})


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
        total_weight = sum(q.weight for q in test.questions.all())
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
