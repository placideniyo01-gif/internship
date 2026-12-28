
import json
import logging
import secrets
from decimal import Decimal, InvalidOperation
from datetime import timedelta

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.contrib.auth.models import User
from django.db import transaction
from django.http import JsonResponse
from django.shortcuts import render, redirect
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_http_methods, require_POST

from accounts.interest import settle_interest
from accounts.models import Profile, Referral

from .models import (
    Deposit,
    Withdrawal,
    InternshipTransfer,
    UserPromoCode,
)
from .forms import WithdrawalForm
from .promo_utils import revoke_unsecured_promos

logger = logging.getLogger(__name__)

PENDING_WITHDRAWAL_SESSION_KEY = "pending_withdrawal"
WITHDRAWAL_CONFIRMATION_TIMEOUT = 600

# =====================================================
# GENERATE USER PROMOCODE
# Each user can use each tier only once.
# =====================================================

@login_required
@require_POST
def generate_promocode(request):
    action = request.POST.get("action", "").strip().lower()

    tiers = [
        {
            "tier": 1,
            "label": "50 – 99.99 USDT",
            "rate": "5",
            "minimum": "50",
            "maximum": "99.99",
        },
        {
            "tier": 2,
            "label": "100 – 299.99 USDT",
            "rate": "7",
            "minimum": "100",
            "maximum": "299.99",
        },
        {
            "tier": 3,
            "label": "300 – 999.99 USDT",
            "rate": "10",
            "minimum": "300",
            "maximum": "999.99",
        },
        {
            "tier": 4,
            "label": "1000+ USDT",
            "rate": "13",
            "minimum": "1000",
            "maximum": None,
        },
    ]

    if action == "available":
        existing_tiers = set(
            UserPromoCode.objects.filter(
                user=request.user
            ).values_list("tier", flat=True)
        )

        available = [
            tier for tier in tiers
            if tier["tier"] not in existing_tiers
        ]

        reusable = list(
            UserPromoCode.objects.filter(
                user=request.user,
                status="Generated",
                code__isnull=False,
            ).values("tier", "code")
        )

        return JsonResponse({
            "success": True,
            "available": available,
            "reusable": reusable,
            "message": (
                "No more promocodes available."
                if not available and not reusable
                else ""
            ),
        })

    if action == "generate":
        try:
            tier_number = int(request.POST.get("tier", ""))
        except (TypeError, ValueError):
            return JsonResponse({
                "success": False,
                "message": "Please select a valid promocode range.",
            }, status=400)

        selected_tier = next(
            (item for item in tiers if item["tier"] == tier_number),
            None,
        )

        if not selected_tier:
            return JsonResponse({
                "success": False,
                "message": "Invalid promocode range.",
            }, status=400)

        with transaction.atomic():
            existing = UserPromoCode.objects.select_for_update().filter(
                user=request.user,
                tier=tier_number,
            ).first()

            if existing:
                if existing.status != "Generated":
                    return JsonResponse({
                        "success": False,
                        "message": "This promocode range is no longer available.",
                    }, status=400)

                if not existing.code:
                    existing.code = "USDT" + secrets.token_hex(5).upper()
                    existing.save(update_fields=["code"])

                code = existing.code
            else:
                code = "USDT" + secrets.token_hex(5).upper()

                UserPromoCode.objects.create(
                    user=request.user,
                    tier=tier_number,
                    code=code,
                    status="Generated",
                )

        return JsonResponse({
            "success": True,
            "code": code,
            "tier": tier_number,
            "label": selected_tier["label"],
            "bonus_rate": selected_tier["rate"],
            "minimum": selected_tier["minimum"],
            "maximum": selected_tier["maximum"],
            "message": "Promocode generated successfully.",
        })

    return JsonResponse({
        "success": False,
        "message": "Invalid promocode request.",
    }, status=400)
# =====================================================
# DEPOSIT
# Minimum deposit: 25 USDT
# =====================================================

