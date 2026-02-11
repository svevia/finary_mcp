"""
Finary MCP Server — read-only access to your Finary portfolio.

Exposes 8 tools:
  - signin:            authenticate with MFA (the LLM asks the user for the OTP code)
  - holdings_accounts: all accounts (checking, savings, credit cards, loans, investments)
  - investments:       investment accounts with detailed securities
  - cryptos:           cryptocurrency holdings
  - real_estates:      real estate properties
  - scpis:             SCPI holdings
  - fonds_euro:        euro fund holdings
  - portfolio:         complete overview combining all endpoints

Authentication:
  FINARY_EMAIL and FINARY_PASSWORD are passed as env vars.
  On first use the LLM must call `signin(mfa_code=...)` with the TOTP code
  provided by the user.  The session is then cached for subsequent calls.

Usage:
    FINARY_EMAIL=x FINARY_PASSWORD=y python mcp_server.py
"""

import os
import json
import logging
from pathlib import Path

from fastmcp import FastMCP

from finary_uapi.signin import signin as finary_signin
from finary_uapi.auth import prepare_session
from finary_uapi.user_portfolio import (
    get_portfolio_investments,
    get_portfolio_cryptos,
)
from finary_uapi.user_real_estates import get_user_real_estates
from finary_uapi.user_scpis import get_user_scpis
from finary_uapi.user_fonds_euro import get_user_fonds_euro
from finary_uapi.user_holdings_accounts import get_holdings_accounts
from finary_uapi.constants import JWT_FILENAME

mcp = FastMCP(
    name="Finary",
    instructions=(
        "Access your Finary investment portfolio. "
        "Before calling any data tool you MUST sign in first by calling the "
        "`signin` tool.  It requires a TOTP MFA code — ask the user for it. "
        "Once signed in, use the other tools to retrieve portfolio data."
    ),
)


# ---------------------------------------------------------------------------
# Auth state
# ---------------------------------------------------------------------------

def _is_signed_in() -> bool:
    """Check whether a valid session file exists."""
    p = Path(JWT_FILENAME)
    if not p.exists():
        return False
    try:
        data = json.loads(p.read_text())
        return bool(data.get("session_token") and data.get("session_id"))
    except Exception:
        return False


def _require_session():
    """Return an authenticated session or raise a clear error."""
    if not _is_signed_in():
        raise RuntimeError(
            "Not signed in to Finary. "
            "Please call the `signin` tool first with the user's MFA code."
        )
    return prepare_session()


# ---------------------------------------------------------------------------
# Helpers: strip the verbose Finary API responses to essentials
# ---------------------------------------------------------------------------


def _currency_code(obj: dict) -> str:
    """Extract currency code from a nested currency object."""
    cur = obj.get("currency") or {}
    return cur.get("code", "EUR")


def _simplify_investments(raw: dict) -> dict:
    result = raw.get("result", {})
    if not result:
        return {"total": {}, "accounts": []}

    total = result.get("total", {})
    simplified_total = {
        "amount": total.get("amount"),
        "evolution": total.get("evolution"),
        "evolution_percent": total.get("evolution_percent"),
    }

    accounts = []
    for acct in result.get("accounts", []):
        institution_name = None
        inst = acct.get("institution") or acct.get("bank")
        if inst:
            institution_name = inst.get("name")

        acct_type = None
        bat = acct.get("bank_account_type")
        if bat:
            acct_type = bat.get("display_name") or bat.get("name")

        securities = []
        for sec in acct.get("securities", []):
            sec_info = sec.get("security", {})
            securities.append(
                {
                    "name": sec_info.get("name"),
                    "isin": sec_info.get("isin"),
                    "symbol": sec_info.get("symbol"),
                    "type": sec_info.get("security_type"),
                    "quantity": sec.get("quantity"),
                    "current_price": sec_info.get("current_price"),
                    "current_value": sec.get("current_value"),
                    "buying_price": sec.get("buying_price"),
                    "buying_value": sec.get("buying_value"),
                    "upnl": sec.get("current_upnl"),
                    "upnl_percent": sec.get("current_upnl_percent"),
                    "currency": _currency_code(sec_info),
                }
            )

        fiats = []
        for fiat in acct.get("fiats", []):
            fiats.append(
                {
                    "name": fiat.get("name"),
                    "current_value": fiat.get("current_value"),
                    "upnl": fiat.get("current_upnl"),
                    "currency": _currency_code(fiat),
                }
            )

        accounts.append(
            {
                "id": acct.get("id"),
                "name": acct.get("name"),
                "institution": institution_name,
                "account_type": acct_type,
                "balance": acct.get("balance"),
                "upnl": acct.get("upnl"),
                "upnl_percent": acct.get("current_upnl_percent") or acct.get("evolution_percent"),
                "currency": _currency_code(acct),
                "securities": securities,
                "fiats": fiats if fiats else None,
            }
        )

    return {"total": simplified_total, "accounts": accounts}


