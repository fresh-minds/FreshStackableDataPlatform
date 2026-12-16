// Track-metadata: koppelt rollen aan een korte trackomschrijving en aan de
// volgorde van de drie levels. Modules zelf staan als MDX in src/content/learn.

import type { RoleId } from './roles';

export type Level = 'foundation' | 'practitioner' | 'expert';

export interface LevelMeta {
  id: Level;
  title: string;
  blurb: string;
}

export const levels: LevelMeta[] = [
  { id: 'foundation',   title: 'Foundation',   blurb: 'Wat is dit platform en wat doet jouw rol erop?' },
  { id: 'practitioner', title: 'Practitioner', blurb: 'Hands-on: één concrete taak van begin tot eind.' },
  { id: 'expert',       title: 'Expert',       blurb: 'Eigen werk leveren — bouwen, reviewen, troubleshooten.' },
];

export interface TrackMeta {
  role: RoleId;
  oneLiner: string;
}

// Korte zin per rol — staat boven de track op /learn/<rol>/.
export const tracks: TrackMeta[] = [
  { role: 'data_steward',             oneLiner: 'Data-kwaliteit, lineage en classificaties bewaken.' },
  { role: 'data_engineer',            oneLiner: 'Pipelines bouwen van bron tot mart, met tests en lineage.' },
  { role: 'platform_admin',           oneLiner: 'Cluster, identity en operators beheren — incl. break-glass.' },
];

export function trackFor(role: RoleId): TrackMeta | undefined {
  return tracks.find((t) => t.role === role);
}

export function levelMeta(id: Level): LevelMeta {
  return levels.find((l) => l.id === id)!;
}

// Stabiele module-key die door content-frontmatter en localStorage wordt gebruikt.
export function moduleKey(role: RoleId, level: Level, order: number): string {
  return `${role}/${level}/${order}`;
}