@login_required
def deposit(request):

    if request.method == "POST":

        try:
            amount = Decimal(
                request.POST.get("amount", "").strip()
            )
        except (InvalidOperation, TypeError, ValueError):
            messages.error(request, "Please enter a valid deposit amount.")
            return redirect("deposit")

        if not amount.is_finite() or amount < Decimal("25"):
            messages.error(request, "Minimum deposit is 25 USDT.")
            return redirect("deposit")

        if amount != amount.quantize(Decimal("0.01")):
            messages.error(
                request,
                "Deposit amount cannot have more than 2 decimal places."
            )
            return redirect("deposit")

        proof = request.FILES.get("proof")

        if not proof:
            messages.error(request, "Please upload your deposit proof.")
            return redirect("deposit")

        promo_code = request.POST.get("promo_code", "").strip().upper()

        bonus_rate = Decimal("0")
        bonus_amount = Decimal("0")
        promo_tier = None
        promo_record = None

        if promo_code:

            if amount < Decimal("50"):
                messages.error(
                    request,
                    "Promocodes are available from 50 USDT."
                )
                return redirect("deposit")

            if amount < Decimal("100"):
                expected_tier = 1
                bonus_rate = Decimal("5")
            elif amount < Decimal("300"):
                expected_tier = 2
                bonus_rate = Decimal("7")
            elif amount < Decimal("1000"):
                expected_tier = 3
                bonus_rate = Decimal("10")
            else:
                expected_tier = 4
                bonus_rate = Decimal("13")

            with transaction.atomic():

                promo_record = UserPromoCode.objects.select_for_update().filter(
                    code=promo_code,
                    user=request.user
                ).first()

                if not promo_record:
                    messages.error(
                        request,
                        "Invalid promocode or this code does not belong to you."
                    )
                    return redirect("deposit")

                if promo_record.status != "Generated":
                    messages.error(
                        request,
                        "This promocode has already been used or reserved."
                    )
                    return redirect("deposit")

                if promo_record.tier != expected_tier:
                    messages.error(
                        request,
                        "This promocode does not match your deposit amount."
                    )
                    return redirect("deposit")

                bonus_amount = (
                    amount * bonus_rate / Decimal("100")
                ).quantize(Decimal("0.01"))

                deposit_record = Deposit.objects.create(
                    user=request.user,
                    amount=amount,
                    proof=proof,
                    status="Pending",
                    promo_code=promo_code,
                    promo_tier=expected_tier,
                    bonus_rate=bonus_rate,
                    bonus_amount=bonus_amount,
                )

                promo_record.status = "Reserved"
                promo_record.deposit = deposit_record
                promo_record.save(
                    update_fields=["status", "deposit"]
                )

        else:

            Deposit.objects.create(
                user=request.user,
                amount=amount,
                proof=proof,
                status="Pending"
            )

        messages.success(
            request,
            "Deposit submitted successfully. Please wait for approval."
        )

        return redirect("dashboard")

    return render(request, "finance/deposit.html")
# =====================================================
# DEPOSIT AND TRANSACTION HISTORY
# =====================================================

@login_required
def deposit_history(request):

    deposits = Deposit.objects.filter(
        user=request.user
    ).order_by("-created_at")

    withdrawals = Withdrawal.objects.filter(
        user=request.user
    ).order_by("-created_at")

    sent_internal_transfers = InternshipTransfer.objects.filter(
        user=request.user,
        receiver__isnull=False
    ).select_related(
        "receiver"
    ).order_by("-created_at")

    received_internal_transfers = InternshipTransfer.objects.filter(
        receiver=request.user
    ).select_related(
        "user"
    ).order_by("-created_at")

    return render(
        request,
        "finance/deposit_history.html",
        {
            "deposits": deposits,
            "withdrawals": withdrawals,
            "sent_internal_transfers": sent_internal_transfers,
            "received_internal_transfers": received_internal_transfers,
        }
    )


# =====================================================
# WITHDRAWAL VALIDATION
# Available Balance ONLY
# =====================================================

