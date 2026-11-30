"""One ordered cursor stream for deposits and airtime batches."""

import re

from fundme.domain import DomainError
from fundme.funding import FundingService
from fundme.service import WalletService


def timeline(
    wallets: WalletService,
    wallet_id: str,
    *,
    kind: str,
    query: str,
    status: str,
    network: str,
    limit: int,
    cursor: str | None,
) -> dict:
    batch_where, batch_values = wallets._history_conditions(wallet_id, query, status, network)
    if kind == "deposits":
        batch_where.append("1=0")
    deposit_where, deposit_values = ["f.wallet_id=?"], [wallet_id]
    if kind == "recharges" or network != "all" or status == "failed":
        deposit_where.append("1=0")
    if status == "successful":
        deposit_where.append("f.status='credited'")
    elif status == "pending":
        deposit_where.append("f.status!='credited'")
    for term in query.strip().lower().split()[:12]:
        literal = term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        deposit_where.append(
            "(LOWER(f.reference || ' ' || f.created_at || ' ' || f.status) LIKE ? ESCAPE "
            "'\\' OR CAST(f.amount_minor AS TEXT)=?)"
        )
        minor = ""
        if re.fullmatch(r"\d+(?:\.\d{1,2})?", term):
            parts = term.split(".")
            minor = str(
                int(parts[0]) * 100 + int((parts[1] if len(parts) > 1 else "").ljust(2, "0"))
            )
        deposit_values.extend([f"%{literal}%", minor])
    # Merge deposit and recharge records into one ordered timeline before taking a page.
    source = (
        "SELECT b.id, b.created_at, 'recharge' AS kind FROM batches b WHERE "
        + " AND ".join(batch_where)
        + " UNION ALL SELECT f.id, f.created_at, 'deposit' AS kind FROM funding_intents f WHERE "
        + " AND ".join(deposit_where)
    )
    values = [*batch_values, *deposit_values]
    with wallets.database.transaction() as connection:
        after = ""
        if cursor:
            parts = cursor.split(":")
            if len(parts) != 2 or parts[0] not in {"recharge", "deposit"}:
                raise DomainError("invalid_cursor", "Refresh your history and try again.")
            table = "batches" if parts[0] == "recharge" else "funding_intents"
            previous = connection.execute(
                f"SELECT id, created_at FROM {table} WHERE wallet_id=? AND id=?",
                (wallet_id, parts[1]),
            ).fetchone()
            if not previous:
                raise DomainError("invalid_cursor", "Refresh your history and try again.")
            after = (
                "WHERE created_at < ? OR (created_at=? AND id < ?) OR (created_at=? AND id=? "
                "AND kind < ?)"
            )
            values.extend(
                [
                    previous["created_at"],
                    previous["created_at"],
                    previous["id"],
                    previous["created_at"],
                    previous["id"],
                    parts[0],
                ]
            )
        rows = connection.execute(
            f"SELECT * FROM ({source}) activity {after} "
            "ORDER BY created_at DESC, id DESC, kind DESC LIMIT ?",
            (*values, limit + 1),
        ).fetchall()
        # Expand the selected page into the two entry shapes understood by the history screen.
        items = []
        for row in rows[:limit]:
            entry = dict(row)
            if row["kind"] == "recharge":
                entry["batch"] = wallets._batch(connection, wallet_id, row["id"])
            else:
                funding = connection.execute(
                    "SELECT * FROM funding_intents WHERE id=?", (row["id"],)
                ).fetchone()
                entry["deposit"] = FundingService.public(funding)
            items.append(entry)
        return {
            "items": items,
            "next_cursor": f"{rows[limit - 1]['kind']}:{rows[limit - 1]['id']}"
            if len(rows) > limit
            else None,
        }
