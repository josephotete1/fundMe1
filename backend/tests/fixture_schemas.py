from typing import Literal

from pydantic import BaseModel

from fundme.domain import Network


# Describe the JSON the fixture sends to test clients, including balance and reserved funds.
class WalletResponse(BaseModel):
    id: str
    currency: Literal["NGN"]
    balance_minor: int
    reserved_minor: int
    available_minor: int
    as_of: str
    is_demo: Literal[True]


class RechargeResponse(BaseModel):
    id: str
    phone_number: str
    name: str
    network: Network
    amount_minor: int
    status: Literal["pending", "successful", "failed"]
    created_at: str
    completed_at: str | None


class BatchResponse(BaseModel):
    id: str
    currency: Literal["NGN"]
    total_minor: int
    created_at: str
    status: Literal["pending", "processing", "successful", "failed", "partial"]
    is_final: bool
    is_demo: Literal[True]
    items: list[RechargeResponse]
    successful_minor: int
    failed_minor: int
    pending_minor: int


class RecentRecipientResponse(BaseModel):
    phone_number: str
    name: str
    network: Network


class ReceiptResponse(BaseModel):
    reference: str
    batch_reference: str
    phone_number: str
    name: str
    network: Network
    amount_minor: int
    currency: Literal["NGN"]
    status: Literal["successful"]
    completed_at: str
    is_demo: Literal[True]
