from django.db import models


class Booking(models.Model):
    """A room booking that's confirmed once its deposit is paid."""

    title = models.CharField(max_length=200)
    deposit = models.DecimalField(max_digits=12, decimal_places=2)
    confirmed = models.BooleanField(default=False)


class PaynowPayment(models.Model):
    """One attempt to pay a booking's deposit through Paynow."""

    booking = models.ForeignKey(Booking, on_delete=models.CASCADE, related_name="payments")
    reference = models.CharField(max_length=64, unique=True)
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    status = models.CharField(max_length=32, default="Created")
    paid = models.BooleanField(default=False)
    poll_url = models.URLField(max_length=500, blank=True)
    merchant_trace = models.CharField(max_length=32, blank=True)
    paynow_reference = models.CharField(max_length=64, blank=True)
    last_message = models.TextField(blank=True)  # the raw, verified message
    updated_at = models.DateTimeField(auto_now=True)
