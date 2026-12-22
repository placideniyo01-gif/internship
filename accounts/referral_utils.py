from decimal import Decimal

from django.db import transaction

from accounts.models import Referral, ReferralDeposit


ZERO = Decimal("0")


@transaction.atomic
def activate_referral_from_first_funding(user, amount):

    amount = Decimal(str(amount))

    if amount <= ZERO:
        return None

    referral = (
        Referral.objects
        .select_for_update()
        .filter(referred_user=user)
        .first()
    )

    if not referral:
        return None

    existing = (
        ReferralDeposit.objects
        .select_for_update()
        .filter(referral=referral)
        .first()
    )

    if existing:
        return existing

    if amount < Decimal("100"):
        rate = Decimal("0.001")

    elif amount < Decimal("500"):
        rate = Decimal("0.002")

    else:
        rate = Decimal("0.003")

    return ReferralDeposit.objects.create(
        referral=referral,
        deposit_amount=amount,
        bonus_rate=rate,
    )