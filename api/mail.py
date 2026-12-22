"""E-Mail-Versand per SMTP nach den Einstellungen der App."""
import html
import json
import smtplib
import ssl
import threading
from email.message import EmailMessage
from email.utils import formataddr, formatdate, make_msgid
from urllib.request import urlopen

import settings
from core import ApiError, q

TIMEOUT = 15


def link(kind, token):
    """Link in die App. Der Token steht hinter #, damit er in keinem Serverprotokoll landet."""
    base = settings.get("public_url")
    if not base:
        raise ApiError(503, "In den Einstellungen fehlt die Adresse der App; Links in E-Mails sind so nicht möglich")
    return f"{base}/#{kind}={token}"


def _build(to, subject, paragraphs, button):
    s = settings.load()
    m = EmailMessage()
    m["From"] = formataddr((s["mail_from_name"] or s["title"], s["mail_from"]))
    m["To"], m["Subject"], m["Date"] = to, subject, formatdate(localtime=True)
    m["Message-ID"] = make_msgid(domain=s["mail_from"].split("@")[1])
    lines = list(paragraphs)
    if button:
        lines.insert(1, f"{button[0]}:\n{button[1]}")
    m.set_content("\n\n".join(lines) + f"\n\n--\n{s['title']}\n{s['public_url']}\n")
    e = html.escape
    p = "".join(f'<p style="margin:0 0 16px">{e(x)}</p>' for x in paragraphs[:1])
    if button:
        p += (f'<p style="margin:24px 0"><a href="{e(button[1])}" style="background:{s["color_primary"]};color:#ffffff;text-decoration:none;'
              f'padding:12px 22px;border-radius:6px;font-weight:600;display:inline-block">{e(button[0])}</a></p>')
    p += "".join(f'<p style="margin:0 0 16px">{e(x)}</p>' for x in paragraphs[1:])
    m.add_alternative(
        f'<div style="background:#eef2f8;padding:28px 12px;font-family:Segoe UI,Helvetica,Arial,sans-serif;font-size:16px;line-height:1.5;color:#14233b">'
        f'<div style="max-width:520px;margin:0 auto;background:#ffffff;border-radius:8px;overflow:hidden">'
        f'<div style="background:{s["color_primary"]};color:#ffffff;padding:18px 28px;font-size:18px;font-weight:700;'
        f'border-bottom:4px solid {s["color_accent"]}">{e(s["title"])}</div><div style="padding:28px 28px 12px">{p}</div></div></div>', subtype="html")
    return m


def _deliver(msg):
    s = settings.load()
    ctx = ssl.create_default_context()
    if s["smtp_security"] == "ssl":
        server = smtplib.SMTP_SSL(s["smtp_host"], s["smtp_port"], timeout=TIMEOUT, context=ctx)
    else:
        server = smtplib.SMTP(s["smtp_host"], s["smtp_port"], timeout=TIMEOUT)
    with server:
        if s["smtp_security"] == "starttls":
            server.starttls(context=ctx)
        if s["smtp_user"]:
            server.login(s["smtp_user"], s["smtp_password"])
        server.send_message(msg)


def _explain(e):
    if isinstance(e, smtplib.SMTPAuthenticationError):
        return "Anmeldung am SMTP-Server abgelehnt: Benutzername oder Passwort prüfen"
    if isinstance(e, smtplib.SMTPNotSupportedError):
        return "Der Server unterstützt die gewählte Verschlüsselung oder Anmeldung nicht"
    if isinstance(e, smtplib.SMTPRecipientsRefused):
        return "Der Server hat den Empfänger abgelehnt"
    if isinstance(e, smtplib.SMTPSenderRefused):
        return "Der Server hat die Absenderadresse abgelehnt"
    if isinstance(e, ssl.SSLError):
        return "Verschlüsselte Verbindung fehlgeschlagen: Port und Verschlüsselung prüfen"
    if isinstance(e, TimeoutError):
        return "Der SMTP-Server antwortet nicht: Name, Port und Verschlüsselung prüfen"
    if isinstance(e, OSError):
        return f"Keine Verbindung zum SMTP-Server ({e.strerror or e})"
    return f"Versand fehlgeschlagen ({type(e).__name__})"


def send_now(to, subject, paragraphs, button=None):
    """Senden und protokollieren; liefert None oder eine verständliche Fehlermeldung."""
    error = None
    try:
        _deliver(_build(to, subject, paragraphs, button))
    except (OSError, smtplib.SMTPException, ValueError) as e:
        error = _explain(e)
        print("E-Mail-Fehler:", type(e).__name__, e, flush=True)
    q("DELETE FROM mail_log WHERE created < now() - interval '90 days'")
    q("INSERT INTO mail_log(recipient, subject, error) VALUES (%s,%s,%s)", (to, subject, error))
    return error


def send(to, subject, paragraphs, button=None):
    """Im Hintergrund senden: Antwortzeiten verraten so nicht, ob es ein Konto gibt."""
    threading.Thread(target=send_now, args=(to, subject, paragraphs, button), daemon=True).start()


# --- Verwaltung -------------------------------------------------------------

def test_mail(body):
    to = str(body.get("to") or "").strip()
    if not settings.EMAIL_RE.fullmatch(to):
        raise ApiError(400, "Bitte eine gültige Empfängeradresse eingeben")
    error = send_now(to, f"Testnachricht von {settings.get('title')}",
                     ["Diese Nachricht bestätigt, dass der E-Mail-Versand funktioniert.", "Es ist nichts weiter zu tun."])
    if error:
        raise ApiError(502, error)
    return {"ok": True, "test_smtp": settings.get("smtp_host") == settings.TEST_SMTP_HOST}


def log(_):
    return q("SELECT created, recipient, subject, error FROM mail_log ORDER BY id DESC LIMIT 20")


def inbox(_):
    """Nachrichten, die der mitgelieferte Testserver abgefangen hat."""
    if settings.get("smtp_host") != settings.TEST_SMTP_HOST:
        raise ApiError(404, "Der Testserver ist nicht aktiv")
    base = f"http://{settings.TEST_SMTP_HOST}:8025/api/v1"
    try:
        with urlopen(f"{base}/messages?limit=15", timeout=5) as r:
            messages = json.load(r)["messages"]
        out = []
        for m in messages:
            with urlopen(f"{base}/message/{m['ID']}", timeout=5) as r:
                out.append({"created": m["Created"], "to": ", ".join(t["Address"] for t in m["To"] or []),
                            "subject": m["Subject"], "text": json.load(r)["Text"]})
        return out
    except (OSError, KeyError, ValueError) as e:
        print("Testserver-Fehler:", e, flush=True)
        raise ApiError(502, "Der Testserver ist nicht erreichbar")
