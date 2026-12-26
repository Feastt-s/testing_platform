from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier, Event, current_thread
from unittest.mock import patch

from django.contrib.auth.models import User
from django.db import connections
from django.db.models import QuerySet
from django.test import RequestFactory, TestCase, TransactionTestCase
from django.urls import reverse
from django.utils import timezone

from .manage_views import _student_rows
from .models import AnswerOption, Attempt, Discipline, Question, Test
from .views import start_test


class AttemptTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username='student')
        self.client.force_login(self.user)
        discipline = Discipline.objects.create(name='Math')
        self.test = Test.objects.create(discipline=discipline, title='Quiz', time_limit=1)
        question = Question.objects.create(test=self.test, text='Two plus two?', weight=3)
        option = AnswerOption.objects.create(question=question, text='Four', is_correct=True)
        self.answers = {f'q{question.pk}': str(option.pk)}
        self.url = reverse('start_test', args=[self.test.pk])

    def test_scoring_and_repeat_submission(self):
        page = self.client.get(self.url)
        answers = {**self.answers, 'submission_id': page.context['submission_id']}
        result = self.client.post(self.url, answers)
        attempt = Attempt.objects.get()
        self.assertRedirects(result, reverse('test_result', args=[attempt.pk]))
        self.assertEqual(attempt.score, 3)
        self.assertTrue(attempt.responses.get().is_correct)
        self.user.profile.refresh_from_db()
        self.assertEqual(self.user.profile.total_score, 3)
        retry = self.client.post(self.url, answers)
        self.assertRedirects(retry, result.url)
        # Reopening the test creates a new attempt; resending the old form still returns its result.
        next_page = self.client.get(self.url)
        self.assertNotEqual(next_page.context['submission_id'], answers['submission_id'])
        self.assertRedirects(self.client.post(self.url, answers), result.url)
        self.assertEqual(Attempt.objects.count(), 1)
        self.user.profile.refresh_from_db()
        self.assertEqual(self.user.profile.total_score, 3)
        new_answers = {**self.answers, 'submission_id': next_page.context['submission_id']}
        self.assertNotEqual(self.client.post(self.url, new_answers).url, result.url)
        self.assertEqual(Attempt.objects.count(), 2)
        self.user.profile.refresh_from_db()
        self.assertEqual(self.user.profile.total_score, 6)

    def test_refresh_keeps_deadline_and_late_submission_is_rejected(self):
        page = self.client.get(self.url)
        answers = {**self.answers, 'submission_id': page.context['submission_id']}
        session = self.client.session
        key = f'test_submission_{self.test.pk}'
        started = (timezone.now() - timedelta(minutes=2)).timestamp()
        session[key]['started'] = started
        session.save()
        self.assertEqual(self.client.get(self.url).context['deadline_ms'], int((started + 60) * 1000))
        self.assertRedirects(self.client.post(self.url, answers), reverse('test_list'))
        self.assertFalse(Attempt.objects.exists())

    def test_review_survives_question_changes_and_archiving(self):
        question = self.test.questions.get()
        question.explanation = 'Original explanation'
        question.save()
        wrong = AnswerOption.objects.create(question=question, text='Five')
        page = self.client.get(self.url)
        result = self.client.post(self.url, {
            f'q{question.pk}': wrong.pk,
            'submission_id': page.context['submission_id'],
        })
        question.delete()
        self.test.title = 'Revised title'
        self.test.save()
        self.client.force_login(User.objects.create_user(username='manager', is_staff=True))
        self.client.post(reverse('manage_test_delete', args=[self.test.pk]))
        self.client.force_login(self.user)

        self.assertEqual(self.client.get(self.url).status_code, 404)
        self.assertNotContains(self.client.get(reverse('test_list')), 'Revised title')
        review = self.client.get(result.url)
        self.assertEqual(review.context['review']['title'], 'Quiz')
        self.assertEqual(review.context['review']['total_weight'], 3)
        for text in ('Two plus two?', 'Five', 'Four', 'Original explanation'):
            self.assertContains(review, text)
        self.assertNotContains(review, 'Revised title')

    def test_profile_and_rating_routes(self):
        for name, args in [('profile', []), ('edit_profile', []), ('public_profile', [self.user.pk]), ('rating', [])]:
            with self.subTest(name=name):
                self.assertEqual(self.client.get(reverse(name, args=args)).status_code, 200)


