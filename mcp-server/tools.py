import json
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from db import get_db_connection

# Approved MCP Tool Definitions following the Model Context Protocol specification
TOOLS_MANIFEST = [
    {
        "name": "waive_fee",
        "description": "Waives a cardholder fee, decrements account balance, increments quarterly fee waiver count, and records an ACID audit transaction.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "account_id": {
                    "type": "string",
                    "description": "Unique cardholder account identifier (e.g. ACC-1001)",
                },
                "amount": {
                    "type": "number",
                    "description": "Fee amount to waive/credit (defaults to $95.00 if omitted)",
                },
                "fee_type": {
                    "type": "string",
                    "description": "Category of fee (e.g. annual_fee, late_fee, foreign_transaction_fee)",
                },
            },
            "required": ["account_id"],
        },
    },
    {
        "name": "adjust_credit_limit",
        "description": "Adjusts revolving credit limit for a cardholder in an ACID transaction and records an audit log.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "account_id": {
                    "type": "string",
                    "description": "Unique cardholder account identifier (e.g. ACC-1001)",
                },
                "new_limit": {
                    "type": "number",
                    "description": "The approved new revolving credit limit amount",
                },
            },
            "required": ["account_id", "new_limit"],
        },
    },
    {
        "name": "replace_card",
        "description": "Authorizes and orders a physical credit card replacement, registers dispatch order, and logs audit record.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "account_id": {
                    "type": "string",
                    "description": "Unique cardholder account identifier (e.g. ACC-1001)",
                },
                "reason": {
                    "type": "string",
                    "description": "Reason for replacement: stolen, lost, damaged, expired",
                },
                "delivery_type": {
                    "type": "string",
                    "description": "Delivery method: standard or expedited",
                },
            },
            "required": ["account_id"],
        },
    },
    {
        "name": "get_account",
        "description": "Retrieves the current real-time core banking account record from PostgreSQL.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "account_id": {
                    "type": "string",
                    "description": "Unique cardholder account identifier",
                },
            },
            "required": ["account_id"],
        },
    },
    {
        "name": "dispute_charge",
        "description": "Logs an unauthorized transaction dispute, issues statutory provisional credit, decrements account balance, and writes to the audit ledger.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "account_id": {
                    "type": "string",
                    "description": "Unique cardholder account identifier",
                },
                "amount": {
                    "type": "number",
                    "description": "Disputed transaction dollar amount",
                },
                "merchant": {
                    "type": "string",
                    "description": "Merchant name associated with the disputed charge",
                },
                "reason": {
                    "type": "string",
                    "description": "Dispute reason (e.g. unauthorized_transaction, fraudulent_charge)",
                },
            },
            "required": ["account_id", "amount"],
        },
    },
    {
        "name": "create_escalation",
        "description": "Creates an audit-logged human-in-the-loop escalation ticket for high-value requests or risk reviews.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "account_id": {
                    "type": "string",
                    "description": "Unique cardholder account identifier",
                },
                "intent": {
                    "type": "string",
                    "description": "Originating request intent",
                },
                "rule_name": {
                    "type": "string",
                    "description": "Policy rule that mandated escalation",
                },
                "reason": {
                    "type": "string",
                    "description": "Detailed escalation justification",
                },
                "requested_amount": {
                    "type": "number",
                    "description": "Optional financial amount involved in request",
                },
                "slots": {
                    "type": "object",
                    "description": "Extracted conversational parameters",
                },
            },
            "required": ["account_id", "intent", "rule_name", "reason"],
        },
    },
    {
        "name": "list_escalations",
        "description": "Retrieves pending and historical human-in-the-loop escalation tickets.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "status": {
                    "type": "string",
                    "description": "Filter by status: pending, approved, rejected, or all",
                },
            },
            "required": [],
        },
    },
    {
        "name": "resolve_escalation",
        "description": "Resolves an escalation ticket with supervisor approval or rejection, automatically executing the underlying action upon approval.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "escalation_id": {
                    "type": "string",
                    "description": "Unique escalation docket identifier (e.g. ESC-1001-...)",
                },
                "action": {
                    "type": "string",
                    "enum": ["APPROVED", "REJECTED"],
                    "description": "Supervisor decision",
                },
                "reviewed_by": {
                    "type": "string",
                    "description": "Supervisor name or agent identifier",
                },
                "notes": {
                    "type": "string",
                    "description": "Supervisory review reasoning",
                },
            },
            "required": ["escalation_id", "action"],
        },
    },
    {
        "name": "list_accounts",
        "description": "Retrieves all core banking cardholder account records from PostgreSQL.",
        "inputSchema": {
            "type": "object",
            "properties": {},
            "required": [],
        },
    },
]


