import random
from uuid import UUID, uuid4

from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth.decorators import login_required
from django.utils import timezone
from django.contrib import messages
from django.db import IntegrityError, transaction
from django.db.models import F

from .models import Discipline, Test, Question, AnswerOption, Attempt, Response, Favorite, PracticeAnswer
from users.models import Profile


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
    session_key = f'test_submission_{test.id}'
    now = timezone.now()
    pending = request.session.get(session_key)
    if request.method == 'POST':
        try:
            submission_id = UUID(request.POST.get('submission_id', ''))
        except ValueError:
            messages.error(request, 'Откройте тест заново, чтобы начать попытку.')
            return redirect('test_list')

        submitted = Attempt.objects.filter(user=request.user, test=test, submission_id=submission_id)
        if not pending or pending['id'] != str(submission_id):
            attempt = submitted.first()
            if attempt:
                return redirect('test_result', attempt_id=attempt.id)
            messages.error(request, 'Эта попытка больше не активна.')
            return redirect('test_list')

        if test.time_limit and now.timestamp() >= pending['started'] + test.time_limit * 60:
            attempt = submitted.first()
            if attempt:
                return redirect('test_result', attempt_id=attempt.id)
            request.session.pop(session_key, None)
            messages.error(request, 'Время попытки истекло.')
            return redirect('test_list')

        try:
            with transaction.atomic():
                attempt = Attempt.objects.create(
                    user=request.user, test=test, submission_id=submission_id, finished_at=now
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
                Profile.objects.filter(pk=profile.pk).update(total_score=F("total_score") + score)
        except IntegrityError:
            attempt = submitted.first()
            if attempt is None:
                raise
        return redirect('test_result', attempt_id=attempt.id)

    if not pending or Attempt.objects.filter(
        user=request.user, test=test, submission_id=pending['id'],
    ).exists():
        pending = request.session[session_key] = {'id': str(uuid4()), 'started': now.timestamp()}
    deadline_ms = int((pending['started'] + test.time_limit * 60) * 1000) if test.time_limit else 0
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
        'deadline_ms': deadline_ms,
        'submission_id': pending['id'],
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