def _simplify_cryptos(raw: dict) -> dict:
    result = raw.get("result", {})
    if not result:
        return {"total": {}, "cryptos": []}

    total = result.get("total", {})
    simplified_total = {
        "amount": total.get("amount"),
        "evolution": total.get("evolution"),
        "evolution_percent": total.get("evolution_percent"),
    }

    cryptos = []

    if "accounts" in result:
        for acct in result.get("accounts", []):
            acct_name = acct.get("name")
            for c in acct.get("cryptos", []):
                crypto_info = c.get("crypto", {})
                cryptos.append(
                    {
                        "name": crypto_info.get("name"),
                        "code": crypto_info.get("code"),
                        "quantity": c.get("quantity"),
                        "current_price": crypto_info.get("current_price"),
                        "current_value": c.get("current_value"),
                        "buying_price": c.get("buying_price"),
                        "buying_value": c.get("buying_value"),
                        "upnl": c.get("current_upnl"),
                        "upnl_percent": c.get("current_upnl_percent"),
                        "currency": _currency_code(crypto_info),
                        "account": acct_name,
                    }
                )
    elif isinstance(result.get("result"), list):
        for c in result.get("result", []):
            crypto_info = c.get("crypto", {})
            acct_info = c.get("account", {})
            cryptos.append(
                {
                    "name": crypto_info.get("name"),
                    "code": crypto_info.get("code"),
                    "quantity": c.get("quantity"),
                    "current_price": crypto_info.get("current_price"),
                    "current_value": c.get("current_value"),
                    "buying_price": c.get("buying_price"),
                    "buying_value": c.get("buying_value"),
                    "upnl": c.get("current_upnl"),
                    "upnl_percent": c.get("current_upnl_percent"),
                    "currency": _currency_code(crypto_info),
                    "account": acct_info.get("name"),
                }
            )

    return {"total": simplified_total, "cryptos": cryptos}


def _simplify_real_estates(raw: dict) -> list:
    items = raw.get("result", [])
    if not items:
        return []

    properties = []
    for item in items:
        loans = []
        for loan in item.get("loans", []):
            loans.append(
                {
                    "name": loan.get("name"),
                    "total_amount": loan.get("total_amount"),
                    "outstanding_capital": loan.get("outstanding_capital"),
                    "monthly_repayment": loan.get("monthly_repayment"),
                    "interest_rate": loan.get("interest_rate"),
                    "remaining_months": loan.get("remaining_months"),
                    "start_date": loan.get("start_date"),
                    "end_date": loan.get("end_date"),
                }
            )

        rental_info = None
        if item.get("category") == "rent":
            rental_info = {
                "monthly_rent": item.get("monthly_rent"),
                "monthly_charges": item.get("monthly_charges"),
                "yearly_taxes": item.get("yearly_taxes"),
                "rental_period": item.get("rental_period"),
                "rental_type": item.get("rental_type"),
            }

        properties.append(
            {
                "id": item.get("id"),
                "name": item.get("name") or item.get("address_formatted"),
                "address": item.get("address_formatted"),
                "category": item.get("category"),
                "building_type": item.get("building_type"),
                "surface": item.get("surface"),
                "ownership_percentage": item.get("ownership_percentage"),
                "current_value": item.get("current_value"),
                "buying_price": item.get("buying_price"),
                "buying_value": item.get("buying_value"),
                "upnl": item.get("current_upnl"),
                "upnl_percent": item.get("current_upnl_percent"),
                "currency": _currency_code(item),
                "renovation_fees": item.get("renovation_fees"),
                "notary_fees": item.get("notary_fees"),
                "bought_at": item.get("bought_at"),
                "rental": rental_info,
                "loans": loans if loans else None,
            }
        )

    return properties


