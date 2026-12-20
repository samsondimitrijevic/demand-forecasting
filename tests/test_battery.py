import pandas as pd

from src.battery import day_profit


def test_trades_when_spread_is_big():
    prices = pd.Series([10, 10, 100, 100])
    assert round(day_profit(prices, prices), 2) == 120.0


def test_no_trade_when_prices_are_flat():
    prices = pd.Series([50] * 24)
    assert day_profit(prices, prices) == 0.0


def test_cannot_sell_before_buying():
    prices = pd.Series([100, 100, 10, 10])
    assert day_profit(prices, prices) == 0.0