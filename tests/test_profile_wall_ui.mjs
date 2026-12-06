import test from 'node:test';
import assert from 'node:assert/strict';
import { profileWallGames } from '../app/static/profile.js';

test('profile walls use only visible favorites and status shelves, not the viewer library', () => {
  const favorite = { id: 1, name: 'Favorite' };
  const playing = { id: 2, name: 'Playing' };
  const completed = { id: 3, name: 'Completed' };
  const wanted = { id: 4, name: 'Wanted' };
  assert.deepEqual(profileWallGames({ favorites: [favorite], room: { playing: [favorite, playing], completed: [completed], want_to_play: [wanted] }, library: [{ id: 99 }] }),
    [favorite, playing, completed, wanted]);
  assert.deepEqual(profileWallGames({ limited: true, favorites: [favorite], room: { playing: [playing] } }), []);
  assert.deepEqual(profileWallGames({}), []);
});

test('profile walls are capped at the existing 27-cover pool size', () => {
  const games = Array.from({ length: 30 }, (_, id) => ({ id, name: `Game ${id}` }));
  assert.deepEqual(profileWallGames({ favorites: games }), games.slice(0, 27));
});
