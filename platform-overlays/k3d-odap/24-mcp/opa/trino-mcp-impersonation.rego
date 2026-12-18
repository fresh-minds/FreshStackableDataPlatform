package trino

import rego.v1

# Platform MCP server (FS ADR-0015, platform-overlays/k3d-odap/24-mcp).
#
# The MCP server verifies the caller's Keycloak token, then queries Trino with
# its own password account `mcp-server` and the caller's username as the
# session user (X-Trino-User). This rule lets exactly that account act for a
# person, so every other rule decides on the person's own roles and grants
# (ADR-0012), as for a notebook user. It never acts for a service account,
# and on its own `mcp-server` has no role, so it cannot read any data itself.
# ADR-0013 removed ImpersonateUser for everyone else; this is the explicit,
# single-principal exception it calls for.

mcp_trino_principal := "mcp-server"

mcp_non_impersonable_users := {
	"smoketest", "superset", "openmetadata", "nao-agent",
	"mcp-server", "admin", "root", "trino",
}

allow if {
	input.action.operation == "ImpersonateUser"
	input.context.identity.user == mcp_trino_principal
	target := input.action.resource.user.user
	is_string(target)
	target != ""
	not target in mcp_non_impersonable_users
	not startswith(target, "service-account-")
}
