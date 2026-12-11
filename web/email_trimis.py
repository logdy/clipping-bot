"""Trimiterea emailurilor (codul de logare, „clipurile sunt gata”). Resend (API REST) dacă există
RESEND_API_KEY, altfel SMTP dacă e configurat, altfel (doar în dev) jurnal în `date/emailuri.log`."""
import html
import json
import smtplib
import ssl
import time
import urllib.error
import urllib.request
from email.message import EmailMessage

from .setari import Setari


class EroareEmail(RuntimeError):
    pass


def _resend(s: Setari, catre: str, subiect: str, text: str, corp_html: str, cheie_unica: str):
    date = json.dumps({"from": s.email_de, "to": [catre], "subject": subiect,
                       "text": text, "html": corp_html}).encode("utf-8")
    cerere = urllib.request.Request("https://api.resend.com/emails", data=date, method="POST",
                                    headers={"Authorization": f"Bearer {s.resend_cheie}",
                                             "Content-Type": "application/json",
                                             "Idempotency-Key": cheie_unica[:256]})
    try:
        with urllib.request.urlopen(cerere, timeout=20) as r:  # noqa: S310  # nosec B310 - adresă fixă https
            r.read()
    except urllib.error.HTTPError as e:
        raise EroareEmail(f"Resend a refuzat emailul (HTTP {e.code})") from e
    except OSError as e:
        raise EroareEmail(f"Nu pot contacta Resend: {e}") from e


def _smtp(s: Setari, catre: str, subiect: str, text: str, corp_html: str):
    m = EmailMessage()
    m["From"], m["To"], m["Subject"] = s.email_de, catre, subiect
    m.set_content(text)
    m.add_alternative(corp_html, subtype="html")
    port = int(s.smtp.get("port") or 587)
    try:
        with smtplib.SMTP(s.smtp["host"], port, timeout=20) as srv:
            srv.starttls(context=ssl.create_default_context())
            if s.smtp.get("user"):
                srv.login(s.smtp["user"], s.smtp.get("parola", ""))
            srv.send_message(m)
    except (OSError, smtplib.SMTPException) as e:
        raise EroareEmail(f"SMTP a eșuat: {e}") from e


def trimite(s: Setari, catre: str, subiect: str, text: str, cheie_unica: str) -> str:
    """Întoarce canalul folosit ("resend" / "smtp" / "jurnal")."""
    paragrafe = "".join(f"<p>{html.escape(p).replace(chr(10), '<br>')}</p>"
                        for p in text.split("\n\n"))
    corp_html = ("<div style=\"font-family:system-ui,sans-serif;font-size:16px;line-height:1.5;"
                 f"color:#111\">{paragrafe}<p style=\"color:#666;font-size:13px\">AuraClipping</p></div>")
    if s.resend_cheie:
        _resend(s, catre, subiect, text, corp_html, cheie_unica)
        return "resend"
    if s.smtp.get("host"):
        _smtp(s, catre, subiect, text, corp_html)
        return "smtp"
    if s.productie:
        raise EroareEmail("Nu e configurat niciun furnizor de email.")
    s.date.mkdir(parents=True, exist_ok=True)
    with open(s.date / "emailuri.log", "a", encoding="utf-8") as f:
        f.write(json.dumps({"ts": time.time(), "catre": catre, "subiect": subiect, "text": text},
                           ensure_ascii=False) + "\n")
    return "jurnal"
