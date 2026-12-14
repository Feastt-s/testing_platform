"""Заполняет базу демо-данными: пользователи, дисциплины и тесты.

Запуск:  venv\\Scripts\\python.exe seed_data.py
"""
import os
import django

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')
django.setup()

from django.contrib.auth.models import User, Group
from django.utils import timezone
from tests.models import Discipline, Test, Question, AnswerOption, Attempt
from users.models import Profile

TEACHER_GROUP = 'Преподаватели'


def ensure_profile(user, last_name='', first_name='', middle_name='', group='', institute=''):
    """Создаёт/дополняет профиль, не затирая уже заполненные поля."""
    profile, _ = Profile.objects.get_or_create(user=user)
    changed = False
    if last_name and not profile.last_name:
        profile.last_name = last_name
        changed = True
    if first_name and not profile.first_name:
        profile.first_name = first_name
        changed = True
    if middle_name and not profile.middle_name:
        profile.middle_name = middle_name
        changed = True
    if group and not profile.group:
        profile.group = group
        changed = True
    if institute and not profile.institute:
        profile.institute = institute
        changed = True
    if changed:
        profile.save()
    return profile


def ensure_teacher(user):
    group, _ = Group.objects.get_or_create(name=TEACHER_GROUP)
    user.groups.add(group)


def add_test(discipline, title, description, time_limit, questions):
    test = Test.objects.create(
        discipline=discipline,
        title=title,
        description=description,
        time_limit=time_limit,
    )
    for text, weight, options in questions:
        question = Question.objects.create(test=test, text=text, weight=weight)
        for option_text, is_correct in options:
            AnswerOption.objects.create(
                question=question, text=option_text, is_correct=is_correct
            )
    return test


def main():
    Group.objects.get_or_create(name=TEACHER_GROUP)

    if not User.objects.filter(username='admin').exists():
        User.objects.create_superuser('admin', 'admin@example.com', 'admin123')
        print('Создан администратор: admin / admin123')
    ensure_profile(
        User.objects.get(username='admin'),
        last_name='Администратор',
        first_name='Системы',
        group='—',
        institute='Учебный отдел',
    )

    student, created = User.objects.get_or_create(
        username='student', defaults={'email': 'student@example.com'}
    )
    if created:
        student.set_password('student123')
        student.save()
        print('Создан пользователь: student / student123')
    ensure_profile(
        student,
        last_name='Иванов',
        first_name='Иван',
        middle_name='Иванович',
        group='341-1',
        institute='Институт информационных технологий',
    )

    teacher, created = User.objects.get_or_create(
        username='teacher', defaults={'email': 'teacher@example.com'}
    )
    if created:
        teacher.set_password('teacher123')
        teacher.save()
        print('Создан преподаватель: teacher / teacher123')
    ensure_profile(
        teacher,
        last_name='Петров',
        first_name='Пётр',
        middle_name='Петрович',
        group='—',
        institute='Кафедра АСОИУ',
    )
    ensure_teacher(teacher)

    if Discipline.objects.exists():
        print('Данные уже есть — пропускаю заполнение.')
        return

    d_python = Discipline.objects.create(
        name='Программирование на Python',
        description='Базовые конструкции языка Python.',
    )
    d_db = Discipline.objects.create(
        name='Базы данных',
        description='Основы SQL и реляционных баз данных.',
    )

    add_test(d_python, 'Основы Python', 'Числа, типы данных, функции.', 10, [
        ('Что выведет print(2 ** 3)?', 2, [('8', True), ('6', False), ('9', False), ('23', False)]),
        ('Какой тип данных у выражения []?', 1, [('list', True), ('tuple', False), ('dict', False), ('set', False)]),
        ('Какое ключевое слово объявляет функцию?', 1, [('def', True), ('func', False), ('function', False), ('lambda', False)]),
    ])

    add_test(d_python, 'Строки и списки', 'Методы строк и списков.', 5, [
        ('Какой метод добавляет элемент в конец списка?', 1, [('append()', True), ('add()', False), ('push()', False), ('insert()', False)]),
        ('Что делает str.upper()?', 1, [('Возвращает строку в верхнем регистре', True), ('Изменяет строку на месте', False), ('Удаляет пробелы', False), ('Считает символы', False)]),
    ])

    add_test(d_db, 'Основы SQL', 'Выборка и фильтрация данных.', 7, [
        ('Какой оператор извлекает данные из таблицы?', 1, [('SELECT', True), ('GET', False), ('FETCH', False), ('READ', False)]),
        ('Какой оператор задаёт условие выборки?', 1, [('WHERE', True), ('WHEN', False), ('IF', False), ('CASE', False)]),
        ('Что делает команда INSERT?', 1, [('Добавляет строку в таблицу', True), ('Удаляет строку', False), ('Обновляет строку', False), ('Создаёт таблицу', False)]),
    ])

    test = Test.objects.get(title='Основы Python')
    attempt = Attempt.objects.create(user=student, test=test, score=3, finished_at=timezone.now())
    profile, _ = Profile.objects.get_or_create(user=student)
    profile.total_score += attempt.score
    profile.save()

    print('Готово: заполнены дисциплины, тесты, вопросы и демо-попытка.')


if __name__ == '__main__':
    main()
