from django import forms
from django.contrib.auth.forms import UserCreationForm
from django.contrib.auth.models import User
from .models import Profile


class RegisterForm(UserCreationForm):
    email = forms.EmailField(required=True)
    last_name = forms.CharField(label='Фамилия', max_length=100, required=True)
    first_name = forms.CharField(label='Имя', max_length=100, required=True)
    middle_name = forms.CharField(label='Отчество', max_length=100, required=False)
    group = forms.CharField(label='Группа', max_length=50, required=True)
    institute = forms.CharField(label='Институт', max_length=150, required=True)

    class Meta:
        model = User
        fields = ['username', 'email', 'password1', 'password2']

    def save(self, commit=True):
        user = super().save(commit=False)
        if commit:
            user.save()
            profile, _ = Profile.objects.get_or_create(user=user)
            profile.last_name = self.cleaned_data['last_name']
            profile.first_name = self.cleaned_data['first_name']
            profile.middle_name = self.cleaned_data['middle_name']
            profile.group = self.cleaned_data['group']
            profile.institute = self.cleaned_data['institute']
            profile.save()
        return user


class ProfileForm(forms.ModelForm):
    class Meta:
        model = Profile
        fields = ['last_name', 'first_name', 'middle_name', 'group', 'institute']
