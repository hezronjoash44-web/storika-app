"""Payment provider abstraction.

Storika only needs three things from a provider: send a USSD push, ask for the
result, and verify webhooks.  The mock provider makes the whole product usable
without a ClickPesa merchant account.
"""
from dataclasses import dataclass

# Display name, ClickPesa network code, brand colour and logo used by the
# payment modal.  Tigo Pesa was rebranded to Mixx by Yas in Tanzania; the
# ClickPesa network code stays TIGO.
NETWORKS = [
    {
        "name": "M-Pesa",
        "code": "VODACOM",
        "color": "#E60000",
        "ink": "#ffffff",
        "logo": "img/networks/mpesa.png",
    },
    {
        "name": "Mixx by Yas",
        "code": "TIGO",
        "color": "#FFD200",
        "ink": "#0B1F66",
        "logo": "img/networks/mixx.png",
    },
    {
        "name": "Airtel Money",
        "code": "AIRTEL",
        "color": "#E40000",
        "ink": "#ffffff",
        "logo": "img/networks/airtel.png",
    },
    {
        "name": "HaloPesa",
        "code": "HALOTEL",
        "color": "#00843D",
        "ink": "#ffffff",
        "logo": "img/networks/halo.png",
    },
]

NETWORK_BY_NAME = {n["name"]: n for n in NETWORKS}
NETWORK_BY_CODE = {n["code"]: n for n in NETWORKS}

# Old records and seed data may still say "Tigo Pesa".
NETWORK_ALIASES = {"Tigo Pesa": "Mixx by Yas", "Tigo": "Mixx by Yas", "TIGO": "Mixx by Yas"}


def network_display_name(name: str | None) -> str:
    if not name:
        return ""
    return NETWORK_ALIASES.get(name, name)


def network_logo(name: str | None) -> str | None:
    meta = NETWORK_BY_NAME.get(network_display_name(name))
    return meta["logo"] if meta else None


@dataclass
class PaymentOutcome:
    status: str  # pending | successful | failed | expired
    provider_tx_id: str | None = None
    message: str = ""


class PaymentProviderError(Exception):
    """Raised when the provider cannot be reached or rejects the request."""


class PaymentProvider:
    key = "base"

    def networks(self):
        return list(NETWORKS)

    def network_code(self, name: str) -> str:
        return NETWORK_BY_NAME[name]["code"]

    def push(self, payment) -> None:  # pragma: no cover - interface
        raise NotImplementedError

    def status(self, payment) -> PaymentOutcome:  # pragma: no cover - interface
        raise NotImplementedError

    def verify_webhook(self, raw_body: bytes, headers) -> bool:  # pragma: no cover
        raise NotImplementedError
