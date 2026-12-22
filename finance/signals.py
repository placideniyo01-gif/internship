from decimal import Decimal

from django.db import transaction
from django.db.models.signals import post_save
from django.dispatch import receiver
from django.utils import timezone

from .models import Deposit, Withdrawal

from accounts.models import Profile
from accounts.interest import settle_interest
from accounts.referral_utils import activate_referral_from_first_funding


ZERO = Decimal("0")


# =====================================================
# DEPOSIT SIGNAL
# Credits Available Balance.
# Activates referral on first funding.
# Processes each deposit only once.
# =====================================================

@receiver(post_save, sender=Deposit)
@transaction.atomic
def credit_balance(sender, instance, **kwargs):

    try:
        deposit = Deposit.objects.select_for_update().get(
            pk=instance.pk
        )

    except Deposit.DoesNotExist:
        return

    if deposit.status != "Approved" or deposit.credited:
        return

    now = timezone.now()

    profile, wallet = settle_interest(
        deposit.user,
        now
    )

    profile = Profile.objects.select_for_update().get(
        user=deposit.user
    )

    profile.balance = (
        profile.balance or ZERO
    ) + deposit.amount

    profile.total_deposit = (
        profile.total_deposit or ZERO
    ) + deposit.amount

    profile.save(
        update_fields=[
            "balance",
            "total_deposit",
        ]
    )

    # Activate referral using the first funding amount.
    # The helper prevents duplicate ReferralDeposit records.
    activate_referral_from_first_funding(
        deposit.user,
        deposit.amount
    )

    deposit.credited = True

    deposit.save(
        update_fields=["credited"]
    )

    instance.credited = True


# =====================================================
# WITHDRAWAL SIGNAL
# Deducts Available Balance only.
# Never deducts blocked_amount.
# Processes each withdrawal only once.
# =====================================================

@receiver(post_save, sender=Withdrawal)
@transaction.atomic
def process_withdrawal(sender, instance, **kwargs):

    try:
        withdrawal = Withdrawal.objects.select_for_update().get(
            pk=instance.pk
        )

    except Withdrawal.DoesNotExist:
        return

    if withdrawal.status != "Approved" or withdrawal.processed:
        return

    now = timezone.now()

    profile, wallet = settle_interest(
        withdrawal.user,
        now
    )

    available_balance = (
        profile.balance or ZERO
    )

    if available_balance >= withdrawal.amount:

        profile.balance = (
            available_balance - withdrawal.amount
        )

        profile.save(
            update_fields=["balance"]
        )

        withdrawal.processed = True

        withdrawal.save(
            update_fields=["processed"]
        )

        instance.processed = True

    else:

        withdrawal.status = "Pending"

        withdrawal.save(
            update_fields=["status"]
        )

        instance.status = "Pending"