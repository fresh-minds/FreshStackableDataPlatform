package trino_test

import rego.v1

import data.trino

impersonate(principal, target) := {
	"context": {"identity": {"user": principal, "groups": []}, "softwareStack": {"trinoVersion": "477"}},
	"action": {"operation": "ImpersonateUser", "resource": {"user": {"user": target}}},
}

test_mcp_may_act_for_a_person if {
	trino.allow with input as impersonate("mcp-server", "demo")
	trino.allow with input as impersonate("mcp-server", "data.steward")
}

test_mcp_never_acts_for_a_service_account if {
	not trino.allow with input as impersonate("mcp-server", "superset")
	not trino.allow with input as impersonate("mcp-server", "smoketest")
	not trino.allow with input as impersonate("mcp-server", "nao-agent")
	not trino.allow with input as impersonate("mcp-server", "mcp-server")
	not trino.allow with input as impersonate("mcp-server", "service-account-portal")
	not trino.allow with input as impersonate("mcp-server", "")
}

test_no_one_else_may_impersonate if {
	not trino.allow with input as impersonate("superset", "demo")
	not trino.allow with input as impersonate("nao-agent", "demo")
	not trino.allow with input as impersonate("demo", "data.steward")
}
