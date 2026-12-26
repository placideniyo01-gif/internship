
from django.db import models
from django.contrib.auth.models import User

class Deposit(models.Model):

    STATUS_CHOICES = (
        ("Pending", "Pending"),
        ("Approved", "Approved"),
        ("Rejected", "Rejected"),
    )

    user = models.ForeignKey(
        User,
        on_delete=models.CASCADE
    )

    amount = models.DecimalField(
        max_digits=12,
        decimal_places=2
    )

    proof = models.ImageField(
        upload_to="proofs/",
        blank=True,
        null=True
    )

    status = models.CharField(
        max_length=20,
        choices=STATUS_CHOICES,
        default="Pending"
    )
    notification_sent = models.BooleanField(default=False)
    credited = models.BooleanField(
        default=False
    )

    created_at = models.DateTimeField(
        auto_now_add=True
    )

    # Promocode information
    promo_code = models.CharField(
        max_length=30,
        blank=True,
        default=""
    )

    promo_tier = models.PositiveSmallIntegerField(
        null=True,
        blank=True
    )

    bonus_rate = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        default=0
    )

    bonus_amount = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        default=0
    )

    bonus_secured = models.BooleanField(
        default=False
    )

    bonus_revoked = models.BooleanField(
        default=False
    )

class UserPromoCode(models.Model):

    TIER_CHOICES = (
        (1, "50-99 USDT"),
        (2, "100-299 USDT"),
        (3, "300-999 USDT"),
        (4, "1000+ USDT"),
    )

    user = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name="promo_codes"
    )

    tier = models.PositiveSmallIntegerField(
        choices=TIER_CHOICES
    )
    code = models.CharField(
        max_length=30,
        unique=True,
        null=True,
        blank=True
    )
    STATUS_CHOICES = (
        ("Generated", "Generated"),
        ("Reserved", "Reserved"),
        ("Used", "Used"),
    )

    status = models.CharField(
        max_length=20,
        choices=STATUS_CHOICES,
        default="Generated"
    )

    deposit = models.OneToOneField(
        "Deposit",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="promo_redemption"
    )

    created_at = models.DateTimeField(
        auto_now_add=True
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["user", "tier"],
                name="unique_user_promo_tier"
            )
        ]

    def __str__(self):
        return f"{self.user.username} - {self.code}"

from django.utils import timezone

class ReferralBonus(models.Model):

    referrer = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name="earned_referrals"
    )

    referred_user = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name="joined_by_referral"
    )

    rate = models.DecimalField(
        max_digits=5,
        decimal_places=3
    )

    started_at = models.DateTimeField(
        default=timezone.now
    )

    active = models.BooleanField(
        default=True
    )

    def __str__(self):
        return (
            f"{self.referrer.username}"
            f" -> "
            f"{self.referred_user.username}"
        )
        
class Withdrawal(models.Model):

    STATUS_CHOICES = (
        ("Pending", "Pending"),
        ("Approved", "Approved"),
        ("Rejected", "Rejected"),
    )

    user = models.ForeignKey(
        User,
        on_delete=models.CASCADE
    )

    amount = models.DecimalField(
        max_digits=12,
        decimal_places=2
    )

    wallet_address = models.CharField(
        max_length=255
    )

    status = models.CharField(
        max_length=20,
        choices=STATUS_CHOICES,
        default="Pending"
    )

    processed = models.BooleanField(
        default=False
    )

    created_at = models.DateTimeField(
        auto_now_add=True
    )

    notification_sent = models.BooleanField(
        default=False
    )
    def __str__(self):
        return f"{self.user.username} - {self.amount}"

class ProfitClaim(models.Model):

    user = models.ForeignKey(
        User,
        on_delete=models.CASCADE
    )

    amount = models.DecimalField(
        max_digits=12,
        decimal_places=2
    )

    created_at = models.DateTimeField(
        auto_now_add=True
    )

    def __str__(self):
        return self.user.username

class InternshipTransfer(models.Model):

    STATUS_CHOICES = (
        ("SUCCESS", "Success"),
        ("FAILED", "Failed"),
        ("PENDING", "Pending"),
    )

    user = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name="sent_internship_transfers"
    )

    receiver = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name="received_internship_transfers",
        null=True,
        blank=True
    )

    receiver_username = models.CharField(
        max_length=150
    )

    amount = models.DecimalField(
        max_digits=12,
        decimal_places=2
    )

    status = models.CharField(
        max_length=20,
        choices=STATUS_CHOICES,
        default="SUCCESS"
    )

    seen_by_receiver = models.BooleanField(default=False)
    seen_by_sender = models.BooleanField(default=False)
    
    created_at = models.DateTimeField(
        auto_now_add=True
    )

    def __str__(self):
        return f"{self.user.username} -> {self.receiver_username}"
