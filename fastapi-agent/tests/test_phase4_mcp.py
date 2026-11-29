import os
import sys
from pathlib import Path
import pytest
from fastapi.testclient import TestClient

# Ensure mcp-server is in Python path for test execution
MCP_SERVER_DIR = Path(__file__).resolve().parent.parent.parent / "mcp-server"
if str(MCP_SERVER_DIR) not in sys.path:
    sys.path.insert(0, str(MCP_SERVER_DIR))

from server import app as mcp_app
from tools import (
    TOOLS_MANIFEST,
    execute_adjust_credit_limit,
    execute_create_escalation,
    execute_dispute_charge,
    execute_get_account,
    execute_list_accounts,
    execute_list_escalations,
    execute_replace_card,
    execute_resolve_escalation,
    execute_waive_fee,
)
from app.models.schemas import ChatRequest
from app.api.chat import handle_chat
from app.policy.repository import reset_account_store


mcp_test_client = TestClient(mcp_app)


@pytest.fixture(autouse=True)
def reset_state():
    reset_account_store()


# =====================================================================
# 1. MCP Manifest & Protocol Tests
# =====================================================================

def test_mcp_tools_manifest_structure():
    """Verify approved MCP tools conform to Model Context Protocol schema specifications."""
    tool_names = [t["name"] for t in TOOLS_MANIFEST]
    assert "waive_fee" in tool_names
    assert "adjust_credit_limit" in tool_names
    assert "replace_card" in tool_names
    assert "get_account" in tool_names
    assert "dispute_charge" in tool_names
    assert "create_escalation" in tool_names
    assert "list_escalations" in tool_names
    assert "resolve_escalation" in tool_names
    assert "list_accounts" in tool_names
    assert len(TOOLS_MANIFEST) == 9

    for tool in TOOLS_MANIFEST:
        assert "name" in tool
        assert "description" in tool
        assert "inputSchema" in tool
        assert tool["inputSchema"]["type"] == "object"
        assert "properties" in tool["inputSchema"]
        assert "required" in tool["inputSchema"]


def test_mcp_jsonrpc_tools_list():
    """Verify JSON-RPC 2.0 tools/list method returns registered tools."""
    response = mcp_test_client.post(
        "/mcp",
        json={
            "jsonrpc": "2.0",
            "method": "tools/list",
            "params": {},
            "id": 42,
        },
    )
    assert response.status_code == 200
    data = response.json()
    assert data["jsonrpc"] == "2.0"
    assert data["id"] == 42
    assert "result" in data
    assert len(data["result"]["tools"]) == 9


def test_mcp_jsonrpc_unknown_method():
    """Verify JSON-RPC 2.0 error response for unrecognized methods."""
    response = mcp_test_client.post(
        "/mcp",
        json={
            "jsonrpc": "2.0",
            "method": "database/raw_query",
            "params": {"sql": "DROP TABLE accounts;"},
            "id": 99,
        },
    )
    assert response.status_code == 200
    data = response.json()
    assert "error" in data
    assert data["error"]["code"] == -32601
    assert "not found" in data["error"]["message"].lower()


# =====================================================================
# 2. ACID Transactional Core Tool Execution Tests
# =====================================================================

def test_mcp_execute_get_account():
    """Verify reading account state directly from PostgreSQL."""
    acc = execute_get_account("ACC-1001")
    assert acc["status"] == "active"
    assert acc["account_number"] == "ACC-1001"
    assert acc["name"] == "Alice Johnson"


def test_mcp_execute_waive_fee_acid_delta():
    """Verify waive_fee performs ACID update with before/after state and audit logging."""
    before_acc = execute_get_account("ACC-1001")
    init_balance = float(before_acc["balance"])
    init_waivers = int(before_acc["fees_waived_this_quarter"])

    res = execute_waive_fee(account_id="ACC-1001", amount=50.0, fee_type="late_fee")
    assert res["status"] == "SUCCESS"
    assert res["acid_guarantee"] == "COMMITTED"
    assert "transaction_id" in res

    db_state = res["database_state"]
    assert db_state["balance"]["before"] == init_balance
    assert abs(db_state["balance"]["after"] - (init_balance - 50.0)) < 0.01
    assert db_state["fees_waived_this_quarter"]["after"] == init_waivers + 1

    assert res["transaction_id"] > 0
    assert res["account_id"] == "ACC-1001"
    assert res["tool"] == "waive_fee"

    # Verify audit transaction record directly in PostgreSQL
    from db import get_db_connection
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT * FROM audit_transactions WHERE id = %s;", (res["transaction_id"],))
            row = cur.fetchone()
            assert row is not None
            assert row["account_number"] == "ACC-1001"
            assert row["transaction_type"] == "FEE_WAIVER"


