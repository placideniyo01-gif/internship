
from decimal import Decimal
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from accounts.models import Profile
from finance.models import Deposit, InternshipTransfer


User = get_user_model()


class PromoBlockTests(TestCase):

    def setUp(self):
        self.user = User.objects.create_user(
            username="block_test_user",
            password="test-password-123",
        )

        self.profile = Profile.objects.get(user=self.user)
        self.profile.balance = Decimal("500.00")
        self.profile.save(update_fields=["balance"])

        self.deposit = Deposit.objects.create(
            user=self.user,
            amount=Decimal("100.00"),
            status="Approved",
            credited=True,
            bonus_rate=Decimal("7"),
            bonus_amount=Decimal("7.00"),
        )

        self.client.force_login(self.user)

    @patch("dashboard.views.settle_interest")
    def test_insufficient_block_does_not_secure_bonus(
        self, mock_settle
    ):
        mock_settle.return_value = (self.profile, None)

        response = self.client.post(
            reverse("block_amount"),
            {"amount": "106.99"},
        )

        self.assertRedirects(
            response,
            reverse("dashboard"),
            fetch_redirect_response=False,
        )

        self.profile.refresh_from_db()
        self.deposit.refresh_from_db()

        self.assertEqual(
            self.profile.balance,
            Decimal("500.00"),
        )
        self.assertEqual(
            self.profile.blocked_amount,
            Decimal("0"),
        )
        self.assertFalse(self.deposit.bonus_secured)

    @patch("dashboard.views.settle_interest")
    def test_sufficient_block_secures_bonus(
        self, mock_settle
    ):
        mock_settle.return_value = (self.profile, None)

        response = self.client.post(
            reverse("block_amount"),
            {"amount": "107.00"},
        )

        self.assertRedirects(
            response,
            reverse("dashboard"),
            fetch_redirect_response=False,
        )

        self.profile.refresh_from_db()
        self.deposit.refresh_from_db()

        self.assertEqual(
            self.profile.balance,
            Decimal("393.00"),
        )
        self.assertEqual(
            self.profile.blocked_amount,
            Decimal("107.00"),
        )
        self.assertTrue(self.deposit.bonus_secured)

    @patch("dashboard.views.settle_interest")
    def test_block_without_promo_moves_balance_correctly(
        self, mock_settle
    ):
        mock_settle.return_value = (self.profile, None)

        self.deposit.delete()

        response = self.client.post(
            reverse("block_amount"),
            {"amount": "50.00"},
        )

        self.assertRedirects(
            response,
            reverse("dashboard"),
            fetch_redirect_response=False,
        )

        self.profile.refresh_from_db()

        self.assertEqual(
            self.profile.balance,
            Decimal("450.00"),
        )
        self.assertEqual(
            self.profile.blocked_amount,
            Decimal("50.00"),
        )


class PromoTransferTests(TestCase):

    def setUp(self):
        self.sender = User.objects.create_user(
            username="promo_sender",
            password="test-password-123",
        )
        self.receiver = User.objects.create_user(
            username="promo_receiver",
            password="test-password-123",
        )

        self.sender_profile = Profile.objects.get(
            user=self.sender
        )
        self.receiver_profile = Profile.objects.get(
            user=self.receiver
        )

        self.sender_profile.balance = Decimal("500.00")
        self.sender_profile.save(update_fields=["balance"])

        self.deposit = Deposit.objects.create(
            user=self.sender,
            amount=Decimal("100.00"),
            status="Approved",
            credited=True,
            bonus_rate=Decimal("7"),
            bonus_amount=Decimal("7.00"),
        )

        self.client.force_login(self.sender)

    @patch("dashboard.views.activate_referral_from_first_funding")
    @patch("dashboard.views.settle_interest")
    def test_transfer_revokes_full_unsecured_bonus(
        self, mock_settle, mock_referral
    ):
        response = self.client.post(
            reverse("internal_transfer"),
            {
                "username": self.receiver.username,
                "amount": "50.00",
            },
        )

        self.assertEqual(response.status_code, 200)

        self.sender_profile.refresh_from_db()
        self.deposit.refresh_from_db()

        self.assertEqual(
            self.sender_profile.balance,
            Decimal("493.00"),
        )
        self.assertTrue(self.deposit.bonus_revoked)

        response = self.client.post(
            reverse("confirm_internal_transfer"),
            {"password": "test-password-123"},
        )

        self.assertRedirects(
            response,
            reverse("dashboard"),
            fetch_redirect_response=False,
        )

        self.sender_profile.refresh_from_db()
        self.receiver_profile.refresh_from_db()

        self.assertEqual(
            self.sender_profile.balance,
            Decimal("443.00"),
        )
        self.assertEqual(
            self.receiver_profile.balance,
            Decimal("50.00"),
        )
        self.assertEqual(
            InternshipTransfer.objects.filter(
                user=self.sender,
                receiver=self.receiver,
                status="SUCCESS",
            ).count(),
            1,
        )

    @patch("dashboard.views.settle_interest")
    def test_transfer_fails_if_full_bonus_cannot_be_revoked(
        self, mock_settle
    ):
        self.sender_profile.balance = Decimal("6.00")
        self.sender_profile.save(update_fields=["balance"])

        response = self.client.post(
            reverse("internal_transfer"),
            {
                "username": self.receiver.username,
                "amount": "50.00",
            },
        )

        self.assertRedirects(
            response,
            reverse("internal_transfer"),
            fetch_redirect_response=False,
        )

        self.sender_profile.refresh_from_db()
        self.deposit.refresh_from_db()

        self.assertEqual(
            self.sender_profile.balance,
            Decimal("6.00"),
        )
        self.assertFalse(self.deposit.bonus_revoked)

        self.assertEqual(
            InternshipTransfer.objects.filter(
                user=self.sender,
                receiver=self.receiver,
            ).count(),
            0,
        )

    @patch("dashboard.views.activate_referral_from_first_funding")
    @patch("dashboard.views.settle_interest")
    def test_transfer_does_not_revoke_secured_bonus(
        self, mock_settle, mock_referral
    ):
        self.deposit.bonus_secured = True
        self.deposit.save(update_fields=["bonus_secured"])

        response = self.client.post(
            reverse("internal_transfer"),
            {
                "username": self.receiver.username,
                "amount": "50.00",
            },
        )

        self.assertEqual(response.status_code, 200)

        response = self.client.post(
            reverse("confirm_internal_transfer"),
            {"password": "test-password-123"},
        )

        self.assertRedirects(
            response,
            reverse("dashboard"),
            fetch_redirect_response=False,
        )

        self.sender_profile.refresh_from_db()
        self.deposit.refresh_from_db()

        self.assertEqual(
            self.sender_profile.balance,
            Decimal("450.00"),
        )
        self.assertTrue(self.deposit.bonus_secured)
        self.assertFalse(self.deposit.bonus_revoked)

        self.assertEqual(
            InternshipTransfer.objects.filter(
                user=self.sender,
                receiver=self.receiver,
                status="SUCCESS",
            ).count(),
            1,
        )
