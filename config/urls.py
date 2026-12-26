from django.contrib import admin
from django.urls import path, include
from django.conf import settings
from django.conf.urls.static import static

from rating import views as rating_views
from users import views as user_views

urlpatterns = [
    path('rating/', rating_views.rating_view, name='rating'),
    path('profile/', user_views.profile_view, name='profile'),
    path('profile/edit/', user_views.edit_profile, name='edit_profile'),
    path('profile/<int:user_id>/', user_views.public_profile, name='public_profile'),
    path('admin/', admin.site.urls),
    path('', include('tests.urls')),
    path('auth/', include('users.urls')),
] + static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)