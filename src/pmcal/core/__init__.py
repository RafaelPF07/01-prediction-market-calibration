"""CORE modules. Rafael writes every function body in this package.

Claude Code: do not implement anything here unless Rafael says "write it for me" in the
current session. Explain, ask guiding questions, write tests, review, point out bugs.

    fees.py         venue fee formulas (Kalshi quadratic, Polymarket feeSchedule)
    probability.py  YES-book normalisation, mid/microprice, implied probability, overround
    calibration.py  Brier, log loss, reliability bins, Murphy decomposition, bootstrap CIs,
                    favourite-longshot table, horizon selection without look-ahead
    matching.py     cross-venue contract matching rules
    arbitrage.py    cross-venue gap after fees, depth and settlement-rule differences
"""
