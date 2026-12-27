import json
from io import BytesIO
from zipfile import ZipFile
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier, Event, current_thread
from unittest.mock import patch

from django.contrib.auth.models import Group, User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connections
from django.db.models import QuerySet
from django.test import Client, RequestFactory, TestCase, TransactionTestCase
from django.urls import reverse
from django.utils import timezone

from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from users.permissions import TEACHER_GROUP

from .lecture_quiz import _readable_excerpt, generate_batch
from .manage_views import _student_rows
from .models import AnswerOption, Attempt, Discipline, LectureQuizBatch, Question, Test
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
        superuser = User.objects.create_user(username='root-account', is_superuser=True)
        User.objects.create_user(username='without-attempts')
        Attempt.objects.create(user=staff, test=quiz, score=10)
        Attempt.objects.create(user=superuser, test=quiz, score=10)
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
        rating = self.client.get(reverse('rating'))
        displayed_users = {row['user'] for row in rating.context['rows']}
        self.assertIn(student, displayed_users)
        self.assertNotIn(superuser, displayed_users)


class SimilarQuestionTests(TestCase):
    def setUp(self):
        self.teacher = User.objects.create_user(username='teacher')
        self.teacher.groups.add(Group.objects.get(name=TEACHER_GROUP))
        discipline = Discipline.objects.create(name='Signal processing')
        self.quiz = Test.objects.create(discipline=discipline, title='Filters')
        self.url = reverse('manage_similar_questions')

    def test_teacher_finds_three_ranked_matches_from_the_bank(self):
        other = Test.objects.create(discipline=self.quiz.discipline, title='Another test')
        text = 'Как работает фильтр низких частот?'
        exact = Question.objects.create(test=other, text=text)
        close = Question.objects.create(test=self.quiz, text='Для чего нужен фильтр низких частот?')
        Question.objects.create(test=self.quiz, text='Где применяется фильтр низких частот?')
        Question.objects.create(test=self.quiz, text='Когда применяют фильтры низких частот?')
        unrelated = Question.objects.create(test=self.quiz, text='Строение атома углерода')

        client = Client(enforce_csrf_checks=True)
        client.force_login(self.teacher)
        form = client.get(reverse('manage_question_new', args=[self.quiz.pk]))
        self.assertContains(form, 'id="find-similar"')
        self.assertContains(form, self.url)
        csrf_token = form.cookies['csrftoken'].value
        self.assertEqual(client.post(self.url, {'text': text}).status_code, 403)
        response = client.post(self.url, {'text': text.upper()}, headers={'X-CSRFToken': csrf_token})

        self.assertEqual(response.status_code, 200)
        matches = response.json()['matches']
        self.assertEqual(len(matches), 3)
        self.assertEqual(matches[0], {
            'text': text,
            'test_title': other.title,
            'url': reverse('manage_question_edit', args=[exact.pk]),
        })
        self.assertIn(close.text, [match['text'] for match in matches])
        self.assertNotIn(unrelated.text, [match['text'] for match in matches])

    def test_rejects_bad_input_and_returns_no_unrelated_matches(self):
        self.client.force_login(self.teacher)
        Question.objects.create(test=self.quiz, text='Фильтр низких частот')
        self.assertEqual(self.client.get(self.url).status_code, 405)
        for text in ('  ', 'a' * 4001):
            with self.subTest(length=len(text)):
                self.assertEqual(self.client.post(self.url, {'text': text}).status_code, 400)
        for text in ('123?', 'Открытие Америки'):
            with self.subTest(text=text):
                self.assertEqual(self.client.post(self.url, {'text': text}).json(), {'matches': []})

    def test_bank_is_not_exposed_to_students(self):
        self.client.force_login(User.objects.create_user(username='student'))
        response = self.client.post(self.url, {'text': 'Фильтр низких частот'})
        self.assertRedirects(response, reverse('login') + '?next=' + self.url)


