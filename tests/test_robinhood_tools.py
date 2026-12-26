import pytest

from axis.robinhood_tools import READ_TOOLS, ToolNotAllowed, require_read


def test_read_tools_pass():
    assert all(require_read(name) == name for name in READ_TOOLS)


@pytest.mark.parametrize(
    "name",
    [
        "place_equity_order",
        "place_option_order",
        "place_crypto_order",
        "place_advanced_order",
        "cancel_option_order",
        "exercise_option",
        "create_alert",
        "add_to_watchlist",
        "get_banking_transactions",
        "get_credit_transactions",
        "get_accounts ",
        "",
    ],
)
def test_everything_else_is_refused(name):
    with pytest.raises(ToolNotAllowed):
        require_read(name)


def test_list_holds_only_get_tools():
    assert all(name.startswith("get_") for name in READ_TOOLS)
