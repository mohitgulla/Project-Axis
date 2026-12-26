"""The only Robinhood tools Axis may call.

Robinhood has no read-only login, so this list is the barrier. Call `require_read`
before every request. Banking and card tools are left out on purpose.
"""

READ_TOOLS = frozenset(
    {
        "get_accounts",
        "get_crypto_orders",
        "get_crypto_positions",
        "get_crypto_tax_lots",
        "get_equity_orders",
        "get_equity_positions",
        "get_equity_quotes",
        "get_equity_tax_lots",
        "get_option_instruments",
        "get_option_orders",
        "get_option_positions",
        "get_option_quotes",
        "get_pnl_trade_history",
        "get_realized_pnl",
    }
)


class ToolNotAllowed(PermissionError):
    """A tool outside the read list was requested."""


def require_read(name: str) -> str:
    """Return the tool name if it is on the read list, otherwise raise."""
    if name not in READ_TOOLS:
        raise ToolNotAllowed(name)
    return name