def execute_waive_fee(
    account_id: str,
    amount: Optional[float] = 95.0,
    fee_type: str = "annual_fee",
) -> Dict[str, Any]:
    """
    Executes a fee waiver as an ACID transaction against PostgreSQL.
    1. Lock row with SELECT ... FOR UPDATE
    2. Adjust balance = balance - amount (or credit)
    3. Increment fees_waived_this_quarter = fees_waived_this_quarter + 1
    4. Write immutable record to audit_transactions
    5. Commit transaction
    """
    waiver_amount = float(amount) if amount is not None else 95.0

    with get_db_connection() as conn:
        with conn.cursor() as cur:
            # 1. Lock and fetch current row state
            cur.execute(
                "SELECT id, account_number, name, balance, fees_waived_this_quarter, status "
                "FROM accounts WHERE account_number = %s FOR UPDATE;",
                (account_id,),
            )
            row = cur.fetchone()
            if not row:
                raise ValueError(f"Account '{account_id}' not found in core banking database")

            if row["status"] != "active":
                raise ValueError(f"Account '{account_id}' is not active (status: {row['status']})")

            before_balance = float(row["balance"])
            before_waivers = int(row["fees_waived_this_quarter"])

            # 2. Compute updated balances
            new_balance = round(max(0.0, before_balance - waiver_amount), 2)
            new_waivers = before_waivers + 1

            # 3. Update account record
            cur.execute(
                "UPDATE accounts SET balance = %s, fees_waived_this_quarter = %s "
                "WHERE account_number = %s;",
                (new_balance, new_waivers, account_id),
            )

            # 4. Insert transaction audit record
            description = (
                f"Fee waiver of ${waiver_amount:.2f} granted for {fee_type.replace('_', ' ')}. "
                f"Previous balance: ${before_balance:.2f}, New balance: ${new_balance:.2f}."
            )
            cur.execute(
                "INSERT INTO audit_transactions (account_number, transaction_type, amount, description) "
                "VALUES (%s, %s, %s, %s) RETURNING id, created_at;",
                (account_id, "FEE_WAIVER", waiver_amount, description),
            )
            audit_row = cur.fetchone()
            tx_id = audit_row["id"]
            tx_time = audit_row["created_at"].isoformat()

    return {
        "status": "SUCCESS",
        "tool": "waive_fee",
        "account_id": account_id,
        "transaction_id": tx_id,
        "fee_type": fee_type,
        "amount_waived": waiver_amount,
        "database_state": {
            "balance": {
                "before": before_balance,
                "after": new_balance,
                "delta": -waiver_amount,
            },
            "fees_waived_this_quarter": {
                "before": before_waivers,
                "after": new_waivers,
            },
        },
        "executed_at": tx_time,
        "acid_guarantee": "COMMITTED",
    }


