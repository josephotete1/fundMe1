from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StrictInt

from fundme.domain import (
    DEMO_MAX_AMOUNT_MINOR,
    DEMO_MAX_RECIPIENTS,
    DEMO_MIN_AMOUNT_MINOR,
    Network,
    Recipient,
)


# Check the shape and types of incoming JSON before handing it to wallet accounting.
class RecipientInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    phone_number: str = Field(min_length=1, max_length=30)
    name: str = Field(min_length=1, max_length=80)
    network: Network
    amount_minor: Annotated[StrictInt, Field(ge=DEMO_MIN_AMOUNT_MINOR, le=DEMO_MAX_AMOUNT_MINOR)]

    def to_domain(self) -> Recipient:
        return Recipient(**self.model_dump())


# Constrain the number of recipients while validating each nested recipient separately.
class BatchInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    recipients: list[RecipientInput] = Field(min_length=1, max_length=DEMO_MAX_RECIPIENTS)
