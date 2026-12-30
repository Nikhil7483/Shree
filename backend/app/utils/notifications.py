"""
Admin donation notification utilities (Telegram Bot + Email via Resend or SMTP).

Notifications fail safely (log and return False) so an external alert outage
never blocks devotee donation submissions or payment webhooks.
"""

import asyncio
from email.message import EmailMessage
import html
import os
import smtplib
from typing import Callable, Optional

import httpx

from app.core.config import Settings, get_settings
from app.domain.donations.models import Donation


def _resolve_app_base_url(cfg: Settings, base_url: Optional[str] = None) -> str:
    """Resolve the public site URL for clickable admin links inside alerts."""
    if cfg.APP_BASE_URL:
        return cfg.APP_BASE_URL.rstrip("/")
    if base_url and "localhost" not in base_url and "127.0.0.1" not in base_url:
        return base_url.rstrip("/")
    vercel_prod = os.getenv("VERCEL_PROJECT_PRODUCTION_URL", "").strip()
    if vercel_prod:
        return f"https://{vercel_prod.rstrip('/')}"
    vercel_url = os.getenv("VERCEL_URL", "").strip()
    if vercel_url:
        return f"https://{vercel_url.rstrip('/')}"
    return (base_url or "").rstrip("/")


def _extract_reference(donation: Donation) -> str:
    """Return the best available UTR or gateway payment reference."""
    if donation.youpi_utr:
        return donation.youpi_utr.strip()
    if donation.cashfree_payment_id:
        return donation.cashfree_payment_id.strip()
    if donation.razorpay_payment_id:
        return donation.razorpay_payment_id.replace("UTR:", "").strip()
    return "N/A"


def build_donation_details(
    donation: Donation,
    source_label: str,
    cfg: Settings,
    base_url: Optional[str] = None,
) -> dict[str, str]:
    """Build normalized display fields for Telegram and Email notification templates."""
    resolved_base = _resolve_app_base_url(cfg, base_url)
    filter_param = "pending_verification" if donation.status == "pending_verification" else "completed"
    review_url = (
        f"{resolved_base}/admin/donations?filter={filter_param}"
        if resolved_base
        else f"/admin/donations?filter={filter_param}"
    )
    status_label = (
        "Pending Admin Verification"
        if donation.status == "pending_verification"
        else "Payment Completed"
    )

    return {
        "status_label": status_label,
        "status": donation.status,
        "donor_name": donation.donor_name or "Devotee",
        "donor_mobile": donation.donor_mobile or "N/A",
        "donor_email": donation.donor_email or "N/A",
        "amount_inr": f"₹{donation.amount // 100:,}",
        "donation_type": (donation.donation_type or "general").replace("_", " ").title(),
        "receipt_number": donation.receipt_number or "N/A",
        "reference": _extract_reference(donation),
        "source_label": source_label,
        "review_url": review_url,
    }


def format_telegram_message(details: dict[str, str]) -> str:
    """Format an HTML-escaped Telegram alert message for temple admins."""
    e = html.escape
    header = (
        "🔔 <b>New Donation Pending Verification</b>"
        if details["status"] == "pending_verification"
        else "✅ <b>Donation Payment Completed</b>"
    )
    lines = [
        header,
        "",
        f"<b>Amount:</b> {e(details['amount_inr'])}",
        f"<b>Devotee:</b> {e(details['donor_name'])}",
        f"<b>Mobile:</b> {e(details['donor_mobile'])}",
        f"<b>Seva / Purpose:</b> {e(details['donation_type'])}",
        f"<b>Mode:</b> {e(details['source_label'])}",
        f"<b>UTR / Ref:</b> <code>{e(details['reference'])}</code>",
        f"<b>Receipt No:</b> <code>{e(details['receipt_number'])}</code>",
        "",
        f"👉 <a href=\"{e(details['review_url'])}\">Open Admin Donations</a>",
    ]
    return "\n".join(lines)


