from datetime import timedelta

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from .models import AnswerOption, Attempt, Discipline, Question, Test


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
        self.assertEqual(self.client.get(self.url).status_code, 200)
        result = self.client.post(self.url, self.answers)
        attempt = Attempt.objects.get()
        self.assertRedirects(result, reverse('test_result', args=[attempt.pk]))
        self.assertEqual(attempt.score, 3)
        self.assertTrue(attempt.responses.get().is_correct)
        self.user.profile.refresh_from_db()
        self.assertEqual(self.user.profile.total_score, 3)
        self.assertRedirects(self.client.post(self.url, self.answers), reverse('test_list'))
        self.assertEqual(Attempt.objects.count(), 1)

    def test_refresh_keeps_deadline_and_late_submission_is_rejected(self):
        self.client.get(self.url)
        session = self.client.session
        key = f'test_started_{self.test.pk}'
        started = (timezone.now() - timedelta(minutes=2)).timestamp()
        session[key] = started
        session.save()
        self.assertEqual(self.client.get(self.url).context['deadline_ms'], int((started + 60) * 1000))
        self.assertRedirects(self.client.post(self.url, self.answers), reverse('test_list'))
        self.assertFalse(Attempt.objects.exists())

    def test_profile_and_rating_routes(self):
        for name, args in [('profile', []), ('edit_profile', []), ('public_profile', [self.user.pk]), ('rating', [])]:
            with self.subTest(name=name):
                self.assertEqual(self.client.get(reverse(name, args=args)).status_code, 200)
