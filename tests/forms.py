from django import forms
from django.core.validators import FileExtensionValidator
from django.forms import inlineformset_factory

from .models import AnswerOption, Discipline, Question, Test


class TestForm(forms.ModelForm):
    class Meta:
        model = Test
        fields = [
            'discipline', 'title', 'description', 'time_limit',
            'shuffle_questions', 'shuffle_options', 'archived',
        ]
        widgets = {
            'description': forms.Textarea(attrs={'rows': 3}),
        }


class QuestionForm(forms.ModelForm):
    class Meta:
        model = Question
        fields = ['text', 'weight', 'multiple', 'explanation', 'source']
        widgets = {
            'text': forms.Textarea(attrs={'rows': 3}),
            'explanation': forms.Textarea(attrs={'rows': 5}),
        }


AnswerOptionFormSet = inlineformset_factory(
    Question,
    AnswerOption,
    fields=['text', 'is_correct'],
    extra=4,
    can_delete=True,
)


class LectureFilesField(forms.FileField):
    class Widget(forms.ClearableFileInput):
        allow_multiple_selected = True

    widget = Widget(attrs={'accept': '.pdf,.pptx'})

    def clean(self, data, initial=None):
        if not data:
            return super().clean(None, initial)
        if len(data) > 6 or sum(file.size for file in data) > 30 * 1024 * 1024:
            raise forms.ValidationError('Загрузите до 6 файлов общим размером не более 30 МБ.')
        if len({file.name.casefold() for file in data}) != len(data):
            raise forms.ValidationError('Дайте загружаемым файлам разные имена.')
        for file in data:
            super().clean(file, initial)
            if file.size > 10 * 1024 * 1024:
                raise forms.ValidationError('Размер каждого файла не должен превышать 10 МБ.')
        return data


class LectureQuizForm(forms.Form):
    title = forms.CharField(label='Название теста', max_length=200)
    discipline = forms.ModelChoiceField(label='Дисциплина', queryset=Discipline.objects.order_by('name'))
    materials = LectureFilesField(
        label='Лекции в PDF и PPTX', validators=[FileExtensionValidator(['pdf', 'pptx'])],
    )
    count = forms.IntegerField(label='Количество вопросов', min_value=1, max_value=20, initial=5)
    difficulty = forms.ChoiceField(
        label='Сложность', initial='medium',
        choices=[('easy', 'Лёгкая'), ('medium', 'Средняя'), ('hard', 'Сложная')],
    )
