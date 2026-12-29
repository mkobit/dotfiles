# Investment modeling in Beancount

This guide explains how to model investment accounts directly in `.beancount` files stored in your external ledger directory (for example, Google Drive).

Keep all personal `.beancount` files, statements, receipts, and exports outside this repository. Never commit `.beancount`, `.csv`, `.ofx`, `.qfx`, or `.pdf` files to git.

## Account structure

Use broad functional categories for your brokerage accounts:

- **Cash**: Holds uninvested cash in the brokerage account.
  - `Assets:Investments:Brokerage:Cash`
- **Positions**: Holds securities (stocks, ETFs).
  - `Assets:Investments:Brokerage:Positions:VTI`
  - `Assets:Investments:Brokerage:Positions:VXUS`
- **Income**: Tracks dividends, interest, and capital gains.
  - `Income:Investments:Dividends`
  - `Income:Investments:Interest`
  - `Income:Investments:CapitalGains`
- **Expenses**: Tracks investment fees.
  - `Expenses:Investments:Fees`

## Where investment data lives

Keep investment directives directly in your external ledger:

- **`accounts.beancount`**: Commodity declarations and `open` directives for brokerage cash, position, income, and expense accounts.
- **`investments.beancount`** (optional, included from `main.beancount`): Lot-tracked buy/sell transactions, dividends, interest, and fees. Add `include "investments.beancount"` to `main.beancount`.

Validate your ledger with `bean-check`:

```sh
bean-check /path/to/your/ledger/main.beancount
```

## Commodities

Declare commodities for each symbol in `accounts.beancount`:

```beancount
2026-01-01 commodity VTI
  name: "Vanguard Total Stock Market ETF"

2026-01-01 commodity VXUS
  name: "Vanguard Total International Stock ETF"
```

## Examples

### Buy

Exchange cash for shares and record the cost basis `{...}`:

```beancount
2026-01-15 * "Example Brokerage" "Buy VTI"
  Assets:Investments:Brokerage:Cash          -2000.00 USD
  Assets:Investments:Brokerage:Positions:VTI       10 VTI {200.00 USD}
```

### Sell

Exchange shares for cash, match lots (`{}`), and record capital gains:

```beancount
2026-01-20 * "Example Brokerage" "Sell VTI"
  Assets:Investments:Brokerage:Positions:VTI       -5 VTI {} @ 210.00 USD
  Assets:Investments:Brokerage:Cash           1050.00 USD
  Income:Investments:CapitalGains              -50.00 USD
```

### Dividend

Record cash dividends in the same file:

```beancount
2026-01-31 * "Example Brokerage" "Cash dividend"
  Assets:Investments:Brokerage:Cash             50.00 USD
  Income:Investments:Dividends                 -50.00 USD
```

### Market value

Add dated `price` directives to `investments.beancount` so reports can value holdings in the reporting currency. Each price gives the value of one unit on that date. Use the same form for a declared cryptocurrency commodity.

```beancount
2026-01-31 price VTI 212.00 USD
```
