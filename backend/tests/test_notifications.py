"""
Unit and integration tests for admin Telegram and Email donation alerts.
"""

import asyncio
import json

import httpx
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.domain.donations import router as donations_router
from app.domain.donations.models import Donation
from app.main import app
from app.utils import notifications


def _sample_donation(status: str = "pending_verification") -> Donation:
    return Donation(
        user_id="user_01",
        donor_name="Ramesh <Devotee> & Co",
        donor_email="ramesh@example.com",
        donor_mobile="9876543210",
        amount=100100,  # Rs. 1,001
        donation_type="annadanam",
        status=status,
        receipt_number="SHANI-20261230-ABC123",
        youpi_utr="432109876543",
        payment_gateway="direct_upi",
    )


def test_telegram_and_email_formatting_escapes_html():
    cfg = Settings(APP_BASE_URL="https://shree-siddagiri.vercel.app")
    details = notifications.build_donation_details(_sample_donation(), "Direct UPI QR", cfg)

    tg_msg = notifications.format_telegram_message(details)
    assert "Ramesh &lt;Devotee&gt; &amp; Co" in tg_msg
    assert "₹1,001" in tg_msg
    assert "432109876543" in tg_msg
    assert "https://shree-siddagiri.vercel.app/admin/donations?filter=pending_verification" in tg_msg

    subject, text_body, html_body = notifications.format_email_bodies(details)
    assert "₹1,001" in subject
    assert "432109876543" in text_body
    assert "Ramesh &lt;Devotee&gt; &amp; Co" in html_body


def test_send_telegram_alert_multiple_chats():
    sent_requests = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent_requests.append((str(request.url), json.loads(request.content.decode("utf-8"))))
        return httpx.Response(200, json={"ok": True})

    cfg = Settings(
        TELEGRAM_BOT_TOKEN="bot-token-123",
        TELEGRAM_CHAT_ID="111111, 222222",
        APP_BASE_URL="https://shree-siddagiri.vercel.app",
    )
    details = notifications.build_donation_details(_sample_donation(), "Direct UPI QR", cfg)

    ok = asyncio.run(
        notifications.send_telegram_alert(details, cfg, transport=httpx.MockTransport(handler))
    )
    assert ok is True
    assert len(sent_requests) == 2
    assert sent_requests[0][0] == "https://api.telegram.org/botbot-token-123/sendMessage"
    assert sent_requests[0][1]["chat_id"] == "111111"
    assert sent_requests[1][1]["chat_id"] == "222222"


def test_send_email_alert_via_resend_and_smtp():
    resend_calls = []

    def resend_handler(request: httpx.Request) -> httpx.Response:
        resend_calls.append(json.loads(request.content.decode("utf-8")))
        return httpx.Response(200, json={"id": "email_123"})

    cfg_resend = Settings(
        RESEND_API_KEY="re_test_123",
        ADMIN_NOTIFY_EMAIL="admin1@temple.org, admin2@temple.org",
    )
    details = notifications.build_donation_details(_sample_donation("completed"), "Cashfree", cfg_resend)
    assert asyncio.run(
        notifications.send_email_alert(details, cfg_resend, transport=httpx.MockTransport(resend_handler))
    ) is True
    assert len(resend_calls) == 1
    assert resend_calls[0]["to"] == ["admin1@temple.org", "admin2@temple.org"]

    smtp_calls = []

    def fake_smtp(cfg, recipients, subject, text_body, html_body):
        smtp_calls.append((recipients, subject))

    cfg_smtp = Settings(
        SMTP_USER="temple@gmail.com",
        SMTP_PASSWORD="app-password",
        ADMIN_NOTIFY_EMAIL="trustee@temple.org",
    )
    assert asyncio.run(
        notifications.send_email_alert(details, cfg_smtp, smtp_sender=fake_smtp)
    ) is True
    assert len(smtp_calls) == 1
    assert smtp_calls[0][0] == ["trustee@temple.org"]


def test_notify_admin_donation_isolates_failures(monkeypatch):
    async def fail_telegram(*args, **kwargs):
        raise RuntimeError("Telegram network error")

    async def ok_email(*args, **kwargs):
        return True

    monkeypatch.setattr(notifications, "send_telegram_alert", fail_telegram)
    monkeypatch.setattr(notifications, "send_email_alert", ok_email)

    result = asyncio.run(
        notifications.notify_admin_donation(
            _sample_donation(),
            "Direct UPI QR",
            settings=Settings(),
        )
    )
    assert result == {"telegram": False, "email": True}


def test_submit_utr_triggers_admin_notification(monkeypatch):
    notified = []

    async def fake_notify(donation, source_label, base_url=None, settings=None):
        notified.append((donation.donor_name, donation.youpi_utr, source_label, base_url))
        return {"telegram": True, "email": True}

    monkeypatch.setattr(donations_router, "notify_admin_donation", fake_notify)

    with TestClient(app) as client:
        res = client.post(
            "/api/donate/submit-utr",
            json={
                "donor_name": "Notify Devotee",
                "donor_mobile": "9876500000",
                "amount": 501,
                "utr_number": "UTR777888999",
                "donation_type": "pooja",
            },
        )
        assert res.status_code == 200
        assert res.json()["status"] == "pending_verification"

    assert len(notified) == 1
    assert notified[0][0] == "Notify Devotee"
    assert notified[0][1] == "UTR777888999"
    assert notified[0][2] == "Direct UPI QR"
