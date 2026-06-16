"""Allow `python -m sf.trade_wisdom ...`."""

from .cli import main


if __name__ == "__main__":
    raise SystemExit(main())
