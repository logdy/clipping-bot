"""Apărări comune: originea cererilor (CSRF), antetele de securitate, validarea linkurilor
(fără adrese interne: nodul rulează într-o rețea de acasă)."""
import ipaddress
import socket
import urllib.parse

METODE_SIGURE = {"GET", "HEAD", "OPTIONS"}
# rutele care nu vin din browser: au propria autentificare (semnătură Stripe / token de nod)
FARA_ORIGINE = ("/stripe/webhook", "/nod/")

CSP = ("default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
       "media-src 'self' blob:; font-src 'self'; connect-src 'self'; frame-ancestors 'none'; "
       "base-uri 'self'; object-src 'none'; "
       "form-action 'self' https://checkout.stripe.com https://billing.stripe.com")


def origine(url: str) -> str:
    p = urllib.parse.urlsplit(url)
    return f"{p.scheme}://{p.netloc}".lower()


def cerere_permisa(metoda: str, cale: str, antete, url_site: str) -> bool:
    """Respinge cererile care schimbă ceva și vin de pe alt site. Browserele trimit `Origin` la
    orice POST/PUT/DELETE; dacă lipsește, se folosește `Referer`; fără niciunul, refuz."""
    if metoda.upper() in METODE_SIGURE or cale.startswith(FARA_ORIGINE):
        return True
    permise = {origine(url_site)}
    gazda = antete.get("host")
    if gazda:  # aceeași gazdă prin care a venit cererea (dev / IP local)
        permise.update({f"http://{gazda}".lower(), f"https://{gazda}".lower()})
    o = antete.get("origin")
    if o and o != "null":
        return o.lower() in permise
    ref = antete.get("referer")
    return bool(ref) and origine(ref) in permise


def antete_securitate(productie_https: bool) -> dict:
    a = {
        "Content-Security-Policy": CSP,
        "X-Content-Type-Options": "nosniff",
        "Referrer-Policy": "strict-origin-when-cross-origin",
        "X-Frame-Options": "DENY",
        "Cross-Origin-Opener-Policy": "same-origin",
        "Permissions-Policy": "camera=(), microphone=(), geolocation=(), payment=()",
    }
    if productie_https:
        a["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    return a


class LinkInvalid(ValueError):
    pass


def _ip_interzis(ip: str) -> bool:
    a = ipaddress.ip_address(ip)
    return (a.is_private or a.is_loopback or a.is_link_local or a.is_reserved or a.is_multicast
            or a.is_unspecified or (a.version == 6 and a.ipv4_mapped is not None
                                    and _ip_interzis(str(a.ipv4_mapped))))


def valideaza_link(url: str, rezolva_dns: bool = False) -> str:
    """Doar http(s) public, fără user:parolă, fără porturi neobișnuite, fără IP-uri interne.
    `rezolva_dns=True` (pe nod) verifică și unde duce numele de domeniu."""
    url = (url or "").strip()
    if len(url) > 2000:
        raise LinkInvalid("Linkul e prea lung.")
    p = urllib.parse.urlsplit(url)
    if p.scheme not in ("http", "https") or not p.hostname:
        raise LinkInvalid("Pune un link care începe cu https://")
    if p.username or p.password:
        raise LinkInvalid("Linkul nu poate conține utilizator sau parolă.")
    if p.port not in (None, 80, 443):
        raise LinkInvalid("Linkul folosește un port neobișnuit.")
    gazda = p.hostname.lower().rstrip(".")
    if gazda in ("localhost",) or gazda.endswith((".local", ".internal", ".localhost", ".lan")):
        raise LinkInvalid("Linkul duce la o adresă internă.")
    try:
        e_ip = ipaddress.ip_address(gazda) is not None
    except ValueError:
        e_ip = False  # nu e un IP, e un nume de domeniu
    if e_ip and _ip_interzis(gazda):
        raise LinkInvalid("Linkul duce la o adresă internă.")
    if not e_ip and "." not in gazda:
        raise LinkInvalid("Linkul nu are un domeniu valid.")
    if rezolva_dns:
        try:
            adrese = {i[4][0] for i in socket.getaddrinfo(gazda, None)}
        except OSError as e:
            raise LinkInvalid("Domeniul din link nu există.") from e
        if any(_ip_interzis(a.split("%")[0]) for a in adrese):
            raise LinkInvalid("Linkul duce la o adresă internă.")
    return url