def test_mcp_execute_adjust_credit_limit():
    """Verify adjust_credit_limit updates credit line and writes audit record."""
    acc_id = "ACC-1002"
    res = execute_adjust_credit_limit(account_id=acc_id, new_limit=7500.0)
    assert res["status"] == "SUCCESS"
    assert res["acid_guarantee"] == "COMMITTED"
    assert res["database_state"]["credit_limit"]["after"] == 7500.0

    current = execute_get_account(acc_id)
    assert float(current["credit_limit"]) == 7500.0


def test_mcp_execute_replace_card():
    """Verify replace_card records replacement order and estimates delivery accurately."""
    res = execute_replace_card(
        account_id="ACC-1001",
        reason="damaged",
        delivery_type="expedited",
    )
    assert res["status"] == "SUCCESS"
    assert res["acid_guarantee"] == "COMMITTED"
    assert res["delivery_type"] == "expedited"
    assert res["estimated_delivery_days"] == 2
    assert "replacement_id" in res


def test_mcp_nonexistent_account_fails_gracefully():
    """Verify attempting to waive fee on non-existent account rolls back safely."""
    with pytest.raises(ValueError) as excinfo:
        execute_waive_fee(account_id="ACC-NONEXISTENT-9999", amount=50.0)
    assert "Account 'ACC-NONEXISTENT-9999' not found" in str(excinfo.value)


def test_mcp_suspended_account_fails_gracefully():
    """Verify attempting to waive fee on suspended account ACC-1003 is rejected."""
    with pytest.raises(ValueError) as excinfo:
        execute_waive_fee(account_id="ACC-1003", amount=50.0)
    assert "not active" in str(excinfo.value)


# =====================================================================
# 3. JSON-RPC tools/call Endpoint Integration
# =====================================================================

def test_mcp_jsonrpc_tools_call_success():
    """Test calling waive_fee on active account through JSON-RPC HTTP endpoint."""
    response = mcp_test_client.post(
        "/mcp",
        json={
            "jsonrpc": "2.0",
            "method": "tools/call",
            "params": {
                "name": "waive_fee",
                "arguments": {
                    "account_id": "ACC-1001",
                    "amount": 25.0,
                    "fee_type": "foreign_transaction_fee",
                },
            },
            "id": 101,
        },
    )
    assert response.status_code == 200
    data = response.json()
    assert data["jsonrpc"] == "2.0"
    assert data["id"] == 101
    assert "result" in data
    assert data["result"]["isError"] is False
    assert data["result"]["data"]["status"] == "SUCCESS"


# =====================================================================
# 4. Defense-in-Depth Orchestration Tests (Policy -> MCP Gate)
# =====================================================================

def test_chat_blocks_mcp_when_policy_rejected():
    """
    CRITICAL DEFENSE-IN-DEPTH:
    When policy engine returns REJECTED, MCP tool MUST NOT be executed.
    """
    # ACC-1002 has tenure 3 months (less than 6 required)
    req = ChatRequest(
        message="Please increase my credit limit to $6,000",
        account_id="ACC-1002",
    )
    resp = handle_chat(req)

    assert resp.policy_decision == "REJECTED"
    assert resp.status == "policy_rejected"
    assert resp.execution_result is not None
    assert resp.execution_result["status"] == "BLOCKED_BY_POLICY"
    assert resp.execution_result["tool_called"] is None


def test_chat_blocks_mcp_when_policy_escalated():
    """
    CRITICAL DEFENSE-IN-DEPTH:
    When policy engine returns NEEDS_ESCALATION, MCP tool MUST NOT be executed.
    """
    # Alice requests a fee waiver of $250 (exceeds $150 threshold, requires escalation)
    req = ChatRequest(
        message="Please waive my annual membership fee of $250",
        account_id="ACC-1001",
    )
    resp = handle_chat(req)

    assert resp.policy_decision == "NEEDS_ESCALATION"
    assert resp.status == "policy_escalated"
    assert resp.execution_result is not None
    assert resp.execution_result["status"] == "ESCALATED_MANUAL_REVIEW"
    assert resp.execution_result["tool_called"] is None


# =====================================================================
# 5. Dispute Charge & Provisional Credit Tests
# =====================================================================

def test_mcp_execute_dispute_charge():
    """Verify dispute_charge applies provisional credit, updates balance, and logs audit record."""
    acc_id = "ACC-1001"
    before_acc = execute_get_account(acc_id)
    init_balance = float(before_acc["balance"])

    dispute_amount = 75.50
    merchant = "Stripe Cloud Services"

    res = execute_dispute_charge(
        account_id=acc_id,
        amount=dispute_amount,
        merchant=merchant,
        reason="unauthorized_transaction",
    )

    assert res["status"] == "SUCCESS"
    assert res["tool"] == "dispute_charge"
    assert res["acid_guarantee"] == "COMMITTED"
    assert res["provisional_credit"] == dispute_amount
    assert res["merchant"] == merchant
    assert "dispute_id" in res
    assert "transaction_id" in res

    # Verify balance was decremented by provisional credit
    after_acc = execute_get_account(acc_id)
    assert abs(float(after_acc["balance"]) - (init_balance - dispute_amount)) < 0.01

    # Verify row in disputes table
    from db import get_db_connection
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT * FROM disputes WHERE dispute_id = %s;", (res["dispute_id"],))
            disp_row = cur.fetchone()
            assert disp_row is not None
            assert disp_row["account_number"] == acc_id
            assert float(disp_row["amount"]) == dispute_amount
            assert disp_row["status"] == "provisional_credit_applied"


