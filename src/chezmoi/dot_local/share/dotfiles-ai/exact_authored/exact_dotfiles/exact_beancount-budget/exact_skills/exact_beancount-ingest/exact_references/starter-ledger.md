# Starter ledger reference

Zero-PII starter layout for a direct Beancount ledger stored outside git (for example, in Google Drive).
Never commit real `.beancount` files, receipts, CSV exports, or real `attributions/*.json` files to git.

## Folder layout

```text
ledger/
├── main.beancount
├── accounts.beancount
├── balances.beancount
├── attributions/
│   └── example.json
├── imports/          # Optional: imported .beancount files
│   ├── 2026-checking.beancount
│   └── 2026-visa/
│       ├── index.beancount
│       └── 2026-01-visa.beancount
└── receipts/         # Optional: receipt PDFs or images kept outside git
```

Validate the ledger with `bean-check`:

```sh
bean-check /path/to/your/ledger/main.beancount
```

## `main.beancount`

```beancount
option "title" "Personal Ledger"
option "operating_currency" "USD"

include "accounts.beancount"
include "balances.beancount"

;; Opening balance
2026-01-01 * "Opening Balance"
  Assets:Checking             1000.00 USD
  Equity:OpeningBalances     -1000.00 USD

;; Example transfer routed through Assets:Transfers:InTransit
2026-01-10 * "Example Bank" "Transfer to savings"
  fingerprint: "1111222233334444"
  Assets:Checking             -200.00 USD
  Assets:Transfers:InTransit   200.00 USD

2026-01-11 * "Example Bank" "Transfer from checking"
  fingerprint: "5555666677778888"
  Assets:Transfers:InTransit  -200.00 USD
  Assets:Savings               200.00 USD

;; Example expense linked to an attribution JSON file
2026-01-15 * "Example Grocer" "Weekly produce and household items"
  attribution: "attributions/example.json"
  fingerprint: "0123456789abcdef"
  Expenses:Food:Groceries       32.50 USD
  Expenses:Shopping             10.00 USD
  Assets:Checking              -42.50 USD
```

## `accounts.beancount`

```beancount
;; Chart of accounts using broad functional categories.
;; Store merchant identity in payee and narration, not in account names.

;; Commodities
2026-01-01 commodity USD
  name: "US Dollar"

2026-01-01 commodity VTI
  name: "Vanguard Total Stock Market ETF"

2026-01-01 commodity VXUS
  name: "Vanguard Total International Stock ETF"

;; Assets
2026-01-01 open Assets:Checking USD
2026-01-01 open Assets:Savings USD
2026-01-01 open Assets:Cash USD
2026-01-01 open Assets:Transfers:InTransit USD
2026-01-01 open Assets:Investments:Brokerage:Cash USD
2026-01-01 open Assets:Investments:Brokerage:Positions:VTI VTI
2026-01-01 open Assets:Investments:Brokerage:Positions:VXUS VXUS

;; Liabilities
2026-01-01 open Liabilities:CreditCard USD

;; Equity
2026-01-01 open Equity:OpeningBalances USD

;; Income
2026-01-01 open Income:Salary USD
2026-01-01 open Income:Sales USD
2026-01-01 open Income:Investments:Dividends USD
2026-01-01 open Income:Investments:Interest USD
2026-01-01 open Income:Investments:CapitalGains USD

;; Expenses
2026-01-01 open Expenses:Food:Groceries USD
2026-01-01 open Expenses:Food:Dining USD
2026-01-01 open Expenses:Housing:Rent USD
2026-01-01 open Expenses:Housing:Utilities USD
2026-01-01 open Expenses:Transportation USD
2026-01-01 open Expenses:Shopping USD
2026-01-01 open Expenses:Fees USD
2026-01-01 open Expenses:Shipping USD
2026-01-01 open Expenses:Subscriptions USD
2026-01-01 open Expenses:Investments:Fees USD
```