def _simplify_scpis(raw: dict) -> list:
    items = raw.get("result", [])
    if not items:
        return []

    scpis = []
    for item in items:
        scpi_info = item.get("scpi", {})
        acct = item.get("account", {})
        scpis.append(
            {
                "id": item.get("id"),
                "name": scpi_info.get("name"),
                "quantity": item.get("quantity"),
                "current_price": scpi_info.get("current_price"),
                "current_value": item.get("current_value"),
                "buying_price": item.get("buying_price"),
                "buying_value": item.get("buying_value"),
                "upnl": item.get("current_upnl"),
                "upnl_percent": item.get("current_upnl_percent"),
                "currency": _currency_code(item),
                "account": acct.get("name"),
            }
        )

    return scpis


def _simplify_fonds_euro(raw: dict) -> list:
    items = raw.get("result", [])
    if not items:
        return []

    funds = []
    for item in items:
        fonds_info = item.get("fonds_euro", {})
        acct = item.get("account", {})
        funds.append(
            {
                "id": item.get("id"),
                "name": fonds_info.get("name"),
                "current_value": item.get("current_value"),
                "buying_price": item.get("buying_price"),
                "buying_value": item.get("buying_value"),
                "upnl": item.get("current_upnl"),
                "upnl_percent": item.get("current_upnl_percent"),
                "annual_yield": fonds_info.get("annual_yield"),
                "currency": _currency_code(item),
                "account": acct.get("name"),
            }
        )

    return funds


def _simplify_holdings_accounts(raw: dict) -> dict:
    """Simplify holdings accounts to essential information only."""
    items = raw.get("result", [])
    if not items:
        return {"accounts": [], "summary": {}}

    accounts = []
    total_balance = 0
    by_type = {}

    for item in items:
        acct_type = item.get("bank_account_type")
        type_name = acct_type.get("display_name") if acct_type else "Other"
        type_slug = acct_type.get("name") if acct_type else "other"

        inst = item.get("institution") or item.get("bank")
        institution_name = inst.get("name") if inst else None

        balance = item.get("balance") or 0
        total_balance += balance

        # Count by type
        if type_name not in by_type:
            by_type[type_name] = {"count": 0, "balance": 0}
        by_type[type_name]["count"] += 1
        by_type[type_name]["balance"] += balance

        accounts.append({
            "id": item.get("id"),
            "name": item.get("name"),
            "institution": institution_name,
            "account_type": type_name,
            "type_slug": type_slug,
            "balance": balance,
            "currency": _currency_code(item),
        })

    return {
        "summary": {
            "total_accounts": len(accounts),
            "total_balance": total_balance,
            "by_type": by_type,
        },
        "accounts": accounts,
    }


# ---------------------------------------------------------------------------
# MCP Tools
# ---------------------------------------------------------------------------


@mcp.tool
def signin(mfa_code: str) -> dict:
    """
    Sign in to Finary.  This MUST be called before any other tool.

    Credentials (email / password) are provided via environment variables.
    The MFA TOTP code must be obtained from the user — ask them for the
    6-digit code from their authenticator app, then pass it here.

    Args:
        mfa_code: The 6-digit TOTP code from the user's authenticator app.

    Returns:
        A status dict: {"status": "ok"} on success, or an error message.
    """
    email = os.environ.get("FINARY_EMAIL")
    password = os.environ.get("FINARY_PASSWORD")
    if not email or not password:
        return {
            "status": "error",
            "message": (
                "FINARY_EMAIL and FINARY_PASSWORD environment variables are "
                "not set.  They must be configured in the Docker / MCP config."
            ),
        }

    try:
        result = finary_signin(otp_code=mfa_code)
        if _is_signed_in():
            return {"status": "ok", "message": "Successfully signed in to Finary."}
        # signin didn't raise but jwt wasn't written — inspect response
        errors = result.get("errors", [])
        if errors:
            messages = ", ".join(e.get("long_message", str(e)) for e in errors)
            return {"status": "error", "message": f"Login failed: {messages}"}
        return {"status": "error", "message": "Login failed with an unknown error.", "raw": result}
    except RuntimeError as exc:
        return {"status": "error", "message": str(exc)}
    except Exception as exc:
        return {"status": "error", "message": f"Unexpected error: {exc}"}


@mcp.tool
def investments() -> dict:
    """
    Get all investment accounts and their securities from Finary.

    Returns a simplified summary with:
    - total: overall portfolio amount, evolution, and evolution_percent
    - accounts: list of investment accounts, each containing:
      - name, institution, account_type, balance, upnl, currency
      - securities: list of held securities with name, ISIN, quantity,
        current_value, buying_price, upnl, upnl_percent
    """
    session = _require_session()
    raw = get_portfolio_investments(session)
    return _simplify_investments(raw)