def execute_adjust_credit_limit(account_id: str, new_limit: float) -> Dict[str, Any]:
    """
    Adjusts credit limit in an ACID transaction.
    """
    limit_val = float(new_limit)

    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT id, account_number, credit_limit, status FROM accounts "
                "WHERE account_number = %s FOR UPDATE;",
                (account_id,),
            )
            row = cur.fetchone()
            if not row:
                raise ValueError(f"Account '{account_id}' not found in core banking database")

            if row["status"] != "active":
                raise ValueError(f"Account '{account_id}' is not active (status: {row['status']})")

            before_limit = float(row["credit_limit"])

            cur.execute(
                "UPDATE accounts SET credit_limit = %s WHERE account_number = %s;",
                (limit_val, account_id),
            )

            description = f"Credit limit adjusted from ${before_limit:,.2f} to ${limit_val:,.2f}."
            cur.execute(
                "INSERT INTO audit_transactions (account_number, transaction_type, amount, description) "
                "VALUES (%s, %s, %s, %s) RETURNING id, created_at;",
                (account_id, "CREDIT_LIMIT_ADJUSTMENT", limit_val - before_limit, description),
            )
            audit_row = cur.fetchone()
            tx_id = audit_row["id"]
            tx_time = audit_row["created_at"].isoformat()

    return {
        "status": "SUCCESS",
        "tool": "adjust_credit_limit",
        "account_id": account_id,
        "transaction_id": tx_id,
        "database_state": {
            "credit_limit": {
                "before": before_limit,
                "after": limit_val,
                "delta": limit_val - before_limit,
            },
        },
        "executed_at": tx_time,
        "acid_guarantee": "COMMITTED",
    }


def execute_replace_card(
    account_id: str,
    reason: str = "stolen",
    delivery_type: str = "standard",
) -> Dict[str, Any]:
    """
    Registers card replacement order and audit log in an ACID transaction.
    """
    reason = reason or "stolen"
    delivery_type = delivery_type or "standard"

    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT id, account_number, status FROM accounts WHERE account_number = %s FOR UPDATE;",
                (account_id,),
            )
            row = cur.fetchone()
            if not row:
                raise ValueError(f"Account '{account_id}' not found in core banking database")

            if row["status"] == "suspended":
                raise ValueError(f"Account '{account_id}' is suspended. Replacement card blocked.")

            cur.execute(
                "INSERT INTO card_replacements (account_number, reason, delivery_type, status) "
                "VALUES (%s, %s, %s, 'dispatched') RETURNING id, created_at;",
                (account_id, reason, delivery_type),
            )
            rep_row = cur.fetchone()
            rep_id = rep_row["id"]
            rep_time = rep_row["created_at"].isoformat()

            description = f"Replacement card ordered. Reason: {reason}, Delivery: {delivery_type}."
            cur.execute(
                "INSERT INTO audit_transactions (account_number, transaction_type, amount, description) "
                "VALUES (%s, %s, %s, %s) RETURNING id;",
                (account_id, "CARD_REPLACEMENT", 0.00, description),
            )
            tx_row = cur.fetchone()

    estimated_days = 2 if delivery_type == "expedited" else 5

    return {
        "status": "SUCCESS",
        "tool": "replace_card",
        "account_id": account_id,
        "replacement_id": rep_id,
        "transaction_id": tx_row["id"],
        "reason": reason,
        "delivery_type": delivery_type,
        "dispatch_status": "dispatched",
        "estimated_delivery_days": estimated_days,
        "ordered_at": rep_time,
        "acid_guarantee": "COMMITTED",
    }


def execute_get_account(account_id: str) -> Dict[str, Any]:
    """
    Reads live account record from PostgreSQL.
    """
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT account_number, name, balance, credit_limit, fees_waived_this_quarter, tenure_months, status "
                "FROM accounts WHERE account_number = %s;",
                (account_id,),
            )
            row = cur.fetchone()
            if not row:
                raise ValueError(f"Account '{account_id}' not found in core banking database")

            return {
                "account_number": row["account_number"],
                "name": row["name"],
                "balance": float(row["balance"]),
                "credit_limit": float(row["credit_limit"]),
                "fees_waived_this_quarter": int(row["fees_waived_this_quarter"]),
                "tenure_months": int(row["tenure_months"]),
                "status": row["status"],
            }


