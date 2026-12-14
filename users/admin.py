from django.contrib import admin
from .models import Profile


@admin.register(Profile)
class ProfileAdmin(admin.ModelAdmin):
    list_display = ('user', 'last_name', 'first_name', 'middle_name', 'group', 'total_score')
    search_fields = ('user__username', 'last_name', 'first_name', 'middle_name', 'group', 'institute')
