import csv

from django.db import transaction
from django.db.models import Count, F, Sum, Window
from django.db.models.functions import RowNumber
from django.http import HttpResponse, JsonResponse
from django.shortcuts import render, redirect, get_object_or_404
from django.contrib import messages
from django.urls import reverse
from django.views.decorators.http import require_POST

from .models import AnswerOption, Attempt, Question, Response, Test
from .similarity import similar_questions
from .forms import AnswerOptionFormSet, LectureQuizForm, QuestionForm, TestForm
from .lecture_quiz import LectureQuizError, generate_quiz
from users.models import Profile
from users.permissions import manager_required, admin_required


@manager_required
def manage_tests(request):
    tests = (
        Test.objects.select_related('discipline')
        .annotate(qcount=Count('questions'))
        .order_by('discipline__name', 'title')
    )
    return render(request, 'manage/manage_tests.html', {'tests': tests})


@manager_required
def manage_test_new(request):
    if request.method == 'POST':
        form = TestForm(request.POST)
        if form.is_valid():
            test = form.save()
            return redirect('manage_questions', test_id=test.id)
    else:
        form = TestForm()
    return render(request, 'manage/manage_test_form.html', {
        'form': form, 'title': 'Новый тест',
    })


@manager_required
def manage_generate_quiz(request):
    form = LectureQuizForm(request.POST, request.FILES) if request.method == 'POST' else LectureQuizForm()
    if request.method == 'POST' and form.is_valid():
        data = form.cleaned_data
        pdf = data['pdf']
        try:
            questions = generate_quiz(pdf, data['count'], data['difficulty'])
        except LectureQuizError as exc:
            form.add_error(None, str(exc))
        else:
            with transaction.atomic():
                test = Test.objects.create(title=data['title'], discipline=data['discipline'], archived=True)
                for text, explanation, options, correct, fragment, page, excerpt in questions:
                    reference = f'стр. {page}, отрывок №{fragment}'
                    question = Question.objects.create(
                        test=test, text=text,
                        explanation=f'{explanation}\n\nФрагмент лекции: {excerpt}',
                        source=f'{pdf.name[:200]} — {reference}',
                    )
                    AnswerOption.objects.bulk_create([
                        AnswerOption(question=question, text=option, is_correct=i == correct)
                        for i, option in enumerate(options)
                    ])
            messages.success(request, 'Черновик готов. Проверьте ответы и источники, затем снимите отметку «В архиве» в настройках теста.')
            return redirect('manage_questions', test_id=test.id)
    return render(request, 'manage/generate_quiz.html', {'form': form})


@manager_required
def manage_test_edit(request, test_id):
    test = get_object_or_404(Test, id=test_id)
    if request.method == 'POST':
        form = TestForm(request.POST, instance=test)
        if form.is_valid():
            form.save()
            return redirect('manage_tests')
    else:
        form = TestForm(instance=test)
    return render(request, 'manage/manage_test_form.html', {
        'form': form, 'title': 'Редактировать тест', 'test': test,
    })


@manager_required
def manage_test_delete(request, test_id):
    if request.method == 'POST':
        test = get_object_or_404(Test, id=test_id)
        test.archived = True
        test.save(update_fields=['archived'])
    return redirect('manage_tests')


@manager_required
def manage_questions(request, test_id):
    test = get_object_or_404(Test, id=test_id)
    questions = test.questions.prefetch_related('options')
    return render(request, 'manage/manage_questions.html', {
        'test': test, 'questions': questions,
    })


@manager_required
def manage_question_edit(request, question_id=None, test_id=None):
    if question_id:
        question = get_object_or_404(Question, id=question_id)
        test = question.test
    else:
        test = get_object_or_404(Test, id=test_id or request.GET.get('test'))
        question = Question(test=test)

    if request.method == 'POST':
        form = QuestionForm(request.POST, instance=question)
        formset = AnswerOptionFormSet(request.POST, instance=question)
        if form.is_valid() and formset.is_valid():
            with transaction.atomic():
                question = form.save()
                formset.instance = question
                formset.save()
            return redirect('manage_questions', test_id=test.id)
    else:
        form = QuestionForm(instance=question)
        formset = AnswerOptionFormSet(instance=question)

    return render(request, 'manage/manage_question_form.html', {
        'form': form, 'formset': formset, 'test': test, 'question': question,
    })