def format_email_bodies(details: dict[str, str]) -> tuple[str, str, str]:
    """Return (subject, plain_text_body, html_body) for admin donation emails."""
    e = html.escape
    prefix = "Pending Approval" if details["status"] == "pending_verification" else "Completed"
    subject = f"[Temple Donation - {prefix}] {details['amount_inr']} from {details['donor_name']}"

    text_body = (
        f"{details['status_label']}\n\n"
        f"Amount: {details['amount_inr']}\n"
        f"Donor: {details['donor_name']}\n"
        f"Mobile: {details['donor_mobile']}\n"
        f"Email: {details['donor_email']}\n"
        f"Seva / Purpose: {details['donation_type']}\n"
        f"Payment Mode: {details['source_label']}\n"
        f"UTR / Payment Ref: {details['reference']}\n"
        f"Receipt No: {details['receipt_number']}\n\n"
        f"Review in Admin Panel: {details['review_url']}\n"
    )

    html_body = (
        "<div style=\"font-family:Arial,sans-serif;max-width:560px;margin:auto;border:1px solid #E0ECD6;"
        "border-radius:12px;overflow:hidden;\">"
        "<div style=\"background:#0B3D2E;color:#D4AF37;padding:16px 20px;font-size:18px;font-weight:bold;\">"
        f"{e(details['status_label'])} — {e(details['amount_inr'])}"
        "</div>"
        "<div style=\"padding:20px;background:#FDFBF5;color:#123524;font-size:14px;line-height:1.6;\">"
        f"<p><strong>Devotee:</strong> {e(details['donor_name'])}</p>"
        f"<p><strong>Mobile:</strong> {e(details['donor_mobile'])}</p>"
        f"<p><strong>Seva / Purpose:</strong> {e(details['donation_type'])}</p>"
        f"<p><strong>Payment Mode:</strong> {e(details['source_label'])}</p>"
        f"<p><strong>UTR / Reference:</strong> <code>{e(details['reference'])}</code></p>"
        f"<p><strong>Receipt No:</strong> <code>{e(details['receipt_number'])}</code></p>"
        "<p style=\"margin-top:18px;\">"
        f"<a href=\"{e(details['review_url'])}\" style=\"background:#0B3D2E;color:#FFFFFF;"
        "padding:10px 18px;border-radius:8px;text-decoration:none;font-weight:bold;\">"
        "Open Admin Donations</a></p>"
        "</div></div>"
    )
    return subject, text_body, html_body


async def send_telegram_alert(
    details: dict[str, str],
    cfg: Settings,
    transport: Optional[httpx.AsyncBaseTransport] = None,
) -> bool:
    """Send a Telegram bot message to one or more comma-separated chat IDs."""
    if not cfg.TELEGRAM_BOT_TOKEN or not cfg.TELEGRAM_CHAT_ID:
        print(
            "[Notify Telegram] Skipped "
            f"(has_token={bool(cfg.TELEGRAM_BOT_TOKEN)}, has_chat_id={bool(cfg.TELEGRAM_CHAT_ID)})"
        )
        return False

    chat_ids = [cid.strip() for cid in cfg.TELEGRAM_CHAT_ID.split(",") if cid.strip()]
    if not chat_ids:
        print("[Notify Telegram] Skipped (empty TELEGRAM_CHAT_ID)")
        return False

    api_url = f"https://api.telegram.org/bot{cfg.TELEGRAM_BOT_TOKEN}/sendMessage"
    message_text = format_telegram_message(details)
    all_sent = True

    async with httpx.AsyncClient(timeout=5.0, transport=transport) as client:
        for chat_id in chat_ids:
            resp = await client.post(
                api_url,
                json={
                    "chat_id": chat_id,
                    "text": message_text,
                    "parse_mode": "HTML",
                    "disable_web_page_preview": True,
                },
            )
            if resp.status_code != 200:
                print(f"[Notify Telegram] Failed ({resp.status_code}) for chat {chat_id}: {resp.text}")
                all_sent = False
            else:
                print(f"[Notify Telegram] Sent to chat {chat_id}")

    return all_sent