def validate_withdrawal_request(user, amount, settle=True):

    if not amount.is_finite() or amount <= Decimal("0"):
        return "Please enter a valid withdrawal amount."

    if amount != amount.quantize(Decimal("0.01")):
        return "Amount cannot have more than 2 decimal places."

    # Unlock expired blocked funds before checking balance.
    if settle:
        settle_interest(user, timezone.now())

    active_referrals = Referral.objects.filter(
        referrer=user,
        referred_user__profile__total_deposit__gt=0
    ).count()

    if active_referrals < 2 and amount < Decimal("50"):
        return "Minimum withdrawal is 50 USDT."

    last_withdrawal = Withdrawal.objects.filter(
        user=user
    ).order_by("-created_at").first()

    if last_withdrawal:

        next_date = last_withdrawal.created_at + timedelta(days=7)

        if timezone.now() < next_date:
            return (
                "You can only withdraw once every 7 days. "
                f"Next withdrawal: {next_date.strftime('%d %b %Y')}."
            )

    profile = Profile.objects.get(user=user)

    # IMPORTANT:
    # Only available balance can be withdrawn.
    # blocked_amount is never included here.
    if amount > profile.balance:
        return "Insufficient available balance."

    return None


# =====================================================
# WITHDRAWAL FORM
# Prepares confirmation only.
# Does NOT create a Withdrawal record.
# =====================================================

@login_required
def withdraw(request):

    # Settle interest and unlock expired blocked funds first.
    settle_interest(request.user, timezone.now())

    profile, created = Profile.objects.get_or_create(
        user=request.user
    )

    if request.method == "POST":

        form = WithdrawalForm(request.POST)

        if form.is_valid():

            amount = form.cleaned_data["amount"]
            wallet_address = form.cleaned_data["wallet_address"].strip()

            error = validate_withdrawal_request(
                request.user,
                amount,
                settle=False
            )

            if error:
                form.add_error(None, error)

            else:

                request.session[PENDING_WITHDRAWAL_SESSION_KEY] = {
                    "amount": str(amount),
                    "wallet_address": wallet_address,
                    "created_at": timezone.now().timestamp(),
                }

                request.session.modified = True

                return redirect("withdraw_confirm")

    else:
        form = WithdrawalForm()

    # Refresh profile after settlement.
    profile.refresh_from_db()

    return render(
        request,
        "finance/withdraw.html",
        {
            "form": form,
            "balance": profile.balance,
        }
    )


# =====================================================
# WITHDRAWAL CONFIRMATION
# Creates request ONLY after Confirm is clicked.
# =====================================================

@login_required
@require_http_methods(["GET", "POST"])
def withdraw_confirm(request):

    pending = request.session.get(
        PENDING_WITHDRAWAL_SESSION_KEY
    )

    if not pending:
        messages.error(
            request,
            "No pending withdrawal confirmation was found."
        )
        return redirect("withdraw")

    try:
        amount = Decimal(pending["amount"])
        wallet_address = pending["wallet_address"]
        created_at = float(pending["created_at"])

    except (KeyError, InvalidOperation, TypeError, ValueError):
        request.session.pop(PENDING_WITHDRAWAL_SESSION_KEY, None)
        messages.error(
            request,
            "Invalid withdrawal confirmation. Please try again."
        )
        return redirect("withdraw")

    if not amount.is_finite() or amount <= Decimal("0"):
        request.session.pop(PENDING_WITHDRAWAL_SESSION_KEY, None)
        messages.error(request, "Invalid withdrawal amount.")
        return redirect("withdraw")

    if timezone.now().timestamp() - created_at > WITHDRAWAL_CONFIRMATION_TIMEOUT:
        request.session.pop(PENDING_WITHDRAWAL_SESSION_KEY, None)
        messages.error(
            request,
            "Withdrawal confirmation expired. Please submit again."
        )
        return redirect("withdraw")

    # GET: Display confirmation only. Do not change any balance.
    if request.method != "POST":

        profile = Profile.objects.get(user=request.user)

        remaining_balance = profile.balance - amount

        return render(
            request,
            "finance/withdraw_confirm.html",
            {
                "amount": amount,
                "wallet_address": wallet_address,
                "balance": profile.balance,
                "remaining_balance": remaining_balance,
            }
        )

    # POST: User confirmed withdrawal.
    with transaction.atomic():

        settle_interest(request.user, timezone.now())

        locked_profile = Profile.objects.select_for_update().get(
            user=request.user
        )

        # Revoke all unsecured promo bonuses first.
        revoked, revoked_amount = revoke_unsecured_promos(
            locked_profile,
            request.user
        )

        if not revoked:
            request.session.pop(PENDING_WITHDRAWAL_SESSION_KEY, None)
            messages.error(
                request,
                "Your available balance is insufficient to revoke the "
                "full unsecured promo bonus. Withdrawal cannot proceed."
            )
            return redirect("withdraw")

        # Recheck all withdrawal rules.
        error = validate_withdrawal_request(
            request.user,
            amount,
            settle=False
        )

        if error:
            request.session.pop(PENDING_WITHDRAWAL_SESSION_KEY, None)
            messages.error(request, error)
            return redirect("withdraw")

        if amount > locked_profile.balance:
            request.session.pop(PENDING_WITHDRAWAL_SESSION_KEY, None)
            messages.error(
                request,
                "Insufficient available balance."
            )
            return redirect("withdraw")

        Withdrawal.objects.create(
            user=request.user,
            amount=amount,
            wallet_address=wallet_address,
            status="Pending"
        )

        request.session.pop(PENDING_WITHDRAWAL_SESSION_KEY, None)

    messages.success(
        request,
        "Withdrawal request submitted successfully. Please wait for admin approval."
    )

    return redirect("dashboard")