@manager_required
@require_POST
def manage_similar_questions(request):
    text = request.POST.get('text', '').strip()
    if not text or len(text) > 4000:
        return JsonResponse({'error': 'Введите текст вопроса длиной до 4000 символов.'}, status=400)

    questions = Question.objects.select_related('test').only('text', 'test__title').iterator()
    matches = similar_questions(text, questions)
    return JsonResponse({'matches': [
        {
            'text': question.text,
            'test_title': question.test.title,
            'url': reverse('manage_question_edit', args=[question.pk]),
        }
        for question in matches
    ]})


@manager_required
def manage_question_delete(request, question_id):
    if request.method == 'POST':
        question = get_object_or_404(Question, id=question_id)
        test_id = question.test_id
        question.delete()
        return redirect('manage_questions', test_id=test_id)
    return redirect('manage_tests')


def _student_rows():
    partition = [F('user_id'), F('test_id')]
    best_attempts = list(
        Attempt.objects
        .filter(user__is_staff=False, user__is_superuser=False)
        .exclude(user__username='Sva05052006')
        .exclude(user__groups__name='Преподаватели')
        .select_related('user__profile', 'test__discipline')
        .annotate(
            attempts_count=Window(Count('pk'), partition_by=partition),
            position=Window(
                RowNumber(),
                partition_by=partition,
                order_by=[F('score').desc(), F('finished_at').desc(nulls_last=True), F('pk').desc()],
            ),
        )
        .filter(position=1)
        .order_by('user__profile__last_name', 'user__profile__first_name', 'user_id', 'test_id')
    )
    legacy_weights = dict(
        Test.objects.filter(pk__in={a.test_id for a in best_attempts if a.review is None})
        .annotate(total=Sum('questions__weight', default=0))
        .values_list('pk', 'total')
    )
    rows = []
    for best in best_attempts:
        total_weight = best.review['total_weight'] if best.review is not None else legacy_weights[best.test_id]
        rows.append({
            'student': best.user,
            'test': best.test,
            'best': best,
            'total_weight': total_weight,
            'attempts_count': best.attempts_count,
            'passed': best.score >= (total_weight / 2 if total_weight else 1),
        })
    return rows


@manager_required
def teacher_dashboard(request):
    return render(request, 'teacher/dashboard.html', {'rows': _student_rows()})


@manager_required
def export_csv(request):
    response = HttpResponse(content_type='text/csv; charset=utf-8')
    response['Content-Disposition'] = 'attachment; filename="results.csv"'
    response.write('\ufeff')
    writer = csv.writer(response)
    writer.writerow([
        'Студент', 'ФИО', 'Группа', 'Тест',
        'Лучший балл', 'Максимум', 'Попыток', 'Прошёл',
    ])
    for row in _student_rows():
        profile = getattr(row['student'], 'profile', None)
        writer.writerow([
            row['student'].username,
            getattr(profile, 'full_name', '') or '',
            getattr(profile, 'group', '') or '',
            row['test'].title,
            row['best'].score,
            row['total_weight'],
            row['attempts_count'],
            'да' if row['passed'] else 'нет',
        ])
    return response


@admin_required
def manage_clear_stats(request):
    """Полная очистка статистики всех пользователей (только для админа)."""
    if request.method == 'POST':
        attempts_count = Attempt.objects.count()
        Attempt.objects.all().delete()
        Profile.objects.update(total_score=0)
        messages.success(
            request,
            f'Статистика очищена: удалено попыток — {attempts_count}, '
            f'баллы всех пользователей сброшены в 0.',
        )
        return redirect('manage_tests')

    return render(request, 'manage/clear_stats.html', {
        'attempts_count': Attempt.objects.count(),
        'responses_count': Response.objects.count(),
        'profiles_count': Profile.objects.exclude(total_score=0).count(),
    })
