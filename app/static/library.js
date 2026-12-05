export const genresFor = (game) => (game.genres || '').split(',').map((g) => g.trim()).filter(Boolean);
const hourFormat = new Intl.NumberFormat(undefined, { maximumFractionDigits: 1 });
const integerFormat = new Intl.NumberFormat();
export const hours = (minutes) => hourFormat.format(Math.max(0, minutes || 0) / 60);
export const integer = (value) => integerFormat.format(value || 0);
export const achievementPercent = (entry) => entry?.achievements_total > 0 && entry.achievements_unlocked != null
  ? Math.min(100, 100 * entry.achievements_unlocked / entry.achievements_total) : null;
export function selectLibrary(library, { query = '', filter = 'all', genre = '', sort = 'playtime', kind = 'all' } = {}) {
  const q = query.trim().toLocaleLowerCase();
  return library.filter((entry) => entry.game.name.toLocaleLowerCase().includes(q)
    && (kind === 'all' || (entry.game.content_kind || 'game') === kind)
    && (filter === 'all' || (filter === 'played' ? entry.playtime_minutes > 0 : entry.playtime_minutes === 0))
    && (!genre || genresFor(entry.game).includes(genre)))
    .sort((a, b) => {
      const delta = sort === 'playtime' ? (b.playtime_minutes ?? 0) - (a.playtime_minutes ?? 0)
        : sort === 'achievements' ? (achievementPercent(b) ?? -1) - (achievementPercent(a) ?? -1) : 0;
      return delta || a.game.name.localeCompare(b.game.name) || a.game.id - b.game.id;
    });
}
export function summarize(library) {
  return library.reduce((sum, entry) => ({ games: sum.games + 1, minutes: sum.minutes + (entry.playtime_minutes || 0),
    played: sum.played + Number(entry.playtime_minutes > 0), unlocked: sum.unlocked + (entry.achievements_unlocked || 0),
    achievementGames: sum.achievementGames + Number(entry.achievements_unlocked != null && entry.achievements_total > 0),
  }), { games: 0, minutes: 0, played: 0, unlocked: 0, achievementGames: 0 });
}
// Match /me/genres using the library already in memory. Full playtime counts
// toward every tag; software stays out of the game statistics.
export function genreBreakdown(library) {
  const totals = new Map();
  for (const entry of library) {
    if ((entry.game.content_kind || 'game') !== 'game') continue;
    for (const genre of genresFor(entry.game)) {
      if (!totals.has(genre)) totals.set(genre, { genre, total_minutes: 0, game_count: 0 });
      const bucket = totals.get(genre);
      bucket.total_minutes += entry.playtime_minutes || 0;
      bucket.game_count += 1;
    }
  }
  return [...totals.values()].sort((a, b) => b.total_minutes - a.total_minutes);
}
const STEAM_APPS = 'https://shared.fastly.steamstatic.com/store_item_assets/steam/apps';
/**
 * Steam store artwork for one app. The URL is built from the numeric app id
 * alone, so no server or user supplied URL ever reaches an img src, and the
 * one host it names is the one the page's CSP allows.
 * @param {number|string} appid
 * @param {'library_600x900.jpg'|'header.jpg'|'library_hero.jpg'} file
 * @returns {string}
 */
export const steamArt = (appid, file) => `${STEAM_APPS}/${Number(appid)}/${file}`;

// PlayStation ---------------------------------------------------------------
// Library entries carry a source. Steam and PlayStation numbers are never
// added together: each source has its own shelf, totals and labels.
export const TROPHY_GRADES = ['platinum', 'gold', 'silver', 'bronze'];
export const isPlayStationGame = (game) => game?.steam_appid == null && game?.catalog_source !== 'igdb';
// Sony's own image for a PlayStation game: the last resort before a title
// placeholder. Only hosts the /app CSP allows are used.
const SONY_IMAGE_HOSTS = new Set(['image.api.playstation.com', 'psnobj.prod.dl.playstation.net']);
export function sonyArt(game) {
  try {
    const url = new URL(game?.header_image_url || '');
    return url.protocol === 'https:' && SONY_IMAGE_HOSTS.has(url.hostname) ? url.href : null;
  } catch { return null; }
}
/**
 * Art for a game without Steam art: { cover, hero, soft }. IGDB cover and
 * artwork first, then Sony's image. soft means the hero is a small or
 * portrait image stretched wide, so it should be shown blurred.
 */