def execute_dispute_charge(
    account_id: str,
    amount: float,
    merchant: Optional[str] = "Unknown Merchant",
    reason: Optional[str] = "unauthorized_transaction",
) -> Dict[str, Any]:
    """
    Executes a transaction dispute and applies provisional credit under statutory card guardrails:
    1. Lock account row with SELECT ... FOR UPDATE
    2. Validate account is not suspended
    3. Generate unique dispute docket ID (e.g. DSP-<account_id>-<timestamp>)
    4. Apply provisional credit (balance = max(0.0, balance - amount))
    5. Insert dispute record into 'disputes' table
    6. Insert immutable audit trail entry into 'audit_transactions'
    7. Commit transaction
    """
    dispute_amount = float(amount)
    merchant_name = merchant or "Unknown Merchant"
    dispute_reason = reason or "unauthorized_transaction"

    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT id, account_number, balance, status FROM accounts WHERE account_number = %s FOR UPDATE;",
                (account_id,),
            )
            row = cur.fetchone()
            if not row:
                raise ValueError(f"Account '{account_id}' not found in core banking database")

            if row["status"] == "suspended":
                raise ValueError(f"Account '{account_id}' is suspended. Disputes must be submitted via phone agent.")

            before_balance = float(row["balance"])
            new_balance = round(max(0.0, before_balance - dispute_amount), 2)

            cur.execute(
                "UPDATE accounts SET balance = %s WHERE account_number = %s;",
                (new_balance, account_id),
            )

            ts_epoch = int(datetime.now(timezone.utc).timestamp())
            dispute_id = f"DSP-{account_id.replace('ACC-', '')}-{ts_epoch}"

            cur.execute(
                """
                INSERT INTO disputes (dispute_id, account_number, merchant, amount, reason, provisional_credit, status)
                VALUES (%s, %s, %s, %s, %s, %s, 'provisional_credit_applied')
                RETURNING id, created_at;
                """,
                (dispute_id, account_id, merchant_name, dispute_amount, dispute_reason, dispute_amount),
            )
            disp_row = cur.fetchone()
            disp_time = disp_row["created_at"].isoformat()

            audit_desc = (
                f"Dispute filed for ${dispute_amount:.2f} at {merchant_name}. "
                f"Provisional credit of ${dispute_amount:.2f} applied. Reason: {dispute_reason}. "
                f"Balance before: ${before_balance:.2f}, balance after: ${new_balance:.2f}."
            )
            cur.execute(
                """
                INSERT INTO audit_transactions (account_number, transaction_type, amount, description)
                VALUES (%s, %s, %s, %s) RETURNING id;
                """,
                (account_id, "DISPUTE_CHARGE", dispute_amount, audit_desc),
            )
            tx_row = cur.fetchone()
            tx_id = tx_row["id"]

    return {
        "status": "SUCCESS",
        "tool": "dispute_charge",
        "account_id": account_id,
        "dispute_id": dispute_id,
        "transaction_id": tx_id,
        "merchant": merchant_name,
        "amount": dispute_amount,
        "provisional_credit": dispute_amount,
        "reason": dispute_reason,
        "database_state": {
            "balance": {
                "before": before_balance,
                "after": new_balance,
                "delta": -dispute_amount,
            },
        },
        "executed_at": disp_time,
        "acid_guarantee": "COMMITTED",
    }


