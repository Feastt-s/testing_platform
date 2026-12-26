from django import forms
from django.forms import inlineformset_factory

from .models import Test, Question, AnswerOption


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
