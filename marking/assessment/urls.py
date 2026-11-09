from django.urls import path

from . import views


urlpatterns = [
    path('', views.dashboard, name='dashboard'),
    path('problems/<int:problem_id>/', views.problem_detail, name='problem'),
    path('assessments/<int:assignment_id>/<str:student_code>/', views.assessment_detail, name='assessment'),
    path('assessments/<int:assignment_id>/<str:student_code>/reopen/', views.assessment_reopen, name='assessment_reopen'),
]