def execute_create_escalation(
    account_id: str,
    intent: str,
    rule_name: str,
    reason: str,
    requested_amount: Optional[float] = None,
    slots: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    Creates an escalation ticket in PostgreSQL for Human-in-the-Loop underwriting/fraud desk review.
    """
    ts_epoch = int(datetime.now(timezone.utc).timestamp())
    escalation_id = f"ESC-{account_id.replace('ACC-', '')}-{ts_epoch}"
    slots_json = json.dumps(slots or {})
    amount_val = float(requested_amount) if requested_amount is not None else None

    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO escalations (
                    escalation_id, account_number, intent, rule_name, reason, requested_amount, slots, status
                ) VALUES (%s, %s, %s, %s, %s, %s, %s, 'pending')
                RETURNING id, created_at;
                """,
                (escalation_id, account_id, intent, rule_name, reason, amount_val, slots_json),
            )
            esc_row = cur.fetchone()
            esc_pk = esc_row["id"]
            created_at = esc_row["created_at"].isoformat()

            audit_desc = (
                f"Human-in-the-loop escalation ticket #{escalation_id} generated for account {account_id}. "
                f"Intent: {intent}, Rule: {rule_name}. Reason: {reason}."
            )
            cur.execute(
                """
                INSERT INTO audit_transactions (account_number, transaction_type, amount, description)
                VALUES (%s, %s, %s, %s) RETURNING id;
                """,
                (account_id, "ESCALATION_CREATED", amount_val or 0.0, audit_desc),
            )
            tx_row = cur.fetchone()
            tx_id = tx_row["id"]

    return {
        "status": "SUCCESS",
        "tool": "create_escalation",
        "id": esc_pk,
        "escalation_id": escalation_id,
        "account_id": account_id,
        "intent": intent,
        "rule_name": rule_name,
        "reason": reason,
        "requested_amount": amount_val,
        "slots": slots or {},
        "ticket_status": "pending",
        "transaction_id": tx_id,
        "created_at": created_at,
        "acid_guarantee": "COMMITTED",
    }


def execute_list_escalations(status: Optional[str] = "all") -> List[Dict[str, Any]]:
    """
    Queries escalation tickets from PostgreSQL with optional status filter.
    """
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            if status and status.lower() not in ("all", ""):
                cur.execute(
                    """
                    SELECT id, escalation_id, account_number, intent, rule_name, reason,
                           requested_amount, slots, status, reviewed_by, review_notes,
                           created_at, resolved_at
                    FROM escalations
                    WHERE LOWER(status) = %s
                    ORDER BY created_at DESC;
                    """,
                    (status.lower(),),
                )
            else:
                cur.execute(
                    """
                    SELECT id, escalation_id, account_number, intent, rule_name, reason,
                           requested_amount, slots, status, reviewed_by, review_notes,
                           created_at, resolved_at
                    FROM escalations
                    ORDER BY created_at DESC;
                    """
                )
            rows = cur.fetchall()
            results = []
            for r in rows:
                slots_data = r["slots"]
                if isinstance(slots_data, str):
                    try:
                        slots_data = json.loads(slots_data)
                    except Exception:
                        slots_data = {}
                elif slots_data is None:
                    slots_data = {}
                results.append({
                    "id": r["id"],
                    "escalation_id": r["escalation_id"],
                    "account_number": r["account_number"],
                    "intent": r["intent"],
                    "rule_name": r["rule_name"],
                    "reason": r["reason"],
                    "requested_amount": float(r["requested_amount"]) if r["requested_amount"] is not None else None,
                    "slots": slots_data,
                    "status": r["status"],
                    "reviewed_by": r["reviewed_by"],
                    "review_notes": r["review_notes"],
                    "created_at": r["created_at"].isoformat() if r["created_at"] else None,
                    "resolved_at": r["resolved_at"].isoformat() if r["resolved_at"] else None,
                })
            return results


