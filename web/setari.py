"""Setările site-ului, din variabile de mediu (fișierul .env în producție). Nicio cheie în cod."""
import os
from dataclasses import dataclass, field
from pathlib import Path

RADACINA = Path(__file__).resolve().parent


def _bool(nume: str, implicit: bool = False) -> bool:
    v = os.environ.get(nume)
    return implicit if v is None else v.strip().lower() in ("1", "true", "da", "yes")


@dataclass(frozen=True)
class Setari:
    mod: str = "dev"                       # "dev" | "productie"
    url: str = "http://127.0.0.1:8800"     # adresa publică (fără / la final)
    date: Path = RADACINA.parent / "data_web"
    stripe_cheie: str = ""
    stripe_webhook: str = ""
    stripe_taxe: bool = False              # Stripe Tax (TVA calculat automat); vezi DE_FACUT_LANSARE.md
    resend_cheie: str = ""
    email_de: str = "AuraClipping <salut@auraclipping.ro>"
    smtp: dict = field(default_factory=dict)
    minute_gratuite: int = 60
    upload_max_gb: float = 4.0
    firma_nume: str = ""
    firma_cui: str = ""
    firma_reg: str = ""
    firma_adresa: str = ""
    email_contact: str = ""
    admini: frozenset = frozenset()        # emailurile care văd /admin/palnie
    # previzualizarea locală (web.demo): codul de intrare apare pe ecran. NU se citește din mediu,
    # deci un server pornit cu `python -m web porneste` nu-l poate avea niciodată.
    previzualizare: bool = False

    @property
    def productie(self) -> bool:
        return self.mod == "productie"

    @property
    def cookie_securizat(self) -> bool:
        return self.url.startswith("https://")

    def probleme_lansare(self) -> list:
        """Ce lipsește ca site-ul să poată primi clienți reali (în producție nu pornește fără)."""
        lipsa = []
        if not self.url.startswith("https://"):
            lipsa.append("AURA_URL trebuie să fie adresa https a site-ului")
        if not self.stripe_cheie:
            lipsa.append("STRIPE_SECRET_KEY")
        if not self.stripe_webhook:
            lipsa.append("STRIPE_WEBHOOK_SECRET")
        if not (self.resend_cheie or self.smtp.get("host")):
            lipsa.append("RESEND_API_KEY sau SMTP_HOST (trimiterea codurilor de logare)")
        for cheie, val in (("AURA_FIRMA_NUME", self.firma_nume), ("AURA_FIRMA_CUI", self.firma_cui),
                           ("AURA_FIRMA_REG", self.firma_reg), ("AURA_FIRMA_ADRESA", self.firma_adresa),
                           ("AURA_EMAIL_CONTACT", self.email_contact)):
            if not val:
                lipsa.append(cheie)
        return lipsa


def din_mediu() -> Setari:
    e = os.environ.get
    return Setari(
        mod=e("AURA_MOD", "dev").strip(),
        url=e("AURA_URL", "http://127.0.0.1:8800").rstrip("/"),
        date=Path(e("AURA_DATE") or (RADACINA.parent / "data_web")).expanduser(),
        stripe_cheie=e("STRIPE_SECRET_KEY", ""),
        stripe_webhook=e("STRIPE_WEBHOOK_SECRET", ""),
        stripe_taxe=_bool("AURA_STRIPE_TAX"),
        resend_cheie=e("RESEND_API_KEY", ""),
        email_de=e("AURA_EMAIL_DE", "AuraClipping <salut@auraclipping.ro>"),
        smtp={k: e(f"SMTP_{k.upper()}", "") for k in ("host", "port", "user", "parola")},
        minute_gratuite=int(e("AURA_MINUTE_GRATUITE", "60")),
        upload_max_gb=float(e("AURA_UPLOAD_MAX_GB", "4")),
        firma_nume=e("AURA_FIRMA_NUME", ""),
        firma_cui=e("AURA_FIRMA_CUI", ""),
        firma_reg=e("AURA_FIRMA_REG", ""),
        firma_adresa=e("AURA_FIRMA_ADRESA", ""),
        email_contact=e("AURA_EMAIL_CONTACT", ""),
        admini=frozenset(x.strip().lower() for x in e("AURA_ADMIN_EMAILS", "").split(",") if x.strip()),
    )