def _send_smtp_sync(
    cfg: Settings,
    recipients: list[str],
    subject: str,
    text_body: str,
    html_body: str,
) -> None:
    """Send email synchronously via SMTP (STARTTLS or SSL)."""
    sender = cfg.EMAIL_FROM or cfg.SMTP_USER
    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = sender
    msg["To"] = ", ".join(recipients)
    msg.set_content(text_body)
    msg.add_alternative(html_body, subtype="html")

    if cfg.SMTP_PORT == 465:
        with smtplib.SMTP_SSL(cfg.SMTP_HOST, cfg.SMTP_PORT, timeout=6) as server:
            server.login(cfg.SMTP_USER, cfg.SMTP_PASSWORD)
            server.send_message(msg)
    else:
        with smtplib.SMTP(cfg.SMTP_HOST, cfg.SMTP_PORT, timeout=6) as server:
            server.starttls()
            server.login(cfg.SMTP_USER, cfg.SMTP_PASSWORD)
            server.send_message(msg)


async def send_email_alert(
    details: dict[str, str],
    cfg: Settings,
    transport: Optional[httpx.AsyncBaseTransport] = None,
    smtp_sender: Optional[Callable[..., None]] = None,
) -> bool:
    """Send an admin alert email via Resend API (preferred) or SMTP."""
    raw_recipients = cfg.ADMIN_NOTIFY_EMAIL or cfg.ADMIN_EMAIL or ""
    recipients = [addr.strip() for addr in raw_recipients.split(",") if "@" in addr]
    if not recipients:
        return False

    subject, text_body, html_body = format_email_bodies(details)

    if cfg.RESEND_API_KEY:
        sender = cfg.EMAIL_FROM or "Shree Temple Alerts <onboarding@resend.dev>"
        async with httpx.AsyncClient(timeout=5.0, transport=transport) as client:
            resp = await client.post(
                "https://api.resend.com/emails",
                headers={
                    "Authorization": f"Bearer {cfg.RESEND_API_KEY}",
                    "Content-Type": "application/json",
                },
                json={
                    "from": sender,
                    "to": recipients,
                    "subject": subject,
                    "text": text_body,
                    "html": html_body,
                },
            )
        if resp.status_code not in (200, 201):
            print(f"[Notify Email/Resend] Failed ({resp.status_code}): {resp.text}")
            return False
        print(f"[Notify Email/Resend] Sent to {len(recipients)} recipient(s)")
        return True

    if cfg.SMTP_USER and cfg.SMTP_PASSWORD:
        sender_fn = smtp_sender or _send_smtp_sync
        await asyncio.to_thread(sender_fn, cfg, recipients, subject, text_body, html_body)
        print(f"[Notify Email/SMTP] Sent to {len(recipients)} recipient(s)")
        return True

    print("[Notify Email] Skipped (RESEND_API_KEY or SMTP credentials not configured)")
    return False


async def notify_admin_donation(
    donation: Donation,
    source_label: str,
    base_url: Optional[str] = None,
    settings: Optional[Settings] = None,
) -> dict[str, bool]:
    """Send configured Telegram and Email notifications concurrently without raising."""
    cfg = settings or get_settings()
    details = build_donation_details(donation, source_label, cfg, base_url=base_url)

    results = await asyncio.gather(
        send_telegram_alert(details, cfg),
        send_email_alert(details, cfg),
        return_exceptions=True,
    )

    telegram_ok = results[0] is True
    email_ok = results[1] is True

    if isinstance(results[0], Exception):
        print(f"[Notify Telegram Error] {results[0]}")
    if isinstance(results[1], Exception):
        print(f"[Notify Email Error] {results[1]}")

    return {"telegram": telegram_ok, "email": email_ok}
