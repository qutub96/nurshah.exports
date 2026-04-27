import os
import smtplib
import ssl
import subprocess
from email.message import EmailMessage
from html import escape

import requests
from flask import Flask, jsonify, request, send_from_directory, abort, redirect

ROOT = os.path.dirname(os.path.abspath(__file__))
ADMIN_EMAILS = ["admin@nurshah.com", "huzaifa.ali@nurshah.com"]

# ---- SMTP (Zoho) configuration via secrets -----------------------------------
SMTP_USER = os.environ.get("SMTP_USER")          # e.g. admin@nurshah.com
SMTP_PASS = os.environ.get("SMTP_PASS")          # Zoho app password
SMTP_HOST = os.environ.get("SMTP_HOST", "smtp.zoho.com")
SMTP_PORT = int(os.environ.get("SMTP_PORT", "465"))
SMTP_FROM = os.environ.get("SMTP_FROM", SMTP_USER or "")

app = Flask(__name__, static_folder=None)


# ---- Mail transport ----------------------------------------------------------
def _smtp_configured() -> bool:
    return bool(SMTP_USER and SMTP_PASS and SMTP_FROM)


def _send_via_smtp(subject: str, text: str, html: str | None,
                   reply_to: str | None) -> dict:
    msg = EmailMessage()
    msg["From"] = SMTP_FROM
    msg["To"] = ", ".join(ADMIN_EMAILS)
    msg["Subject"] = subject
    if reply_to:
        msg["Reply-To"] = reply_to
    msg.set_content(text)
    if html:
        msg.add_alternative(html, subtype="html")

    context = ssl.create_default_context()
    if SMTP_PORT == 465:
        with smtplib.SMTP_SSL(SMTP_HOST, SMTP_PORT, context=context, timeout=20) as s:
            s.login(SMTP_USER, SMTP_PASS)
            s.send_message(msg)
    else:
        with smtplib.SMTP(SMTP_HOST, SMTP_PORT, timeout=20) as s:
            s.ehlo()
            s.starttls(context=context)
            s.login(SMTP_USER, SMTP_PASS)
            s.send_message(msg)
    return {"transport": "smtp", "to": ADMIN_EMAILS}


def _send_via_replit(subject: str, text: str, html: str | None) -> dict:
    """Fallback: Replit's built-in mailer (sends to account owner)."""
    hostname = os.environ.get("REPLIT_CONNECTORS_HOSTNAME")
    if not hostname:
        raise RuntimeError("No mail transport configured")
    out = subprocess.run(
        ["replit", "identity", "create", "--audience", f"https://{hostname}"],
        capture_output=True, text=True, check=True,
    )
    token = out.stdout.strip()
    if not token:
        raise RuntimeError("Replit identity token not found")
    payload = {"subject": subject, "text": text}
    if html:
        payload["html"] = html
    resp = requests.post(
        f"https://{hostname}/api/v2/mailer/send",
        headers={"Content-Type": "application/json",
                 "Replit-Authentication": f"Bearer {token}"},
        json=payload, timeout=15,
    )
    if not resp.ok:
        try:
            err = resp.json().get("message") or resp.text
        except Exception:
            err = resp.text
        raise RuntimeError(f"Mailer error: {err}")
    return {"transport": "replit", "to": "account-owner"}


def send_message(subject: str, text: str, html: str | None,
                 reply_to: str | None) -> dict:
    if _smtp_configured():
        return _send_via_smtp(subject, text, html, reply_to)
    return _send_via_replit(subject, text, html)


# ---- Helpers -----------------------------------------------------------------
def _required(data: dict, field: str) -> str:
    val = (data.get(field) or "").strip()
    if not val:
        abort(400, description=f"Missing required field: {field}")
    return val