# =====================================================
# CANCEL WITHDRAWAL CONFIRMATION
# =====================================================

@login_required
@require_POST
def cancel_withdraw(request):

    request.session.pop(
        PENDING_WITHDRAWAL_SESSION_KEY,
        None
    )

    messages.info(
        request,
        "Withdrawal cancelled. No request was submitted."
    )

    return redirect("withdraw")


# =====================================================
# EXTERNAL WALLET TRANSFER API
# Credits Available Balance only.
# =====================================================

@csrf_exempt
@require_POST
def receive_wallet_transfer(request):

    try:
        data = json.loads(request.body)

        if not isinstance(data, dict):
            return JsonResponse(
                {
                    "success": False,
                    "message": "Invalid request data."
                },
                status=400
            )

        api_secret = getattr(
            settings,
            "API_TRANSFER_SECRET",
            None
        )

        if not api_secret or data.get("secret_key") != api_secret:
            return JsonResponse(
                {
                    "success": False,
                    "message": "Unauthorized."
                },
                status=401
            )

        username = data.get("username")

        if not username:
            return JsonResponse(
                {
                    "success": False,
                    "message": "Username is required."
                },
                status=400
            )

        try:
            amount = Decimal(
                str(data.get("amount", ""))
            )

        except (InvalidOperation, TypeError, ValueError):
            return JsonResponse(
                {
                    "success": False,
                    "message": "Invalid transfer amount."
                },
                status=400
            )

        if not amount.is_finite() or amount <= Decimal("0"):
            return JsonResponse(
                {
                    "success": False,
                    "message": "Transfer amount must be greater than zero."
                },
                status=400
            )

        if amount != amount.quantize(Decimal("0.01")):
            return JsonResponse(
                {
                    "success": False,
                    "message": "Amount cannot have more than 2 decimal places."
                },
                status=400
            )

        user = User.objects.filter(
            username=username
        ).first()

        if not user:
            return JsonResponse(
                {
                    "success": False,
                    "message": "Username not found."
                },
                status=404
            )

        with transaction.atomic():

            # Settle expired blocks first.
            settle_interest(
                user,
                timezone.now()
            )

            profile = Profile.objects.select_for_update().get(
                user=user
            )

            # External transfer increases available balance.
            # It does not increase blocked amount.
            profile.balance += amount

            profile.save(
                update_fields=["balance"]
            )

            InternshipTransfer.objects.create(
                user=user,
                receiver=None,
                receiver_username=user.username,
                amount=amount,
                status="SUCCESS"
            )

        return JsonResponse(
            {
                "success": True,
                "message": "Transfer completed successfully."
            }
        )

    except json.JSONDecodeError:
        return JsonResponse(
            {
                "success": False,
                "message": "Invalid JSON data."
            },
            status=400
        )

    except Exception:
        logger.exception(
            "External wallet transfer failed."
        )

        return JsonResponse(
            {
                "success": False,
                "message": "Transfer could not be completed."
            },
            status=500
        )
