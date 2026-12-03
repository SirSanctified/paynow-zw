from django.urls import path

from . import views

urlpatterns = [
    path("bookings/<int:booking_id>/pay/ecocash", views.pay_with_ecocash),
    path("payments/paynow/result", views.paynow_result),
    path("payments/<str:reference>", views.payment_status),
]