class LectureQuizTests(TestCase):
    def setUp(self):
        teacher = User.objects.create_user(username='teacher')
        teacher.groups.add(Group.objects.get(name=TEACHER_GROUP))
        self.client.force_login(teacher)
        self.discipline = Discipline.objects.create(name='Signals')
        self.url = reverse('manage_generate_quiz')
        self.excerpt = 'A low pass filter passes low frequencies and attenuates high frequencies.'
        self.model_question = {
            'text': 'What does a low pass filter do?',
            'options': ['Attenuates high frequencies', 'Amplifies noise', 'Stops all frequencies', 'Only shifts phase'],
            'correct': 0, 'explanation': 'High frequencies are attenuated.', 'fragment': 1,
        }

    def _upload(self, pdf=None):
        if pdf is None:
            writer = PdfWriter()
            page = writer.add_blank_page(200, 200)
            page[NameObject('/Resources')] = DictionaryObject({
                NameObject('/Font'): DictionaryObject({
                    NameObject('/F1'): DictionaryObject({
                        NameObject('/Type'): NameObject('/Font'),
                        NameObject('/Subtype'): NameObject('/Type1'),
                        NameObject('/BaseFont'): NameObject('/Helvetica'),
                    }),
                }),
            })
            stream = DecodedStreamObject()
            stream.set_data(f'BT /F1 12 Tf 12 100 Td ({self.excerpt}) Tj ET'.encode())
            page[NameObject('/Contents')] = stream
            output = BytesIO()
            writer.write(output)
            pdf = output.getvalue()
        return dict(title='Filters', discipline=self.discipline.pk, count=1, difficulty='medium',
                    materials=[SimpleUploadedFile('lecture.pdf', pdf, content_type='application/pdf')])

    def _plan(self, data=None):
        response = self.client.post(self.url, self._upload() if data is None else data)
        self.assertEqual(response.status_code, 302)
        test = Test.objects.latest('id')
        self.assertRedirects(response, reverse('manage_quiz_progress', args=[test.pk]) + '?start=1')
        return test

    def _run(self, batch):
        response = self.client.post(reverse('manage_quiz_batch', args=[batch.pk]), follow=True)
        self.assertEqual(response.status_code, 200)
        batch.refresh_from_db()
        return response

    @patch('tests.lecture_quiz._check_questions', return_value=True)
    @patch('tests.lecture_quiz.build_opener')
    def test_creates_archived_draft_with_local_source(self, opener, check):
        data = {'choices': [{'message': {'content': json.dumps({'questions': [self.model_question]})}}]}
        opener.return_value.open.return_value = BytesIO(json.dumps(data).encode())
        page = self.client.get(self.url)
        self.assertContains(page, 'multipart/form-data')
        self.assertContains(page, 'multiple')
        self.assertNotContains(page, 'cdn.jsdelivr.net')
        test = self._plan()
        opener.return_value.open.assert_not_called()
        self._run(test.lecture_batches.get())
        self.assertTrue(test.archived)
        self.assertNotContains(self.client.get(reverse('test_list')), 'Filters')
        question = test.questions.get()
        self.assertIn(self.excerpt, question.explanation)
        self.assertIn('отрывок №1', question.source)
        self.assertEqual(question.options.get(is_correct=True).text, self.model_question['options'][0])
        request = opener.return_value.open.call_args.args[0]
        self.assertEqual(request.full_url, 'http://127.0.0.1:8087/v1/chat/completions')
        self.assertEqual(opener.call_args.args[0].proxies, {})
        prompt = json.loads(request.data)['messages'][1]['content']
        self.assertIn(self.excerpt, prompt)
        self.assertIn('понимание одной связи', prompt)

    @patch('tests.lecture_quiz._complete')
    def test_invalid_pdf_or_fragment_never_creates_a_draft(self, complete):
        bad = self.client.post(self.url, self._upload(b'not a PDF'))
        self.assertContains(bad, 'Не удалось прочитать файл «lecture.pdf»')
        complete.assert_not_called()
        complete.return_value = [{**self.model_question, 'fragment': 999}]
        test = self._plan()
        batch = test.lecture_batches.get()
        invalid = self._run(batch)
        self.assertContains(invalid, 'некорректный черновик')
        self.assertFalse(test.questions.exists())
        self.assertEqual(batch.status, 'failed')

    @patch('tests.lecture_quiz._request_json')
    @patch('tests.lecture_quiz._complete')
    def test_rejects_reproducibly_malformed_candidates_before_model_review(self, complete, request_json):
        invalid_questions = (
            {'text': 'Как меняется сигнал согласно отрывку 5?'},
            {'text': 'Как меняется сигнал в отрывке?'},
            {'text': 'Как меняется сигнал согласно отрывку?'},
            {'text': 'Как меняется сигнал по отрывку?'},
            {'text': 'Что означает фильтрация в контексте отрывка?'},
            {'text': 'Как меняется сигнал в данном отрывке?'},
            {'options': ['Attenuates high frequencies', 'Как указано в данном отрывке',
                         'Stops all frequencies', 'Only shifts phase']},
            {'options': ['Attenuates high frequencies', 'Сдвинуть сигнал на с.', 'Stops all frequencies', 'Only shifts phase']},
            {'explanation': 'Правильный ответ — вариант 2.'},
        )
        for fields in invalid_questions:
            with self.subTest(fields=fields):
                complete.return_value = [{**self.model_question, **fields}]
                test = self._plan()
                batch = test.lecture_batches.get()
                self._run(batch)

                self.assertEqual(batch.status, 'failed')
                self.assertFalse(test.questions.exists())
        request_json.assert_not_called()

    @patch('tests.lecture_quiz._request_json')
    @patch('tests.lecture_quiz._complete')
    def test_easy_and_medium_use_distinct_grounded_tasks(self, complete, request_json):
        complete.return_value = [self.model_question]
        request_json.side_effect = [
            {'checks': [{'id': 0, 'answer': 0}]}, {'checks': [{'id': 0, 'answer': 3}]},
            {'checks': [{'id': 0, 'supported': True, 'applied': True}]},
        ] * 2
        for difficulty, instruction in [('easy', 'один явно названный факт'),
                                        ('medium', 'понимание одной связи')]:
            data = self._upload()
            data['difficulty'] = difficulty
            with self.subTest(difficulty=difficulty):
                test = self._plan(data)
                self._run(test.lecture_batches.get())
                prompt = complete.call_args.args[0][1]['content']
                self.assertIn(instruction, prompt)
                self.assertIn('Не добавляй фактов', prompt)
                self.assertIn('не ссылайся в нём на отрывок', prompt)
                self.assertIn('без оборванных фраз или формул', prompt)
                self.assertIn('Ровно один вариант должен быть верным', prompt)
                self.assertIn('обоснуй ответ, указанный в correct', prompt)
                self.assertIn('без номера или буквы варианта', prompt)

    @patch('tests.lecture_quiz.build_opener')
    def test_unavailable_model_and_student_access(self, opener):
        opener.return_value.open.side_effect = ConnectionRefusedError
        test = self._plan()
        batch = test.lecture_batches.get()
        failure = self._run(batch)
        self.assertContains(failure, 'Локальная модель недоступна')
        self.assertFalse(test.questions.exists())
        self.client.force_login(User.objects.create_user(username='student'))
        self.assertRedirects(self.client.post(self.url, self._upload()), reverse('login') + '?next=' + self.url)
        self.assertEqual(opener.return_value.open.call_count, 1)


    @patch('tests.lecture_quiz._check_questions', return_value=True)
    @patch('tests.lecture_quiz._complete')
    def test_pptx_display_order_and_pdf_references(self, complete, check):
        pptx = BytesIO()
        with ZipFile(pptx, 'w') as archive:
            archive.writestr('ppt/presentation.xml', """
                <p:presentation xmlns:p="urn:p" xmlns:r="urn:r">
                  <p:sldIdLst><p:sldId r:id="r2"/><p:sldId r:id="r1"/></p:sldIdLst>
                </p:presentation>""")
            archive.writestr('ppt/_rels/presentation.xml.rels', """
                <Relationships>
                  <Relationship Id="r1" Target="slides/slide1.xml" Type="urn:/slide"/>
                  <Relationship Id="r2" Target="slides/slide2.xml" Type="urn:/slide"/>
                </Relationships>""")
            for number, item in [(1, 'Second slide: digital filters can use feedback.'),
                                 (2, 'First slide: sampling measures a signal at discrete times.')]:
                archive.writestr(f'ppt/slides/slide{number}.xml', f'<s><p><t>{item}</t></p></s>')
        data = self._upload()
        data['materials'].append(SimpleUploadedFile('slides.pptx', pptx.getvalue()))
        data['count'] = 2
        complete.side_effect = [
            [self.model_question],
            [{**self.model_question, 'text': 'What is sampling?', 'fragment': 2}],
        ]
        test = self._plan(data)
        for batch in test.lecture_batches.order_by('pk'):
            self._run(batch)
        questions = list(test.questions.order_by('pk'))
        self.assertEqual(questions[0].source, 'lecture.pdf — стр. 1, отрывок №1')
        self.assertEqual(questions[1].source, 'slides.pptx — слайд 1, отрывок №2')
        self.assertIn('First slide: sampling', questions[1].explanation)
        prompts = [args[0][1]['content'] for args, _ in complete.call_args_list]
        self.assertTrue(all('понимание одной связи' in prompt for prompt in prompts))

    def test_pdf_spacing_repair_preserves_non_whitespace_characters(self):
        original = 'Ц и ф р о в о й сигнал и у р о в н и квантования.'
        repaired = 'Цифровой сигнал и уровни квантования.'
        self.assertEqual(_readable_excerpt(original, ['Цифровой', 'уровни']), repaired)
        self.assertEqual(_readable_excerpt(original, ['скорость']), original)


    @patch('tests.lecture_quiz._complete')
    def test_multiple_upload_validates_each_file(self, complete):
        data = self._upload()
        data['materials'].append(SimpleUploadedFile('not-supported.txt', b'lecture'))
        response = self.client.post(self.url, data)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'id_materials_error')
        self.assertFalse(Test.objects.exists())
        complete.assert_not_called()


    @patch('tests.lecture_quiz._request_json')
    def test_hard_retries_an_unsupported_answer_and_blinds_the_solver(self, request_json):
        solved = {'checks': [{'id': 0, 'answer': 0}]}
        reversed_solved = {'checks': [{'id': 0, 'answer': 3}]}
        rejected = {'checks': [{'id': 0, 'supported': False, 'applied': True}]}
        approved = {'checks': [{'id': 0, 'supported': True, 'applied': True}]}
        request_json.side_effect = [
            {'questions': [self.model_question]}, solved, reversed_solved, rejected,
            {'questions': [{**self.model_question, 'text': 'What happens to high frequencies?'}]},
            solved, reversed_solved, approved,
        ]
        data = self._upload()
        data['difficulty'] = 'hard'
        test = self._plan(data)
        batch = test.lecture_batches.get()
        self._run(batch)
        self.assertEqual(batch.status, 'failed')
        self.assertFalse(test.questions.exists())
        self._run(batch)
        self.assertEqual(test.questions.get().text, 'What happens to high frequencies?')
        solve_messages = request_json.call_args_list[1].args[0]
        self.assertIn(self.excerpt, solve_messages[1]['content'])
        self.assertNotIn('"correct"', solve_messages[1]['content'])
        self.assertNotIn('"explanation"', solve_messages[1]['content'])
        reversed_prompt = request_json.call_args_list[2].args[0][1]['content']
        reversed_item = json.loads(reversed_prompt.split('\n', 1)[1])[0]
        self.assertEqual(reversed_item['options'], self.model_question['options'][::-1])
        self.assertEqual(request_json.call_args_list[3].args[2], 'review_hard')

    @patch('tests.lecture_quiz._request_json')
    def test_existing_review_rejects_defects_even_when_solvers_agree(self, request_json):
        invalid_questions = (
            ({'text': 'Что сказано в приведённом выше тексте?'}, 'невидимый ученику отрывок'),
            ({'options': ['Attenuates high frequencies', 'Amplifies…', 'Stops all frequencies', 'Only shifts phase']},
             'без оборванных фраз или формул'),
            ({'explanation': 'Правильный вариант — первый.'}, 'при перестановке вариантов'),
            ({'explanation': 'A low pass filter only shifts phase.'}, 'объяснение обосновывает именно этот ответ'),
        )
        for fields, criterion in invalid_questions:
            with self.subTest(fields=fields):
                candidate = {**self.model_question, **fields}
                request_json.reset_mock()
                request_json.side_effect = [
                    {'questions': [candidate]},
                    {'checks': [{'id': 0, 'answer': 0}]},
                    {'checks': [{'id': 0, 'answer': 3}]},
                    {'checks': [{'id': 0, 'supported': False, 'applied': True}]},
                ]
                test = self._plan()
                batch = test.lecture_batches.get()
                self._run(batch)

                self.assertEqual(batch.status, 'failed')
                self.assertFalse(test.questions.exists())
                self.assertEqual(request_json.call_count, 4)
                messages, _, name, _ = request_json.call_args.args
                self.assertEqual(name, 'review_hard')
                instruction, payload = messages[1]['content'].split('\n', 1)
                self.assertIn(criterion, instruction)
                self.assertIn('его индекс совпадает с correct', instruction)
                item, = json.loads(payload)
                self.assertEqual(item['text'], candidate['text'])
                self.assertEqual(item['options'], candidate['options'])
                self.assertEqual(item['explanation'], candidate['explanation'])

    @patch('tests.lecture_quiz._request_json')
    def test_medium_rejects_a_semantic_duplicate_before_saving(self, request_json):
        from .lecture_quiz import _check_questions
        question = ('What is the sampling frequency?', 'The excerpt names sampling frequency.',
                    ['fs', 'f', 'T', 'N'], 0, 'lecture.pdf — стр. 1',
                    'Sampling frequency is the number of samples per second.')
        request_json.side_effect = [
            {'checks': [{'id': 0, 'answer': 0}]},
            {'checks': [{'id': 0, 'answer': 3}]},
            {'checks': [{'id': 0, 'supported': True, 'applied': True}]},
            {'checks': [{'id': 0, 'duplicate': True}]},
        ]
        self.assertFalse(_check_questions(
            [question], 'medium', {'What does sampling frequency represent?'}
        ))
        self.assertEqual(request_json.call_args_list[-1].args[2], 'check_duplicate')

    @patch('tests.lecture_quiz._request_json')
    @patch('tests.lecture_quiz._complete')
    def test_rejected_question_is_not_added_to_seen_before_retry(self, complete, request_json):
        from .lecture_quiz import LectureQuizError
        complete.return_value = [self.model_question]
        request_json.side_effect = [
            {'checks': [{'id': 0, 'answer': -1}]}, {'checks': [{'id': 0, 'answer': -1}]},
        ]
        seen = set()
        with self.assertRaises(LectureQuizError):
            generate_batch([(1, ('lecture.pdf', 'стр.', 1, self.excerpt))], 'easy', seen, 1)
        self.assertFalse(seen)

    @patch('tests.lecture_quiz._request_json')
    def test_hard_never_saves_a_question_without_agreement(self, request_json):
        def model(messages, schema, name, max_tokens):
            if name == 'lecture_quiz':
                return {'questions': [{**self.model_question, 'text': f'Question {request_json.call_count}'}]}
            if name == 'solve_hard':
                return {'checks': [{'id': 0, 'answer': -1}]}
            return {'checks': [{'id': 0, 'supported': True, 'applied': True}]}
        request_json.side_effect = model
        data = self._upload()
        data['difficulty'] = 'hard'
        test = self._plan(data)
        response = self._run(test.lecture_batches.get())
        self.assertContains(response, 'не прошли проверку')
        self.assertFalse(test.questions.exists())


    @patch('tests.lecture_quiz._check_questions', return_value=True)
    @patch('tests.lecture_quiz._complete')
    def test_partial_draft_retries_only_the_failed_batch(self, complete, check):
        data = self._upload()
        data['count'] = 2
        test = self._plan(data)
        first, second = test.lecture_batches.order_by('pk')
        complete.side_effect = [
            [self.model_question],
            [{**self.model_question, 'fragment': 999}],
            [{**self.model_question, 'text': 'Which frequencies are attenuated?'}],
        ]
        self._run(first)
        self._run(second)
        original = test.questions.get()
        self.assertEqual((first.status, second.status), ('done', 'failed'))
        self.assertEqual(first.fragments, [])
        self.assertTrue(second.fragments)
        edit = self.client.post(reverse('manage_test_edit', args=[test.pk]), {
            'title': test.title, 'discipline': test.discipline_id, 'time_limit': test.time_limit,
        })
        self.assertContains(edit, 'Сначала завершите генерацию всех партий')
        test.refresh_from_db()
        self.assertTrue(test.archived)

        self._run(first)
        self.assertEqual(complete.call_count, 2)
        self._run(second)
        self.assertEqual(test.questions.count(), 2)
        self.assertTrue(test.questions.filter(pk=original.pk).exists())
        self.assertEqual((first.attempts, second.attempts), (1, 2))
        self.assertEqual(second.fragments, [])

    @patch('tests.lecture_quiz._check_questions', return_value=True)
    @patch('tests.lecture_quiz._complete')
    def test_active_batch_is_not_repeated_and_expired_batch_is_recovered(self, complete, check):
        batch = self._plan().lecture_batches.get()
        LectureQuizBatch.objects.filter(pk=batch.pk).update(started_at=timezone.now(), attempts=1)
        self._run(batch)
        complete.assert_not_called()
        self.assertEqual(batch.attempts, 1)
        LectureQuizBatch.objects.filter(pk=batch.pk).update(started_at=timezone.now()-timedelta(minutes=21))
        complete.return_value = [self.model_question]
        self._run(batch)
        self.assertEqual(batch.status, 'done')
        self.assertEqual(batch.attempts, 2)

    @patch('tests.lecture_quiz._complete')
    def test_twenty_batches_can_be_planned_without_calling_the_model(self, complete):
        data = self._upload()
        data['count'] = 20
        test = self._plan(data)
        self.assertEqual(test.lecture_batches.count(), 20)
        self.assertContains(self.client.get(reverse('manage_quiz_progress', args=[test.pk])),
                            'Готово: 0 из 20')
        complete.assert_not_called()


    @patch('tests.lecture_quiz._check_questions', return_value=True)
    @patch('tests.lecture_quiz._complete')
    def test_batch_retry_uses_the_next_fragment_from_the_same_file(self, complete, check):
        fragments = [(i, ('lecture.pdf', 'стр.', i, f'Excerpt number {i}.')) for i in range(1, 5)]
        complete.side_effect = [
            [{**self.model_question, 'fragment': 1}],
            [{**self.model_question, 'fragment': 2}],
        ]
        first = generate_batch(fragments, 'medium', set(), 1)
        retry = generate_batch(fragments, 'medium', set(), 2)
        self.assertIn('стр. 1, отрывок №1', first[-2])
        self.assertIn('стр. 2, отрывок №2', retry[-2])
        self.assertEqual([(call.args[2], call.args[3]) for call in complete.call_args_list], [(1, 3), (2, 4)])
