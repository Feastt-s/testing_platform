import csv

from django.db import transaction
from django.db.models import Count
from django.http import HttpResponse
from django.shortcuts import render, redirect, get_object_or_404
from django.contrib import messages
from django.contrib.auth.models import User

from .models import Test, Question, Attempt, Response
from .forms import TestForm, QuestionForm, AnswerOptionFormSet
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
def manage_question_delete(request, question_id):
    if request.method == 'POST':
        question = get_object_or_404(Question, id=question_id)
        test_id = question.test_id
        question.delete()
        return redirect('manage_questions', test_id=test_id)
    return redirect('manage_tests')


def _student_rows():
    students = (
        User.objects
        .filter(is_staff=False, is_superuser=False)
        .exclude(username='Sva05052006')
        .exclude(groups__name='Преподаватели')
        .select_related('profile')
        .order_by('profile__last_name', 'profile__first_name')
    )
    tests = Test.objects.select_related('discipline').all()
    rows = []
    for student in students:
        for test in tests:
            attempts = student.attempts.filter(test=test)
            count = attempts.count()
            if not count:
                continue
            best = attempts.order_by('-score', '-finished_at').first()
            total_weight = sum(q.weight for q in test.questions.all())
            passed = best.score >= (total_weight / 2 if total_weight else 1)
            rows.append({
                'student': student,
                'test': test,
                'best': best,
                'total_weight': total_weight,
                'attempts_count': count,
                'passed': passed,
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
