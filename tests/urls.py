from django.urls import path

from . import views
from . import manage_views

urlpatterns = [
    path('', views.home, name='home'),
    path('tests/', views.test_list, name='test_list'),
    path('tests/<int:test_id>/', views.start_test, name='start_test'),
    path('tests/<int:test_id>/favorite/', views.toggle_favorite, name='toggle_favorite'),
    path('result/<int:attempt_id>/', views.test_result, name='test_result'),
    path('favorites/', views.favorites_view, name='favorites'),
    path('mistakes/', views.mistakes_view, name='mistakes'),
    path('mistakes/practice/', views.practice_view, name='practice'),

    path('manage/', manage_views.manage_tests, name='manage_tests'),
    path('manage/test/from-pdf/', manage_views.manage_generate_quiz, name='manage_generate_quiz'),
    path('manage/test/<int:test_id>/generation/', manage_views.manage_quiz_progress, name='manage_quiz_progress'),
    path('manage/lecture-batch/<int:batch_id>/run/', manage_views.manage_quiz_batch, name='manage_quiz_batch'),
    path('manage/test/new/', manage_views.manage_test_new, name='manage_test_new'),
    path('manage/test/<int:test_id>/edit/', manage_views.manage_test_edit, name='manage_test_edit'),
    path('manage/test/<int:test_id>/delete/', manage_views.manage_test_delete, name='manage_test_delete'),
    path('manage/test/<int:test_id>/questions/', manage_views.manage_questions, name='manage_questions'),
    path('manage/test/<int:test_id>/question/new/', manage_views.manage_question_edit, name='manage_question_new'),
    path('manage/questions/similar/', manage_views.manage_similar_questions, name='manage_similar_questions'),
    path('manage/question/<int:question_id>/edit/', manage_views.manage_question_edit, name='manage_question_edit'),
    path('manage/question/<int:question_id>/delete/', manage_views.manage_question_delete, name='manage_question_delete'),
    path('manage/clear-stats/', manage_views.manage_clear_stats, name='manage_clear_stats'),

    path('teacher/', manage_views.teacher_dashboard, name='teacher_dashboard'),
    path('teacher/export/', manage_views.export_csv, name='export_csv'),
]