# ---- API endpoints -----------------------------------------------------------
@app.post("/api/contact")
def contact():
    data = request.get_json(silent=True) or request.form.to_dict()
    name = _required(data, "name")
    email = _required(data, "email")
    inquiry = (data.get("inquiry") or "General Inquiry").strip()
    message = _required(data, "message")

    subject = f"[Nurshah Contact] {inquiry} — {name}"
    text = (
        f"New contact form submission\n\n"
        f"Name: {name}\nEmail: {email}\nInquiry Type: {inquiry}\n\n"
        f"Message:\n{message}\n"
    )
    html = f"""
      <h2>New Contact Form Submission</h2>
      <p><strong>Name:</strong> {escape(name)}</p>
      <p><strong>Email:</strong> <a href="mailto:{escape(email)}">{escape(email)}</a></p>
      <p><strong>Inquiry Type:</strong> {escape(inquiry)}</p>
      <p><strong>Message:</strong></p>
      <p style="white-space:pre-wrap">{escape(message)}</p>
    """
    try:
        info = send_message(subject, text, html, reply_to=email)
    except Exception as e:
        app.logger.exception("send_message failed")
        return jsonify(ok=False, error=str(e)), 502
    return jsonify(ok=True, transport=info.get("transport"))


@app.post("/api/list-product")
def list_product():
    data = request.get_json(silent=True) or request.form.to_dict()
    name = _required(data, "name")
    email = _required(data, "email")
    company = (data.get("company") or "").strip()
    phone = (data.get("phone") or "").strip()
    category = (data.get("category") or "").strip()
    quantity = (data.get("quantity") or "").strip()
    origin = (data.get("origin") or "").strip()
    notes = (data.get("notes") or "").strip()

    subject = f"[Nurshah Listing] {category or 'New product listing'} — {name}"
    text_lines = [
        "New product listing / estimate request",
        "",
        f"Name: {name}",
        f"Email: {email}",
        f"Company: {company}",
        f"Phone: {phone}",
        f"Category: {category}",
        f"Quantity: {quantity}",
        f"Origin / Loading port: {origin}",
        "",
        "Notes:",
        notes or "(none)",
    ]
    text = "\n".join(text_lines)
    rows = "".join(
        f"<tr><td style='padding:4px 12px;color:#888'>{escape(k)}</td>"
        f"<td style='padding:4px 12px'>{escape(v) if v else '<em>—</em>'}</td></tr>"
        for k, v in [
            ("Name", name),
            ("Email", email),
            ("Company", company),
            ("Phone", phone),
            ("Category", category),
            ("Quantity", quantity),
            ("Origin / Loading port", origin),
        ]
    )
    html = f"""
      <h2>New Product Listing / Estimate Request</h2>
      <table style="border-collapse:collapse;font-family:sans-serif">{rows}</table>
      <h3>Notes</h3>
      <p style="white-space:pre-wrap">{escape(notes) if notes else '<em>(none)</em>'}</p>
    """
    try:
        info = send_message(subject, text, html, reply_to=email)
    except Exception as e:
        app.logger.exception("send_message failed")
        return jsonify(ok=False, error=str(e)), 502
    return jsonify(ok=True, transport=info.get("transport"))


# ---- Static / page routing ---------------------------------------------------
@app.get("/")
def index():
    # Single-page site: serve the consolidated home page.
    return send_from_directory(os.path.join(ROOT, "home_overview"), "code.html")


# Redirect legacy multi-page URLs to anchors on the consolidated home page.
_LEGACY_REDIRECTS = {
    "product_catalog/code.html": "/#products",
    "about_founder/code.html": "/#about",
    "contact_us/code.html": "/#contact",
    "list_your_product_estimate/code.html": "/#list-product",
    "nurshah_global_commodity_brokerage/code.html": "/#home",
}


@app.get("/<path:path>")
def static_files(path: str):
    if path in _LEGACY_REDIRECTS:
        return redirect(_LEGACY_REDIRECTS[path], code=302)
    full = os.path.normpath(os.path.join(ROOT, path))
    if not full.startswith(ROOT):
        abort(404)
    if os.path.isdir(full):
        idx = os.path.join(full, "index.html")
        if os.path.isfile(idx):
            return send_from_directory(full, "index.html")
        abort(404)
    if not os.path.isfile(full):
        abort(404)
    return send_from_directory(os.path.dirname(full), os.path.basename(full))


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, debug=False)
