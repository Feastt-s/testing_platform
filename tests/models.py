from django.db import models
from django.contrib.auth.models import User


class Discipline(models.Model):
    name = models.CharField(max_length=200, verbose_name='Название дисциплины')
    description = models.TextField(blank=True)

    def __str__(self):
        return self.name


class Test(models.Model):
    discipline = models.ForeignKey(Discipline, on_delete=models.CASCADE, related_name='tests')
    title = models.CharField(max_length=200)
    description = models.TextField(blank=True)
    time_limit = models.PositiveIntegerField(default=10, help_text='Время в минутах')
    image = models.ImageField(upload_to='tests/', blank=True, null=True)
    archived = models.BooleanField(default=False, verbose_name='В архиве')
    shuffle_questions = models.BooleanField(default=True, verbose_name='Перемешивать вопросы')
    shuffle_options = models.BooleanField(default=True, verbose_name='Перемешивать варианты')

    def __str__(self):
        return self.title


class LectureQuizBatch(models.Model):
    test = models.ForeignKey(Test, on_delete=models.CASCADE, related_name='lecture_batches')
    difficulty = models.CharField(max_length=6)
    fragments = models.JSONField()
    status = models.CharField(max_length=7, default='pending')
    started_at = models.DateTimeField(null=True)
    attempts = models.PositiveIntegerField(default=0)
    error = models.TextField(blank=True)


class Question(models.Model):
    test = models.ForeignKey(Test, on_delete=models.CASCADE, related_name='questions')
    text = models.TextField(verbose_name='Текст вопроса')
    weight = models.PositiveIntegerField(default=1, help_text='Вес вопроса в баллах')
    explanation = models.TextField('Теория / объяснение', blank=True, default='')
    source = models.CharField('Источник', max_length=250, blank=True, default='')
    multiple = models.BooleanField(default=False, verbose_name='Несколько правильных ответов')

    def __str__(self):
        return self.text[:60]


class AnswerOption(models.Model):
    question = models.ForeignKey(Question, on_delete=models.CASCADE, related_name='options')
    text = models.CharField(max_length=300)
    is_correct = models.BooleanField(default=False)

    def __str__(self):
        return f'{self.text} ({"верно" if self.is_correct else "неверно"})'


class Attempt(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='attempts')
    test = models.ForeignKey(Test, on_delete=models.PROTECT)
    review = models.JSONField(null=True, editable=False)
    submission_id = models.UUIDField(unique=True, null=True, editable=False)
    score = models.IntegerField(default=0)
    started_at = models.DateTimeField(auto_now_add=True)
    finished_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['-started_at']

    def __str__(self):
        return f'{self.user.username} — {self.test.title}: {self.score}'


class Response(models.Model):
    attempt = models.ForeignKey(Attempt, on_delete=models.CASCADE, related_name='responses')
    question = models.ForeignKey(Question, on_delete=models.CASCADE, related_name='responses')
    selected_option = models.ForeignKey(
        AnswerOption, on_delete=models.SET_NULL, null=True, blank=True, related_name='+'
    )
    selected_options = models.ManyToManyField(
        AnswerOption, blank=True, related_name='responses'
    )
    is_correct = models.BooleanField(default=False)

    class Meta:
        ordering = ['question_id']

    def __str__(self):
        return f'Попытка {self.attempt_id}: вопрос {self.question_id} — {"верно" if self.is_correct else "неверно"}'


class Favorite(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='favorites')
    test = models.ForeignKey(Test, on_delete=models.CASCADE, related_name='favorited_by')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ('user', 'test')
        ordering = ['-created_at']

    def __str__(self):
        return f'{self.user.username} ★ {self.test.title}'


class PracticeAnswer(models.Model):
    """Правильный ответ пользователя в «Тренировке по ошибкам».

    Наличие записи означает, что ошибка проработана и вопрос можно
    убрать из списка «Мои ошибки».
    """
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='practice_answers')
    question = models.ForeignKey(Question, on_delete=models.CASCADE, related_name='practice_answers')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ('user', 'question')
        ordering = ['-created_at']

    def __str__(self):
        return f'{self.user.username} ✔ вопрос {self.question_id}'
