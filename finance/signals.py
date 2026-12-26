
from decimal import Decimal

from django.db import transaction
from django.db.models.signals import post_save
from django.dispatch import receiver
from django.utils import timezone

from .models import Deposit, Withdrawal, UserPromoCode
from .promo_utils import revoke_unsecured_promos
from accounts.models import Profile
from accounts.interest import settle_interest
from accounts.referral_utils import activate_referral_from_first_funding


ZERO = Decimal("0")


# =====================================================
# DEPOSIT SIGNAL
# Credits deposit + promocode bonus.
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

    # Release promocode when an uncredited deposit is rejected.
    if deposit.status == "Rejected" and not deposit.credited:

        promo_record = UserPromoCode.objects.select_for_update().filter(
            deposit=deposit
        ).first()

        if promo_record and promo_record.status == "Reserved":

            promo_record.status = "Generated"
            promo_record.deposit = None

            promo_record.save(
                update_fields=["status", "deposit"]
            )

            # Remove promo data from the rejected deposit.
            deposit.promo_code = ""
            deposit.promo_tier = None
            deposit.bonus_rate = ZERO
            deposit.bonus_amount = ZERO

            deposit.save(
                update_fields=[
                    "promo_code",
                    "promo_tier",
                    "bonus_rate",
                    "bonus_amount",
                ]
            )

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

    bonus = deposit.bonus_amount or ZERO

    if bonus < ZERO:
        bonus = ZERO

    total_credit = deposit.amount + bonus

    profile.balance = (
        profile.balance or ZERO
    ) + total_credit

    profile.total_deposit = (
        profile.total_deposit or ZERO
    ) + deposit.amount

    profile.save(
        update_fields=[
            "balance",
            "total_deposit",
        ]
    )

    # Activate referral using deposit amount only.
    activate_referral_from_first_funding(
        deposit.user,
        deposit.amount
    )

    # Mark promocode as Used after approval.
    promo_record = UserPromoCode.objects.select_for_update().filter(
        deposit=deposit
    ).first()

    if promo_record:
        promo_record.status = "Used"
        promo_record.save(update_fields=["status"])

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

    settle_interest(
        withdrawal.user,
        now
    )

    profile = Profile.objects.select_for_update().get(
        user=withdrawal.user
    )

    # Revoke all unsecured promo bonuses first.
    revoked, revoked_amount = revoke_unsecured_promos(
        profile,
        withdrawal.user
    )

    if not revoked:
        withdrawal.status = "Pending"
        withdrawal.save(update_fields=["status"])
        instance.status = "Pending"
        return

    available_balance = profile.balance or ZERO

    if available_balance >= withdrawal.amount:

        profile.balance = available_balance - withdrawal.amount

        profile.save(update_fields=["balance"])

        withdrawal.processed = True
        withdrawal.save(update_fields=["processed"])

        instance.processed = True

    else:

        withdrawal.status = "Pending"
        withdrawal.save(update_fields=["status"])

        instance.status = "Pending"