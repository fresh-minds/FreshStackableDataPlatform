// Rol-metadata: leesbare naam, domein, link naar handleiding.
// Capability-data (catalogs/PII/medisch) wordt geladen uit
// role-mappings.generated.json (gegenereerd uit opa-policies-src).

import roleMappings from './role-mappings.generated.json';

export type RoleId =
  | 'data_steward'
  | 'data_engineer'
  | 'platform_admin'
  | 'platform_reader';

export interface RoleMeta {
  id: RoleId;
  displayName: string;
  domain: string;
  category: 'business' | 'tech';
  // Portal-pad naar de gebundelde rol-handleiding (zie
  // portal/src/pages/handleidingen/[role].astro). Sync'ed door
  // portal/scripts/sync-handleidingen.mjs vanuit docs/handleidingen/.
  handleidingPath: string;
}

export const roles: RoleMeta[] = [
  { id: 'data_steward',             displayName: 'Data-steward',             domain: 'Governance',         category: 'tech',     handleidingPath: 'handleidingen/data_steward/' },
  { id: 'data_engineer',            displayName: 'Data-engineer',            domain: 'Pipelines',          category: 'tech',     handleidingPath: 'handleidingen/data_engineer/' },
  { id: 'platform_admin',           displayName: 'Platform-admin',           domain: 'Cluster / security', category: 'tech',     handleidingPath: 'handleidingen/platform_admin/' },
  { id: 'platform_reader',          displayName: 'Demo Reader (read-only)',  domain: 'Alle domeinen (read-only)', category: 'business', handleidingPath: 'handleidingen/data_steward/' },
];

export interface RoleCapability {
  catalogs: string[];
  schemas: string[] | null;
  purposes: string[];
  can_see_pii: boolean;
  can_see_medical: boolean;
  can_see_bankrekening: boolean;
  regio_filter: boolean;
  break_glass: boolean;
  jit_required?: boolean;
  four_eyes_required?: boolean;
  _role_purpose?: string;
}

const rawRoles = (roleMappings as { uwv_role_mappings: { roles: Record<string, RoleCapability> } })
  .uwv_role_mappings.roles;

export function capabilityFor(role: RoleId): RoleCapability | undefined {
  return rawRoles[role];
}

export function roleById(id: string): RoleMeta | undefined {
  return roles.find((r) => r.id === id);
}

export function isKnownRole(id: string): id is RoleId {
  return roles.some((r) => r.id === id);
}