export function storeArt(game) {
  const cover = game?.cover_url || sonyArt(game);
  if (game?.hero_url) return { cover, hero: game.hero_url, soft: false };
  return { cover, hero: cover, soft: true };
}
export function splitBySource(library) {
  const steam = []; const psn = [];
  for (const entry of library) (entry.source === 'psn' ? psn : steam).push(entry);
  return { steam, psn };
}
/** "12.5 h", or a plain note when PlayStation did not share the hours. */
export const playtimeLabel = (entry) => entry?.playtime_minutes == null ? 'Hours not shared' : `${hours(entry.playtime_minutes)} h`;
/** Trophy counts across a PlayStation shelf, plus how many hours were shared. */
export function playStationSummary(entries) {
  const sum = { games: 0, minutes: 0, withHours: 0, earned: 0, total: 0, platinum: 0, gold: 0, silver: 0, bronze: 0 };
  for (const entry of entries) {
    sum.games += 1;
    if (entry.playtime_minutes != null) { sum.minutes += entry.playtime_minutes; sum.withHours += 1; }
    for (const grade of TROPHY_GRADES) {
      const earned = entry.trophies?.earned?.[grade] || 0;
      sum[grade] += earned; sum.earned += earned; sum.total += entry.trophies?.total?.[grade] || 0;
    }
  }
  return sum;
}
/**
 * How a review's verified numbers read, labelled by the store they came from.
 * Reviews written before sources were recorded came from Steam.
 * @returns {{badge: string, text: string} | null} null when nothing was verified
 */
export function reviewVerification(review) {
  const minutes = review?.verified_playtime_minutes; const pct = review?.verified_achievement_pct;
  if (minutes == null && pct == null) return null;
  const psn = review.verified_source === 'psn';
  const parts = [];
  if (minutes != null) parts.push(`${hours(minutes)} h verified`);
  if (pct != null) parts.push(`${Math.round(pct)}% ${psn ? 'trophies' : 'achievements'}`);
  return { badge: psn ? 'PlayStation' : 'PC', text: parts.join(' · ') };
}

/**
 * The receipt line under a review, read like one: "312 h on PC, verified at
 * posting, Mar 4". Every value is the one frozen when the review was
 * published; the date is the original posting date. Null for a written
 * review with no verified play data, which never gets a made-up receipt.
 */
export function reviewReceipt(review, now = new Date()) {
  const minutes = review?.verified_playtime_minutes; const pct = review?.verified_achievement_pct;
  if (minutes == null && pct == null) return null;
  const psn = review.verified_source === 'psn'; const platform = psn ? 'PlayStation' : 'PC';
  const parts = [];
  if (minutes != null) parts.push(`${hours(minutes)} h on ${platform}`);
  if (pct != null) parts.push(`${Math.round(pct)}% ${psn ? 'trophies' : 'achievements'}${minutes == null ? ` on ${platform}` : ''}`);
  parts.push('verified at posting');
  const posted = postingDate(review.created_at, now); if (posted) parts.push(posted);
  return parts.join(', ');
}
/** "Mar 4" this year, "Mar 4, 2025" before it; '' when the date is missing or unreadable. */
export function postingDate(value, now = new Date()) {
  if (!value) return '';
  const date = new Date(/[zZ]|[+-]\d\d:\d\d$/.test(value) ? value : `${value}Z`);
  if (Number.isNaN(date.valueOf())) return '';
  const options = { month: 'short', day: 'numeric' };
  if (date.getFullYear() !== now.getFullYear()) options.year = 'numeric';
  return date.toLocaleDateString('en-US', options);
}

/**
 * Where one reviewer's verified hours sit among everyone who reviewed the
 * same game: the bar length (share of the longest verified playtime) and a
 * short label against the median. Null when there is nothing to compare,
 * that is without hours or with fewer than two verified reviewers.
 * @param {number|null} minutes this reviewer's verified minutes
 * @param {Array<number|null>} all verified minutes of the game's reviewers
 * @returns {{fraction: number, label: string}|null}
 */
export function hoursContext(minutes, all) {
  const verified = all.filter((value) => Number.isFinite(value) && value > 0).sort((a, b) => a - b);
  if (!(minutes > 0) || verified.length < 2) return null;
  const longest = verified[verified.length - 1];
  const middle = verified.length >> 1;
  const median = verified.length % 2 ? verified[middle] : (verified[middle - 1] + verified[middle]) / 2;
  const fraction = Math.min(1, minutes / longest);
  const ratio = minutes / median;
  const tied = verified.filter((value) => value === longest).length > 1;
  const label = minutes >= longest ? `${tied ? 'Tied for most' : 'Most'} hours of ${verified.length} verified reviewers`
    : ratio >= 1.5 ? `${hourFormat.format(Math.round(ratio * 10) / 10)}× the median`
    : ratio > 0.67 ? 'About the median' : 'Under the median';
  return { fraction, label };
}

/** `1 comment`, `2 comments`: the word follows the count. */
export const plural = (count, word, many = `${word}s`) => (count === 1 ? word : many);

/** `3 / 10`: how many of how many, each with thousands separators. */
export const countPair = (earned, total) => `${integer(earned)} / ${integer(total)}`;