@mcp.tool
def cryptos() -> dict:
    """
    Get all cryptocurrency holdings from Finary.

    Returns a simplified summary with:
    - total: overall crypto portfolio amount, evolution, evolution_percent
    - cryptos: list of crypto holdings with name, code, quantity,
      current_price, current_value, buying_price, upnl, upnl_percent, account
    """
    session = _require_session()
    raw = get_portfolio_cryptos(session)
    return _simplify_cryptos(raw)


@mcp.tool
def real_estates() -> list:
    """
    Get all real estate properties from Finary.

    Returns a simplified list of properties, each with:
    - name, address, category, building_type, surface, ownership_percentage
    - current_value, buying_price, buying_value, upnl, upnl_percent
    - renovation_fees, notary_fees, bought_at
    - rental info (if category is rent): monthly_rent, charges, taxes
    - loans: outstanding_capital, monthly_repayment, interest_rate, remaining_months
    """
    session = _require_session()
    raw = get_user_real_estates(session)
    return _simplify_real_estates(raw)


@mcp.tool
def scpis() -> list:
    """
    Get all SCPI (Société Civile de Placement Immobilier) holdings from Finary.

    Returns a simplified list of SCPI holdings, each with:
    - name, quantity, current_price, current_value,
      buying_price, buying_value, upnl, upnl_percent, currency, account
    """
    session = _require_session()
    raw = get_user_scpis(session)
    return _simplify_scpis(raw)


@mcp.tool
def fonds_euro() -> list:
    """
    Get all Euro fund (fonds euro) holdings from Finary.

    Returns a simplified list of euro fund holdings, each with:
    - name, current_value, buying_price, buying_value,
      upnl, upnl_percent, annual_yield, currency, account
    """
    session = _require_session()
    raw = get_user_fonds_euro(session)
    return _simplify_fonds_euro(raw)


@mcp.tool
def holdings_accounts() -> dict:
    """
    Get all holdings accounts from Finary (checking, savings, credit cards, loans, etc.).

    Returns a simplified summary with:
    - summary: total_accounts, total_balance, breakdown by account type
    - accounts: list of all accounts with name, institution, type, balance, currency

    This endpoint includes ALL account types:
    - Banking: checking, savings (Livret A, LDDS), joint accounts
    - Credit: credit cards, loans
    - Investment: PEA, Assurance Vie, Compte-Titres (balance only, no securities detail)
    - Other: crypto accounts, real estate, crowdlending

    Note: For detailed investment securities (ISIN, quantities, P&L), use the investments() tool.
    """
    session = _require_session()
    raw = get_holdings_accounts(session)
    return _simplify_holdings_accounts(raw)


@mcp.tool
def portfolio() -> dict:
    """
    Get the complete portfolio overview from all Finary endpoints.

    Returns a comprehensive summary combining:
    - holdings_accounts: all accounts (checking, savings, investments, loans, etc.)
    - investments: detailed investment securities with P&L
    - cryptos: cryptocurrency holdings
    - real_estates: real estate properties
    - scpis: SCPI holdings
    - fonds_euro: euro fund holdings

    Use this for a complete financial picture. For specific asset classes, use individual tools.
    """
    session = _require_session()

    # Fetch all data in parallel would be ideal, but for simplicity we'll do sequential
    holdings = _simplify_holdings_accounts(get_holdings_accounts(session))
    invs = _simplify_investments(get_portfolio_investments(session))
    cryptos_data = _simplify_cryptos(get_portfolio_cryptos(session))
    re_data = _simplify_real_estates(get_user_real_estates(session))
    scpis_data = _simplify_scpis(get_user_scpis(session))
    fonds_data = _simplify_fonds_euro(get_user_fonds_euro(session))

    # Build summary
    total_value = holdings.get("summary", {}).get("total_balance", 0)

    return {
        "summary": {
            "total_accounts": holdings.get("summary", {}).get("total_accounts", 0),
            "total_value": total_value,
            "investment_value": invs.get("total", {}).get("amount", 0),
            "crypto_value": cryptos_data.get("total", {}).get("amount", 0),
        },
        "holdings_accounts": holdings,
        "investments": invs,
        "cryptos": cryptos_data,
        "real_estates": re_data,
        "scpis": scpis_data,
        "fonds_euro": fonds_data,
    }


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    mcp.run()
