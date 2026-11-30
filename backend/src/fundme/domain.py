import re
from dataclasses import dataclass
from enum import StrEnum

# Simulator limits, not confirmed production provider limits.
DEMO_MIN_AMOUNT_MINOR = 5_000
DEMO_MAX_AMOUNT_MINOR = 5_000_000
DEMO_MAX_RECIPIENTS = 50
DEMO_WALLET_ID = "demo-wallet"
DEMO_OPENING_BALANCE_MINOR = 1_000_000


# Keep a stable code for client logic alongside a readable message and an HTTP status.
class DomainError(Exception):
    def __init__(
        self, code: str, message: str, status_code: int = 422, details: dict | None = None
    ) -> None:
        self.code = code
        self.message = message
        self.status_code = status_code
        self.details = details or {}
        super().__init__(message)


class Network(StrEnum):
    MTN = "MTN"
    AIRTEL = "AIRTEL"
    GLO = "GLO"
    NINE_MOBILE = "9MOBILE"


class Outcome(StrEnum):
    PENDING = "pending"
    SUCCESSFUL = "successful"
    FAILED = "failed"


# Convert accepted Nigerian mobile formats to one +234 number before comparing recipients.
def normalize_phone_number(value: str) -> str:
    compact = re.sub(r"[ ()-]", "", value.strip())
    if compact.startswith("+234"):
        national = compact[4:]
    elif compact.startswith("234"):
        national = compact[3:]
    elif compact.startswith("0"):
        national = compact[1:]
    else:
        national = ""
    if not re.fullmatch(r"[789][01][0-9]{8}", national):
        raise DomainError("invalid_phone_number", "Enter a valid Nigerian mobile number.")
    return f"+234{national}"


@dataclass(frozen=True)
class Recipient:
    phone_number: str
    name: str
    network: Network
    amount_minor: int

    # Prepare a trimmed name, a supported network and a validated integer amount in kobo.
    def normalized(self) -> "Recipient":
        name = self.name.strip()
        if not name or len(name) > 80:
            raise DomainError("invalid_name", "Enter a recipient name of 1 to 80 characters.")
        if type(self.amount_minor) is not int or not (
            DEMO_MIN_AMOUNT_MINOR <= self.amount_minor <= DEMO_MAX_AMOUNT_MINOR
        ):
            raise DomainError("invalid_amount", "Recharge amounts must be between ₦50 and ₦50,000.")
        try:
            network = Network(self.network)
        except ValueError as exc:
            raise DomainError("invalid_network", "Choose a supported network.") from exc
        return Recipient(
            normalize_phone_number(self.phone_number), name, network, self.amount_minor
        )
