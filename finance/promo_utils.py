from decimal import Decimal


from .models import Deposit

ZERO = Decimal("0")


def get_unsecured_promos(user):
    return (
        Deposit.objects
        .select_for_update()
        .filter(
            user=user,
            credited=True,
            bonus_amount__gt=ZERO,
            bonus_secured=False,
            bonus_revoked=False,
        )
        .order_by("id")
    )


def get_required_promo_block(user):
    deposits = list(get_unsecured_promos(user))

    required = sum(
        (
            deposit.amount + deposit.bonus_amount
            for deposit in deposits
        ),
        ZERO,
    )

    return deposits, required


def secure_unsecured_promos(user, block_amount):
    deposits, required = get_required_promo_block(user)

    if not deposits:
        return True, ZERO

    if block_amount < required:
        return False, required

    for deposit in deposits:
        deposit.bonus_secured = True
        deposit.save(update_fields=["bonus_secured"])

    return True, required


def revoke_unsecured_promos(profile, user):
    deposits = list(get_unsecured_promos(user))

    if not deposits:
        return True, ZERO

    total_bonus = sum(
        (deposit.bonus_amount for deposit in deposits),
        ZERO,
    )

    available = profile.balance or ZERO

    # Never revoke only part of the outstanding bonus.
    if available < total_bonus:
        return False, total_bonus

    profile.balance = available - total_bonus
    profile.save(update_fields=["balance"])

    for deposit in deposits:
        deposit.bonus_revoked = True
        deposit.save(update_fields=["bonus_revoked"])

    return True, total_bonus