# =====================================================================
# 6. HITL Escalations Lifecycle & Supervisor Resolution Tests
# =====================================================================

def test_mcp_execute_escalation_lifecycle():
    """
    Verify complete Human-in-the-Loop lifecycle:
    1. Create escalation ticket in PostgreSQL.
    2. Query pending tickets via list_escalations.
    3. Supervisor resolves ticket as APPROVED.
    4. Underlying ACID tool (credit limit adjustment) executes automatically.
    """
    acc_id = "ACC-1001"
    cur_acc = execute_get_account(acc_id)
    old_limit = float(cur_acc["credit_limit"])
    requested_limit = 13500.0  # 35% increase (requires escalation)

    # 1. Create escalation
    esc = execute_create_escalation(
        account_id=acc_id,
        intent="credit_limit_increase",
        rule_name="POL-CLI-003:ManualUnderwritingEscalation",
        reason="Requested 35% increase requires manual underwriting review.",
        requested_amount=requested_limit,
        slots={"requested_limit": requested_limit},
    )
    assert esc["status"] == "SUCCESS"
    esc_id = esc["escalation_id"]
    assert esc["ticket_status"] == "pending"

    # 2. List escalations and verify presence
    queue = execute_list_escalations(status="pending")
    matching = [item for item in queue if item["escalation_id"] == esc_id]
    assert len(matching) == 1
    assert matching[0]["account_number"] == acc_id
    assert matching[0]["status"] == "pending"

    # 3. Resolve escalation as APPROVED
    resolve_res = execute_resolve_escalation(
        escalation_id=esc_id,
        action="APPROVED",
        reviewed_by="Chief Risk Officer",
        notes="Customer has pristine payment history; approved.",
    )
    assert resolve_res["status"] == "SUCCESS"
    assert resolve_res["action"] == "APPROVED"
    assert resolve_res["underlying_execution"] is not None
    assert resolve_res["underlying_execution"]["status"] == "SUCCESS"

    # 4. Verify credit limit was updated in database
    after_acc = execute_get_account(acc_id)
    assert float(after_acc["credit_limit"]) == requested_limit


def test_mcp_execute_escalation_rejection():
    """Verify supervisor rejection marks ticket rejected and does NOT execute underlying tool."""
    acc_id = "ACC-1002"
    cur_acc = execute_get_account(acc_id)
    old_waivers = int(cur_acc["fees_waived_this_quarter"])

    esc = execute_create_escalation(
        account_id=acc_id,
        intent="fee_waiver",
        rule_name="POL-FW-002:HighValueFeeEscalation",
        reason="Fee waiver of $250 exceeds automatic threshold.",
        requested_amount=250.0,
        slots={"amount": 250.0},
    )
    esc_id = esc["escalation_id"]

    resolve_res = execute_resolve_escalation(
        escalation_id=esc_id,
        action="REJECTED",
        reviewed_by="Supervisor Jane",
        notes="Customer account is under 6 months old; waiver rejected.",
    )
    assert resolve_res["status"] == "SUCCESS"
    assert resolve_res["action"] == "REJECTED"
    assert resolve_res["underlying_execution"] is None

    # Verify waiver count was NOT incremented
    after_acc = execute_get_account(acc_id)
    assert int(after_acc["fees_waived_this_quarter"]) == old_waivers


def test_mcp_execute_list_accounts():
    """Verify execute_list_accounts retrieves all seeded accounts from PostgreSQL."""
    accounts = execute_list_accounts()
    assert len(accounts) >= 4
    acc_numbers = [a["account_number"] for a in accounts]
    assert "ACC-1001" in acc_numbers
    assert "ACC-1002" in acc_numbers
    assert "ACC-1003" in acc_numbers
    assert "ACC-1004" in acc_numbers


def test_chat_orchestration_escalation_creates_ticket():
    """Verify that when policy engine escalates, an escalation ticket is generated."""
    req = ChatRequest(
        message="Please waive my membership fee of $300",
        account_id="ACC-1001",
    )
    resp = handle_chat(req)

    assert resp.policy_decision == "NEEDS_ESCALATION"
    assert resp.status == "policy_escalated"
    assert "Ticket #" in resp.message
    assert "ESC-" in resp.message
    assert resp.execution_result["tool_called"] is None
    assert "escalation_id" in resp.execution_result

