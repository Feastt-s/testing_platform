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


class LectureQuizForm(forms.Form):
    title = forms.CharField(label='Название теста', max_length=200)
    discipline = forms.ModelChoiceField(label='Дисциплина', queryset=Discipline.objects.order_by('name'))
    pdf = forms.FileField(
        label='Лекция в PDF', validators=[FileExtensionValidator(['pdf'])],
        widget=forms.ClearableFileInput(attrs={'accept': '.pdf,application/pdf'}),
    )
    count = forms.IntegerField(label='Количество вопросов', min_value=1, max_value=10, initial=5)
    difficulty = forms.ChoiceField(
        label='Сложность', initial='medium',
        choices=[('easy', 'Лёгкая'), ('medium', 'Средняя'), ('hard', 'Сложная')],
    )

    def clean_pdf(self):
        pdf = self.cleaned_data['pdf']
        if pdf.size > 10 * 1024 * 1024:
            raise forms.ValidationError('Размер PDF не должен превышать 10 МБ.')
        return pdf
