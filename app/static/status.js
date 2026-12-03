// Play statuses: want to play, playing, completed, paused, dropped. Set by
// hand on the game page and never changed by a sync. No DOM here, so the
// filtering is unit tested in node.
import { selectLibrary } from './library.js';

export const STATUSES = [
  { value: 'want_to_play', label: 'Want to play' },
  { value: 'playing', label: 'Playing' },
  { value: 'completed', label: 'Completed' },
  { value: 'paused', label: 'Paused' },
  { value: 'dropped', label: 'Dropped' },
];

const LABELS = new Map(STATUSES.map(({ value, label }) => [value, label]));
export const statusLabel = (value) => LABELS.get(value) || '';

/** GET /me/statuses rows as a Map of game id to row. */
export function indexStatuses(rows) {
  return new Map((rows || []).map((row) => [row.game.id, row]));
}

/** The map after one game's status changed. `row` null means cleared. Returns a new map. */
export function withStatus(statuses, gameId, row) {
  const next = new Map(statuses);
  if (row) next.set(gameId, row); else next.delete(gameId);
  return next;
}

// Manual tracking is not a store import and must not manufacture hours or proof.
export function manualShelf(entries, statuses, kind = 'game', otherImports = []) {
  const present = new Set([...entries, ...otherImports].map(({ game }) => game.id));
  return entries.concat([...statuses.values()]
    .filter(({ game }) => !present.has(game.id) && (game.content_kind || 'game') === kind)
    .map(({ game }) => ({ game, manual: true })));
}

export function selectShelf(entries, statuses, options = {}) {
  const { filter = 'all', status = '' } = options;
  const narrowed = entries.filter((entry) => {
    const tracked = statuses.get(entry.game.id)?.status;
    const played = entry.manual ? Boolean(tracked && tracked !== 'want_to_play') : entry.playtime_minutes > 0;
    const unplayed = entry.manual ? tracked === 'want_to_play' : entry.playtime_minutes === 0;
    return (!status || (status === 'none' ? !tracked : tracked === status))
      && (filter === 'all' || (filter === 'played' ? played : unplayed));
  });
  return selectLibrary(narrowed, { ...options, filter: 'all' });
}

/** How many games carry each status, for the filter menu. */
export function statusCounts(statuses) {
  const counts = Object.fromEntries(STATUSES.map(({ value }) => [value, 0]));
  for (const row of statuses.values()) if (row.status in counts) counts[row.status] += 1;
  return counts;
}