def execute_resolve_escalation(
    escalation_id: str,
    action: str,
    reviewed_by: Optional[str] = "Supervisor",
    notes: Optional[str] = "",
) -> Dict[str, Any]:
    """
    Resolves an escalation ticket with supervisor approval or rejection.
    If APPROVED: dynamically executes the underlying transaction tool in an ACID transaction.
    If REJECTED: marks ticket rejected and audits the supervisory decision.
    """
    normalized_action = action.upper()
    if normalized_action not in ("APPROVED", "REJECTED"):
        raise ValueError(f"Invalid resolution action '{action}'. Must be 'APPROVED' or 'REJECTED'.")

    supervisor = reviewed_by or "Supervisor"
    review_notes = notes or f"Resolution action {normalized_action} executed by {supervisor}."

    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT id, escalation_id, account_number, intent, rule_name, reason,
                       requested_amount, slots, status
                FROM escalations
                WHERE escalation_id = %s FOR UPDATE;
                """,
                (escalation_id,),
            )
            row = cur.fetchone()
            if not row:
                raise ValueError(f"Escalation ticket '{escalation_id}' not found.")

            if row["status"] != "pending":
                raise ValueError(f"Escalation ticket '{escalation_id}' is already resolved (status: {row['status']}).")

            slots_data = row["slots"]
            if isinstance(slots_data, str):
                try:
                    slots_data = json.loads(slots_data)
                except Exception:
                    slots_data = {}
            elif slots_data is None:
                slots_data = {}

            acc_num = row["account_number"]
            intent = row["intent"]
            req_amt = float(row["requested_amount"]) if row["requested_amount"] is not None else None

            now_iso = datetime.now(timezone.utc)
            cur.execute(
                """
                UPDATE escalations
                SET status = %s, reviewed_by = %s, review_notes = %s, resolved_at = %s
                WHERE escalation_id = %s;
                """,
                (normalized_action.lower(), supervisor, review_notes, now_iso, escalation_id),
            )

            audit_type = "ESCALATION_APPROVED" if normalized_action == "APPROVED" else "ESCALATION_REJECTED"
            audit_desc = (
                f"Supervisor {supervisor} marked escalation #{escalation_id} as {normalized_action}. "
                f"Notes: {review_notes}"
            )
            cur.execute(
                """
                INSERT INTO audit_transactions (account_number, transaction_type, amount, description)
                VALUES (%s, %s, %s, %s) RETURNING id;
                """,
                (acc_num, audit_type, req_amt or 0.0, audit_desc),
            )
            tx_row = cur.fetchone()
            audit_id = tx_row["id"]

    # If APPROVED, execute the underlying action tool
    executed_action_result = None
    if normalized_action == "APPROVED":
        if intent in ("fee_waiver", "waive_fee"):
            amt = req_amt if req_amt is not None else slots_data.get("amount", 95.0)
            fee_type = slots_data.get("fee_type", "annual_fee")
            executed_action_result = execute_waive_fee(account_id=acc_num, amount=amt, fee_type=fee_type)
        elif intent in ("credit_limit_increase", "adjust_credit_limit"):
            new_limit = req_amt if req_amt is not None else slots_data.get("requested_limit")
            executed_action_result = execute_adjust_credit_limit(account_id=acc_num, new_limit=new_limit)
        elif intent in ("card_replacement", "replace_card"):
            reason = slots_data.get("reason", "stolen")
            deliv = slots_data.get("delivery_type", "standard")
            executed_action_result = execute_replace_card(account_id=acc_num, reason=reason, delivery_type=deliv)
        elif intent in ("dispute_charge", "dispute"):
            amt = req_amt if req_amt is not None else slots_data.get("amount", 0.0)
            merchant = slots_data.get("merchant", "Unknown Merchant")
            reason = slots_data.get("reason", "unauthorized_transaction")
            executed_action_result = execute_dispute_charge(account_id=acc_num, amount=amt, merchant=merchant, reason=reason)

    return {
        "status": "SUCCESS",
        "tool": "resolve_escalation",
        "escalation_id": escalation_id,
        "action": normalized_action,
        "reviewed_by": supervisor,
        "notes": review_notes,
        "resolved_at": now_iso.isoformat(),
        "audit_transaction_id": audit_id,
        "underlying_execution": executed_action_result,
        "acid_guarantee": "COMMITTED",
    }


def execute_list_accounts() -> List[Dict[str, Any]]:
    """
    Reads all live account records from PostgreSQL.
    """
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT account_number, name, balance, credit_limit, fees_waived_this_quarter, tenure_months, status
                FROM accounts
                ORDER BY account_number ASC;
                """
            )
            rows = cur.fetchall()
            return [
                {
                    "account_number": row["account_number"],
                    "name": row["name"],
                    "balance": float(row["balance"]),
                    "credit_limit": float(row["credit_limit"]),
                    "fees_waived_this_quarter": int(row["fees_waived_this_quarter"]),
                    "tenure_months": int(row["tenure_months"]),
                    "status": row["status"],
                }
                for row in rows
            ]
