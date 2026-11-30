from typing import Literal

from pydantic import BaseModel, ConfigDict

from fundme.domain import DomainError, Outcome
from fundme.service import WalletService

Scenario = Literal["successful", "mixed", "pending"]


class SimulationInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    scenario: Scenario


# Resolve recipients in a local test wallet to exercise the same accounting paths used for
# outcomes.
def simulate_batch(
    service: WalletService, wallet_id: str, batch_id: str, scenario: Scenario
) -> dict:
    """Deterministic demo outcomes. No provider calls or real airtime purchases."""
    if service.wallet(wallet_id)["provider_mode"] != "local":
        raise DomainError("wallet_mode_mismatch", "Only local test wallets can be simulated.", 409)
    batch = service.batch(wallet_id, batch_id)
    for index, item in enumerate(batch["items"]):
        if item["status"] != "pending":
            continue
        if scenario == "mixed":
            outcome = (Outcome.SUCCESSFUL, Outcome.FAILED, Outcome.PENDING)[index % 3]
        elif scenario == "successful":
            outcome = Outcome.SUCCESSFUL
        else:
            outcome = Outcome.PENDING
        service.record_verified_outcome(
            wallet_id,
            item["id"],
            provider="simulator",
            event_id=f"simulator:{item['id']}:{outcome}",
            outcome=outcome,
        )
    return service.batch(wallet_id, batch_id)
