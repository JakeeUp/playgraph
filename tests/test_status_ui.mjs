import test from 'node:test';
import assert from 'node:assert/strict';
import { STATUSES, statusLabel, indexStatuses, withStatus, manualShelf, selectShelf, statusCounts } from '../app/static/status.js';

const game = (id, kind = 'game') => ({ id, name: `Game ${id}`, content_kind: kind });
const row = (id, status, kind) => ({ game: game(id, kind), status, updated_at: '2026-11-15T00:00:00Z' });
const shelf = [{ game: game(1), playtime_minutes: 60 }, { game: game(2), playtime_minutes: 0 }, { game: game(3), playtime_minutes: 5 }];
const statuses = indexStatuses([row(1, 'completed'), row(3, 'playing'), row(9, 'want_to_play'), row(8, 'want_to_play', 'software')]);

test('labels cover the five statuses and nothing else', () => {
  assert.deepEqual(STATUSES.map(({ value }) => value), ['want_to_play', 'playing', 'completed', 'paused', 'dropped']);
  assert.equal(statusLabel('want_to_play'), 'Want to play');
  assert.equal(statusLabel('beaten'), '');
  assert.equal(statusLabel(undefined), '');
});

test('default shelf includes manually tracked games without inventing stats', () => {
  const entries = manualShelf(shelf, statuses);
  assert.deepEqual(entries.map(({ game }) => game.id), [1, 2, 3, 9]);
  assert.deepEqual(entries[3], { game: game(9), manual: true });
  assert.equal('source' in entries[3], false);
  assert.equal('playtime_minutes' in entries[3], false);
  assert.equal('achievements_total' in entries[3], false);
});

test('a status keeps matching games in order', () => {
  assert.deepEqual(selectShelf(shelf, statuses, { status: 'completed' }).map((e) => e.game.id), [1]);
  assert.deepEqual(selectShelf(shelf, statuses, { status: 'playing' }).map((e) => e.game.id), [3]);
  assert.deepEqual(selectShelf(shelf, statuses, { status: 'dropped' }), []);
});

test('"No status" keeps only games without one, with no extras', () => {
  assert.deepEqual(selectShelf(manualShelf(shelf, statuses), statuses, { status: 'none' }).map((e) => e.game.id), [2]);
});

test('manual shelves respect game/software separation', () => {
  assert.deepEqual(manualShelf([], statuses).map((e) => e.game.id), [1, 3, 9]);
  assert.deepEqual(manualShelf([], statuses, 'software').map((e) => e.game.id), [8]);
});

test('an owned game is never added twice', () => {
  const owned = indexStatuses([row(1, 'want_to_play')]);
  assert.deepEqual(manualShelf(shelf, owned), shelf);
});

test('other platform imports are not relabeled manual on the primary shelf', () => {
  const psn = [{ game: game(9), source: 'psn', playtime_minutes: null }];
  assert.deepEqual(manualShelf(shelf, statuses, 'game', psn), shelf);
  assert.deepEqual(selectShelf(psn, statuses, { status: 'want_to_play' }), psn);
  assert.deepEqual(selectShelf(psn, statuses, { status: 'completed' }), []);
});

test('manual played filters use status, not fabricated hours', () => {
  const tracked = indexStatuses(STATUSES.map(({ value }, index) => row(index + 10, value)));
  const entries = manualShelf([], tracked);
  assert.deepEqual(selectShelf(entries, tracked, { filter: 'played' }).map(({ game }) => game.id), [11, 12, 13, 14]);
  assert.deepEqual(selectShelf(entries, tracked, { filter: 'unplayed' }).map(({ game }) => game.id), [10]);
  assert.equal(selectShelf(entries, tracked, { filter: 'played', status: 'want_to_play' }).length, 0);
  assert.equal(selectShelf(entries, tracked, { filter: 'played', status: 'completed' }).length, 1);
});

test('manual tracking cannot replace imported playtime or duplicate an import', () => {
  const tracked = indexStatuses([row(2, 'completed')]);
  const entries = manualShelf(shelf, tracked);
  assert.deepEqual(entries, shelf);
  assert.deepEqual(selectShelf(entries, tracked, { filter: 'unplayed', status: 'completed' }), [shelf[1]]);
  assert.equal(selectShelf(entries, tracked, { filter: 'played', status: 'completed' }).length, 0);
});

test('query, genre, kind and status filters apply together to manual rows', () => {
  const tracked = indexStatuses([{ ...row(20, 'completed'), game: { ...game(20), name: 'Moon Harbor', genres: 'Adventure' } }, row(21, 'playing')]);
  const entries = manualShelf([], tracked);
  const options = { query: 'moon', genre: 'Adventure', kind: 'game', filter: 'played', status: 'completed' };
  assert.deepEqual(selectShelf(entries, tracked, options).map(({ game }) => game.id), [20]);
  assert.equal(selectShelf(entries, tracked, { ...options, genre: 'Racing' }).length, 0);
  assert.equal(selectShelf(entries, tracked, { ...options, kind: 'software' }).length, 0);
});

test('playtime sorting remains stable with manual rows lacking hours', () => {
  const entries = manualShelf(shelf, indexStatuses([{ ...row(20, 'completed'), game: { ...game(20), name: 'A manual game' } }]));
  assert.deepEqual(selectShelf(entries, statuses).map(({ game }) => game.id), [1, 3, 20, 2]);
});

test('clearing manual status removes the game without removing imported games', () => {
  const cleared = withStatus(statuses, 9, null);
  assert.deepEqual(manualShelf(shelf, cleared), shelf);
});

test('withStatus returns a new map and can clear', () => {
  const added = withStatus(statuses, 2, row(2, 'paused'));
  assert.notEqual(added, statuses);
  assert.equal(statuses.has(2), false);
  assert.equal(added.get(2).status, 'paused');
  assert.equal(withStatus(added, 2, null).has(2), false);
});

test('counts per status', () => {
  assert.deepEqual(statusCounts(statuses), { want_to_play: 2, playing: 1, completed: 1, paused: 0, dropped: 0 });
  assert.deepEqual(statusCounts(new Map()), { want_to_play: 0, playing: 0, completed: 0, paused: 0, dropped: 0 });
  assert.deepEqual(indexStatuses(null), new Map());
});
