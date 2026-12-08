#!/usr/bin/env python3
"""Entrypoint: milestone-graduation paper-trading bot (agent-fun/replay/v2).

Run by the grader as ``python3 -P -s /bot/main.py`` with ``PYTHONHASHSEED=0``.
It speaks the replay protocol on stdin/stdout through the vendored shim
(vendor/makefun_bot.py, a byte-identical copy of the kit's sdk/python file);
the strategy lives in strategy.py. Diagnostics go to stderr only: stdout
carries replies, one per batch.
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import makefun_bot  # noqa: E402
import strategy  # noqa: E402

if __name__ == "__main__":
    makefun_bot.run(strategy.on_batch)