class ConcurrentAttemptTests(TransactionTestCase):
    def test_overlapping_submissions_share_result_and_award_points_once(self):
        user = User.objects.create_user(username='parallel-student')
        discipline = Discipline.objects.create(name='Math')
        quiz = Test.objects.create(discipline=discipline, title='Quiz')
        question = Question.objects.create(test=quiz, text='Two plus two?', weight=3)
        option = AnswerOption.objects.create(question=question, text='Four', is_correct=True)
        page = RequestFactory().get('/')
        page.user = user
        page.session = {}
        start_test(page, quiz.pk)
        submission_id = page.session[f'test_submission_{quiz.pk}']['id']

        both_validated = Barrier(2, timeout=10)
        first_committed = Event()
        test_thread = current_thread()
        create = QuerySet.create

        def synchronize_inserts(queryset, **kwargs):
            if queryset.model is Attempt:
                both_validated.wait()
                # In-memory SQLite cannot wait for a locked table; order the writes
                # after both requests have already accepted the same submission.
                if current_thread() is test_thread and not first_committed.wait(timeout=10):
                    raise AssertionError('The first submission did not finish')
            return create(queryset, **kwargs)

        def submit():
            request = RequestFactory().post('/', {
                'submission_id': submission_id,
                f'q{question.pk}': option.pk,
            })
            request.user = user
            request.session = page.session.copy()
            return start_test(request, quiz.pk)

        def submit_first():
            try:
                return submit()
            finally:
                connections.close_all()
                first_committed.set()

        with patch.object(QuerySet, 'create', synchronize_inserts), ThreadPoolExecutor(1) as pool:
            first = pool.submit(submit_first)
            second = submit()
            first = first.result(timeout=10)

        attempt = Attempt.objects.get()
        result_url = reverse('test_result', args=[attempt.pk])
        self.assertEqual((first.status_code, first.url), (302, result_url))
        self.assertEqual((second.status_code, second.url), (302, result_url))
        self.assertEqual(attempt.responses.count(), 1)
        self.assertEqual(attempt.score, 3)
        user.profile.refresh_from_db()
        self.assertEqual(user.profile.total_score, 3)


class TeacherReportTests(TestCase):
    def test_report_uses_best_attempt_and_snapshot_with_bounded_queries(self):
        discipline = Discipline.objects.create(name='Math')
        quiz = Test.objects.create(discipline=discipline, title='Quiz')
        Question.objects.create(test=quiz, text='Current question', weight=10)
        other = Test.objects.create(discipline=discipline, title='Legacy quiz')
        Question.objects.create(test=other, text='Legacy question', weight=4)
        student = User.objects.create_user(username='student')
        staff = User.objects.create_user(username='staff', is_staff=True)
        User.objects.create_user(username='without-attempts')
        Attempt.objects.create(user=staff, test=quiz, score=10)
        Attempt.objects.create(user=student, test=quiz, score=1, review={'total_weight': 3})
        Attempt.objects.create(user=student, test=quiz, score=2, review={'total_weight': 4})
        best = Attempt.objects.create(
            user=student, test=quiz, score=2, finished_at=timezone.now(), review={'total_weight': 3},
        )
        Attempt.objects.create(user=student, test=other, score=1)

        with self.assertNumQueries(2):
            rows = _student_rows()
        self.assertEqual(len(rows), 2)
        current, legacy = rows
        self.assertEqual(current['best'], best)
        self.assertEqual(current['attempts_count'], 3)
        self.assertEqual(current['total_weight'], 3)
        self.assertTrue(current['passed'])
        self.assertEqual(legacy['total_weight'], 4)
        self.assertFalse(legacy['passed'])
