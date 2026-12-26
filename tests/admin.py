from django.contrib import admin
from .models import Discipline, Test, Question, AnswerOption, Attempt, Response


class AnswerInline(admin.TabularInline):
    model = AnswerOption
    extra = 4


class QuestionInline(admin.StackedInline):
    model = Question
    extra = 1


@admin.register(Discipline)
class DisciplineAdmin(admin.ModelAdmin):
    list_display = ('name',)


@admin.register(Test)
class TestAdmin(admin.ModelAdmin):
    list_display = ('title', 'discipline', 'time_limit', 'archived')
    inlines = [QuestionInline]


@admin.register(Question)
class QuestionAdmin(admin.ModelAdmin):
    list_display = ('text', 'test', 'weight', 'source')
    inlines = [AnswerInline]


@admin.register(Attempt)
class AttemptAdmin(admin.ModelAdmin):
    list_display = ('user', 'test', 'score', 'started_at')


@admin.register(Response)
class ResponseAdmin(admin.ModelAdmin):
    list_display = ('attempt', 'question', 'selected_option', 'is_correct')