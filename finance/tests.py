
from decimal import Decimal
from unittest.mock import patch
from django.test import override_settings
from django.urls import reverse
from django.contrib.auth import get_user_model
from django.db import transaction
from django.test import TestCase
from django.core.files.uploadedfile import SimpleUploadedFile
from accounts.models import Profile
from finance.models import Deposit, UserPromoCode, Withdrawal
from django.utils import timezone
from finance.promo_utils import (
    secure_unsecured_promos,
    revoke_unsecured_promos,
)
from django.test import override_settings
from django.urls import reverse

User = get_user_model()


class PromoBonusTests(TestCase):

    def setUp(self):
        self.user = User.objects.create_user(
            username="promo_test_user",
            password="test-password-123",
        )

        self.profile = Profile.objects.get(user=self.user)
        self.profile.balance = Decimal("500.00")
        self.profile.save(update_fields=["balance"])

    def create_promo_deposit(
        self,
        amount="100.00",
        bonus="7.00",
        secured=False,
        revoked=False,
    ):
        return Deposit.objects.create(
            user=self.user,
            amount=Decimal(amount),
            status="Approved",
            credited=True,
            bonus_amount=Decimal(bonus),
            bonus_secured=secured,
            bonus_revoked=revoked,
        )

    def test_insufficient_block_does_not_secure_promos(self):
        deposit = self.create_promo_deposit()

        with transaction.atomic():
            success, required = secure_unsecured_promos(
                self.user,
                Decimal("106.99"),
            )

        self.assertFalse(success)
        self.assertEqual(required, Decimal("107.00"))

        deposit.refresh_from_db()
        self.assertFalse(deposit.bonus_secured)

    def test_sufficient_block_secures_promos(self):
        deposit = self.create_promo_deposit()

        with transaction.atomic():
            success, required = secure_unsecured_promos(
                self.user,
                Decimal("107.00"),
            )

        self.assertTrue(success)
        self.assertEqual(required, Decimal("107.00"))

        deposit.refresh_from_db()
        self.assertTrue(deposit.bonus_secured)

    def test_revoke_removes_full_unsecured_bonus(self):
        deposit1 = self.create_promo_deposit(
            amount="100.00",
            bonus="7.00",
        )
        deposit2 = self.create_promo_deposit(
            amount="200.00",
            bonus="20.00",
        )

        with transaction.atomic():
            success, revoked_amount = revoke_unsecured_promos(
                self.profile,
                self.user,
            )

        self.assertTrue(success)
        self.assertEqual(revoked_amount, Decimal("27.00"))

        self.profile.refresh_from_db()
        self.assertEqual(self.profile.balance, Decimal("473.00"))

        deposit1.refresh_from_db()
        deposit2.refresh_from_db()

        self.assertTrue(deposit1.bonus_revoked)
        self.assertTrue(deposit2.bonus_revoked)

    def test_insufficient_balance_does_not_partially_revoke(self):
        deposit = self.create_promo_deposit(bonus="100.00")

        self.profile.balance = Decimal("50.00")
        self.profile.save(update_fields=["balance"])

        with transaction.atomic():
            success, required = revoke_unsecured_promos(
                self.profile,
                self.user,
            )

        self.assertFalse(success)
        self.assertEqual(required, Decimal("100.00"))

        self.profile.refresh_from_db()
        deposit.refresh_from_db()

        self.assertEqual(self.profile.balance, Decimal("50.00"))
        self.assertFalse(deposit.bonus_revoked)

    def test_secured_bonus_is_not_revoked(self):
        deposit = self.create_promo_deposit(
            bonus="7.00",
            secured=True,
        )

        with transaction.atomic():
            success, revoked_amount = revoke_unsecured_promos(
                self.profile,
                self.user,
            )

        self.assertTrue(success)
        self.assertEqual(revoked_amount, Decimal("0"))

        self.profile.refresh_from_db()
        deposit.refresh_from_db()

        self.assertEqual(self.profile.balance, Decimal("500.00"))
        self.assertFalse(deposit.bonus_revoked)

    @patch("finance.signals.activate_referral_from_first_funding")
    def test_approved_deposit_credits_bonus_only_once(self, mock_referral):
        deposit = Deposit.objects.create(
            user=self.user,
            amount=Decimal("100.00"),
            status="Pending",
            promo_code="USDTTEST123",
            promo_tier=2,
            bonus_rate=Decimal("7.00"),
            bonus_amount=Decimal("7.00"),
        )

        promo = UserPromoCode.objects.create(
            user=self.user,
            tier=2,
            code="USDTTEST123",
            status="Reserved",
            deposit=deposit,
        )

        deposit.status = "Approved"
        deposit.save(update_fields=["status"])

        self.profile.refresh_from_db()
        deposit.refresh_from_db()
        promo.refresh_from_db()

        self.assertEqual(self.profile.balance, Decimal("607.00"))
        self.assertEqual(self.profile.total_deposit, Decimal("100.00"))
        self.assertTrue(deposit.credited)
        self.assertEqual(promo.status, "Used")

        deposit.save()

        self.profile.refresh_from_db()
        promo.refresh_from_db()

        self.assertEqual(self.profile.balance, Decimal("607.00"))
        self.assertEqual(self.profile.total_deposit, Decimal("100.00"))
        self.assertEqual(promo.status, "Used")

    def test_rejected_deposit_releases_reserved_promocode(self):
        deposit = Deposit.objects.create(
            user=self.user,
            amount=Decimal("100.00"),
            status="Pending",
            promo_code="USDTTEST123",
            promo_tier=2,
            bonus_rate=Decimal("7.00"),
            bonus_amount=Decimal("7.00"),
        )

        promo = UserPromoCode.objects.create(
            user=self.user,
            tier=2,
            code="USDTTEST123",
            status="Reserved",
            deposit=deposit,
        )

        deposit.status = "Rejected"
        deposit.save(update_fields=["status"])

        promo.refresh_from_db()
        deposit.refresh_from_db()

        self.assertEqual(promo.status, "Generated")
        self.assertIsNone(promo.deposit)

        self.assertEqual(deposit.promo_code, "")
        self.assertIsNone(deposit.promo_tier)
        self.assertEqual(deposit.bonus_rate, Decimal("0"))
        self.assertEqual(deposit.bonus_amount, Decimal("0"))

    def test_promocode_generation_all_four_tiers(self):
        test_cases = [
            ("50.00", 1, "5", "2.50", "52.50"),
            ("100.00", 2, "7", "7.00", "107.00"),
            ("300.00", 3, "10", "30.00", "330.00"),
            ("1000.00", 4, "13", "130.00", "1130.00"),
        ]

        self.client.force_login(self.user)

        for amount, tier, rate, bonus, total in test_cases:
            response = self.client.post(
                "/generate-promo/",
                {"amount": amount},
            )

            self.assertEqual(response.status_code, 200)

            data = response.json()

            self.assertTrue(data["success"])
            self.assertEqual(data["tier"], tier)
            self.assertEqual(data["bonus_rate"], rate)
            self.assertEqual(data["bonus"], bonus)
            self.assertEqual(data["total"], total)

    def test_promocode_rejects_amount_below_50(self):
        self.client.force_login(self.user)

        response = self.client.post(
            "/generate-promo/",
            {"amount": "49.99"},
        )

        self.assertEqual(response.status_code, 400)
        self.assertFalse(response.json()["success"])

    def test_promocode_tier_cannot_be_generated_twice(self):
        self.client.force_login(self.user)

        first = self.client.post(
            "/generate-promo/",
            {"amount": "100"},
        )

        second = self.client.post(
            "/generate-promo/",
            {"amount": "150"},
        )

        self.assertEqual(first.status_code, 200)
        self.assertEqual(second.status_code, 200)

        first_data = first.json()
        second_data = second.json()

        self.assertEqual(
            first_data["code"],
            second_data["code"]
        )
        self.assertEqual(first_data["tier"], 2)

    @override_settings(
        STORAGES={
            "default": {
                "BACKEND": "django.core.files.storage.FileSystemStorage",
            },
            "staticfiles": {
                "BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage",
            },
        }
    )
    def test_deposit_with_promocode_reserves_code_and_saves_bonus(self):
        promo = UserPromoCode.objects.create(
            user=self.user,
            tier=2,
            code="USDTTEST123",
            status="Generated",
        )

        self.client.force_login(self.user)

        proof = SimpleUploadedFile(
            "proof.jpg",
            b"test-proof-content",
            content_type="image/jpeg",
        )

        response = self.client.post(
            reverse("deposit"),
            {
                "amount": "100.00",
                "promo_code": "USDTTEST123",
                "proof": proof,
            },
        )

        self.assertRedirects(
            response,
            reverse("dashboard"),
            fetch_redirect_response=False,
        )

        deposit = Deposit.objects.get(user=self.user)

        self.assertEqual(deposit.amount, Decimal("100.00"))
        self.assertEqual(deposit.promo_tier, 2)
        self.assertEqual(deposit.bonus_rate, Decimal("7"))
        self.assertEqual(deposit.bonus_amount, Decimal("7.00"))
        self.assertEqual(deposit.status, "Pending")
        self.assertFalse(deposit.credited)

        promo.refresh_from_db()
        self.assertEqual(promo.status, "Reserved")
        self.assertEqual(promo.deposit, deposit)

    @override_settings(
        STORAGES={
            "default": {
                "BACKEND": "django.core.files.storage.FileSystemStorage",
            },
            "staticfiles": {
                "BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage",
            },
        }
    )
    def test_regular_deposit_without_promocode(self):
        self.client.force_login(self.user)

        proof = SimpleUploadedFile(
            "proof.jpg",
            b"test-proof-content",
            content_type="image/jpeg",
        )

        response = self.client.post(
            reverse("deposit"),
            {
                "amount": "25.00",
                "proof": proof,
            },
        )

        self.assertRedirects(
            response,
            reverse("dashboard"),
            fetch_redirect_response=False,
        )

        deposit = Deposit.objects.get(user=self.user)

        self.assertEqual(deposit.amount, Decimal("25.00"))
        self.assertEqual(deposit.bonus_amount, Decimal("0"))
        self.assertEqual(deposit.promo_code, "")
        self.assertEqual(deposit.status, "Pending")


    def set_pending_withdrawal(self, amount="50.00"):
        self.client.force_login(self.user)

        session = self.client.session
        session["pending_withdrawal"] = {
            "amount": amount,
            "wallet_address": "TTestWalletAddress123",
            "created_at": timezone.now().timestamp(),
        }
        session.save()

    def test_opening_withdrawal_confirmation_does_not_revoke_bonus(self):

        deposit = self.create_promo_deposit(
            amount="100.00",
            bonus="7.00",
        )

        self.set_pending_withdrawal()

        response = self.client.get(reverse("withdraw_confirm"))

        self.assertEqual(response.status_code, 200)

        self.profile.refresh_from_db()
        deposit.refresh_from_db()

        self.assertEqual(self.profile.balance, Decimal("500.00"))
        self.assertFalse(deposit.bonus_revoked)
        self.assertFalse(deposit.bonus_secured)

        self.assertEqual(
            Withdrawal.objects.filter(user=self.user).count(),
            0,
        )
    @patch("finance.views.settle_interest")
    def test_withdrawal_revokes_full_unsecured_promo_bonus(self, mock_settle):
        mock_settle.return_value = (self.profile, None)

        deposit = self.create_promo_deposit(
            amount="100.00",
            bonus="7.00",
        )

        self.set_pending_withdrawal()

        response = self.client.post(reverse("withdraw_confirm"))

        self.assertRedirects(
            response,
            reverse("dashboard"),
            fetch_redirect_response=False,
        )

        self.profile.refresh_from_db()
        deposit.refresh_from_db()

        self.assertEqual(self.profile.balance, Decimal("493.00"))
        self.assertTrue(deposit.bonus_revoked)
        self.assertFalse(deposit.bonus_secured)

        withdrawal = Withdrawal.objects.get(user=self.user)
        self.assertEqual(withdrawal.amount, Decimal("50.00"))
        self.assertEqual(withdrawal.status, "Pending")

    @patch("finance.views.settle_interest")
    def test_withdrawal_fails_if_full_bonus_cannot_be_revoked(self, mock_settle):
        mock_settle.return_value = (self.profile, None)

        self.profile.balance = Decimal("6.00")
        self.profile.save(update_fields=["balance"])

        deposit = self.create_promo_deposit(
            amount="100.00",
            bonus="7.00",
        )

        self.set_pending_withdrawal()

        response = self.client.post(reverse("withdraw_confirm"))

        self.assertRedirects(
            response,
            reverse("withdraw"),
            fetch_redirect_response=False,
        )

        self.profile.refresh_from_db()
        deposit.refresh_from_db()

        self.assertEqual(self.profile.balance, Decimal("6.00"))
        self.assertFalse(deposit.bonus_revoked)
        self.assertEqual(Withdrawal.objects.filter(user=self.user).count(), 0)

    @patch("finance.views.settle_interest")
    def test_withdrawal_does_not_revoke_secured_bonus(self, mock_settle):
        mock_settle.return_value = (self.profile, None)

        deposit = self.create_promo_deposit(
            amount="100.00",
            bonus="7.00",
            secured=True,
        )

        self.set_pending_withdrawal()

        response = self.client.post(reverse("withdraw_confirm"))

        self.assertRedirects(
            response,
            reverse("dashboard"),
            fetch_redirect_response=False,
        )

        self.profile.refresh_from_db()
        deposit.refresh_from_db()

        self.assertEqual(self.profile.balance, Decimal("500.00"))
        self.assertTrue(deposit.bonus_secured)
        self.assertFalse(deposit.bonus_revoked)
        self.assertEqual(Withdrawal.objects.filter(user=self.user).count(), 1)
