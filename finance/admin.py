
from decimal import Decimal

from django.contrib import admin, messages
from django.core.exceptions import ValidationError
from django.forms.models import BaseModelFormSet
from django.utils.html import format_html

from .models import Deposit, Withdrawal, ProfitClaim


# =====================================================
# PROTECTED BULK STATUS EDITING
# =====================================================

class ProtectedDepositFormSet(BaseModelFormSet):

    def clean(self):
        super().clean()

        for form in self.forms:
            if (
                form.instance.pk
                and "status" in form.changed_data
                and form.instance.credited
            ):
                raise ValidationError(
                    "A credited deposit cannot have its status changed."
                )


class ProtectedWithdrawalFormSet(BaseModelFormSet):

    def clean(self):
        super().clean()

        for form in self.forms:
            if (
                form.instance.pk
                and "status" in form.changed_data
                and form.instance.processed
            ):
                raise ValidationError(
                    "A processed withdrawal cannot have its status changed."
                )


# =====================================================
# DEPOSIT ADMIN
# =====================================================

@admin.register(Deposit)
class DepositAdmin(admin.ModelAdmin):

    list_display = (
        "user",
        "amount",
        "promo_code",
        "bonus_rate",
        "bonus_amount",
        "total_credit",
        "status",
        "view_proof",
        "credited",
        "created_at",
    )

    list_editable = ("status",)

    list_filter = (
        "status",
        "credited",
        "created_at",
    )

    search_fields = (
        "user__username",
        "promo_code",
    )

    readonly_fields = (
        "user",
        "amount",
        "promo_code",
        "promo_tier",
        "bonus_rate",
        "bonus_amount",
        "total_credit",
        "proof",
        "view_proof",
        "credited",
        "created_at",
    )

    fields = (
        "user",
        "amount",
        "promo_code",
        "promo_tier",
        "bonus_rate",
        "bonus_amount",
        "total_credit",
        "proof",
        "view_proof",
        "status",
        "credited",
        "created_at",
    )

    def get_changelist_formset(self, request, **kwargs):
        kwargs["formset"] = ProtectedDepositFormSet
        return super().get_changelist_formset(request, **kwargs)

    @admin.display(description="Total Credit")
    def total_credit(self, obj):
        return obj.amount + (obj.bonus_amount or Decimal("0"))

    @admin.display(description="Proof")
    def view_proof(self, obj):
        if obj.proof:
            return format_html(
                '<a href="{}" target="_blank" rel="noopener">'
                'View Proof</a>',
                obj.proof.url
            )
        return "No Proof"

    def save_model(self, request, obj, form, change):

        if change:
            old = Deposit.objects.get(pk=obj.pk)

            if old.credited:
                obj.status = old.status

                messages.warning(
                    request,
                    f"Deposit belonging to {obj.user.username} "
                    "was already credited. Its status cannot be changed."
                )

        super().save_model(request, obj, form, change)


# =====================================================
# WITHDRAWAL ADMIN
# =====================================================

@admin.register(Withdrawal)
class WithdrawalAdmin(admin.ModelAdmin):

    list_display = (
        "user",
        "amount",
        "wallet_address",
        "status",
        "processed",
        "created_at",
    )

    list_editable = ("status",)

    search_fields = (
        "user__username",
        "wallet_address",
    )

    list_filter = (
        "status",
        "processed",
        "created_at",
    )

    readonly_fields = (
        "user",
        "amount",
        "wallet_address",
        "processed",
        "created_at",
    )

    fields = (
        "user",
        "amount",
        "wallet_address",
        "status",
        "processed",
        "created_at",
    )

    def get_changelist_formset(self, request, **kwargs):
        kwargs["formset"] = ProtectedWithdrawalFormSet
        return super().get_changelist_formset(request, **kwargs)

    def save_model(self, request, obj, form, change):

        if change:
            old = Withdrawal.objects.get(pk=obj.pk)

            if old.processed:
                obj.status = old.status

                messages.warning(
                    request,
                    f"Withdrawal belonging to {obj.user.username} "
                    "was already processed. Its status cannot be changed."
                )

        super().save_model(request, obj, form, change)


# =====================================================
# PROFIT CLAIM ADMIN
# =====================================================

@admin.register(ProfitClaim)
class ProfitClaimAdmin(admin.ModelAdmin):

    list_display = (
        "user",
        "amount",
        "created_at",
    )

    search_fields = ("user__username",)

    list_filter = ("created_at",)