## `balances.beancount`

```beancount
;; Balance assertions.
;; Update these dates and amounts to match your actual bank statements.

2026-01-16 balance Assets:Checking             757.50 USD
2026-01-16 balance Assets:Savings              200.00 USD
2026-01-16 balance Assets:Transfers:InTransit    0.00 USD
```

## Manual entries

For cash or an account without a statement row, write the transaction directly in `imports/YYYY-manual.beancount` and include that file from `main.beancount`. Use the account that paid for the purchase. Record receipt metadata on the transaction so there is no pending attribution that can never match a CSV row. Use a new file such as `imports/YYYY-manual-02.beancount` for a later batch after validation.

```beancount
2026-01-17 * "Example shop" "Cash purchase"
  Assets:Cash           -10.00 USD
  Expenses:Shopping     10.00 USD
```

## `attributions/<id>.json` schema

The `attributions/` folder sits alongside `main.beancount` in the ledger root.
Each file is named `attributions/<id>.json` and captures merchant, category, or split details before or alongside bank statement imports.

Required fields:

- `id` (string): Stable identifier matching the filename stem (`<id>.json`).
- `date` (string): ISO date in `YYYY-MM-DD` format.
- `amount` (string): Decimal amount string, for example `"42.50"`.
- `currency` (string): Currency code, for example `"USD"`.
- `merchant` (string): Merchant or payee name.
- `category` (string): Default Beancount account, for example `"Expenses:Food:Groceries"`.

Optional fields:

- `note` (string): Context to append to the statement narration. The fingerprint still uses the original statement narration.
- `tags` and `links` (lists of strings): Beancount tag and link names without `#` or `^`. Use letters, digits, underscores, dashes, dots, or slashes.
- `order_id` (string): Merchant order or invoice identifier.
- `receipt` (string): Relative path to a receipt file in your external ledger folder.
- `url` (string): HTTPS link to an order or receipt, such as an order email. Keep it in the private ledger and omit credentials, secret parameters, and path traversal.
- `splits` (list of objects): Category splits where each item has `account` (string) and `amount` (decimal string).
- `split_mode` (string): Defaults to `"absolute"`, which gives each split the sign opposite to the statement amount. Use `"signed"` with a nonempty split list to use each amount as written. In signed mode, the attribution `amount` must also match the sign of the statement amount. Signed split amounts must be whole cents and sum to the negative of the statement amount.

Example (`attributions/example.json`):

```json
{
  "id": "example",
  "date": "2026-01-15",
  "amount": "42.50",
  "currency": "USD",
  "merchant": "Example Grocer",
  "category": "Expenses:Food:Groceries",
  "note": "Weekly produce and household items",
  "tags": ["groceries"],
  "links": ["order-example-001"],
  "order_id": "ORD-0001",
  "receipt": "receipts/2026-01-15-example-grocer.pdf",
  "splits": [
    {
      "account": "Expenses:Food:Groceries",
      "amount": "32.50"
    },
    {
      "account": "Expenses:Shopping",
      "amount": "10.00"
    }
  ]
}
```

### Net resale payouts

Match the attribution `amount` to the net statement amount. For a deposit of 95.00 USD, set `"amount": "95.00"` and use these fields to record the gross sale, fees, and shipping:

```json
{
  "category": "Income:Sales",
  "split_mode": "signed",
  "splits": [
    {"account": "Income:Sales", "amount": "-120.00"},
    {"account": "Expenses:Fees", "amount": "15.00"},
    {"account": "Expenses:Shipping", "amount": "10.00"}
  ]
}
```

## Shared conventions

- Link a Beancount transaction to an attribution file with `attribution: "attributions/<id>.json"`.
- Include `fingerprint: "<16-hex-chars>"` on imported transactions to detect duplicates across files.
- Route transfers between owned accounts through `Assets:Transfers:InTransit` so both legs import independently and reconcile to `0.00 USD`.
