// SEED DATA: open index.html?seed to try the page without the Raspberry Pi.
// Every /api/... request is answered here in the browser with made-up data:
// a night from today (for the Day tab) and a year of past nights (Week/Month/Year).
(() => {
  localStorage.setItem('token', 'seed');
  let hours = 8;

  // Same "random" numbers every time, so the charts don't change on refresh
  function rng(seed) {
    let x = seed % 2147483647 || 1;
    return () => (x = (x * 16807) % 2147483647) / 2147483647;
  }

  // One night as events, oldest first: PHONE_ON, pickups (PHONE_OFF/PHONE_BACK), DONE or RESET.
  // Like the micro:bit: the timer pauses while the phone is picked up, so DONE comes after
  // goalMs of phone-down time. A pickup longer than 30 s resets (gave up).
  function night(start, goalMs, pickups, done, rand) {
    const events = [];
    let real = +start; // clock time
    const add = (message) => events.push({ time: new Date(real), message });
    add('PHONE_ON');
    let down = 0; // phone-down time so far
    // gave up: somewhere between 10 % and 95 % of the goal
    const span = done ? goalMs : goalMs * (0.1 + rand() * 0.85);
    const gap = span / (done ? pickups + 1 : pickups);
    for (let i = 0; i < pickups; i++) {
      const last = !done && i === pickups - 1;
      const next = last ? span : Math.min(down + gap * (0.6 + rand() * 0.6), span * 0.95);
      real += next - down;
      down = next;
      add('PHONE_OFF');
      if (last) {
        real += 30000; // away too long
        add('RESET');
        return events;
      }
      real += 5000 + rand() * 20000; // back within 30 s
      add('PHONE_BACK');
    }
    real += goalMs - down;
    add('DONE');
    return events;
  }

  const now = new Date();
  const midnight = new Date(now.getFullYear(), now.getMonth(), now.getDate());

  // Today (Day tab): a full night that ended a couple of minutes ago (shorter if it's
  // early, so it still started after midnight)
  const todayGoal = Math.max(60000, Math.min(hours * 3600000, now - midnight - 10 * 60000));
  const today = night(new Date(0), todayGoal, 2, true, rng(42));
  const shift = now - 2 * 60000 - today[today.length - 1].time;
  today.forEach((e) => (e.time = new Date(+e.time + shift)));

  // The past year (Week/Month/Year tabs)
  const history = [];
  for (let d = 1; d <= 365; d++) {
    const rand = rng(+midnight / 86400000 - d);
    if (rand() < 0.12) continue; // no night logged
    const bedtime = new Date(midnight.getFullYear(), midnight.getMonth(), midnight.getDate() - d, 22, Math.floor(rand() * 120));
    const pickups = Math.floor(rand() * rand() * 6);
    // better some months than others (about 50-75 %), and harder on Friday/Saturday nights
    const weekend = bedtime.getDay() === 5 || bedtime.getDay() === 6;
    const done = rand() < 0.63 + 0.12 * Math.sin(bedtime.getMonth() * 1.3) - (weekend ? 0.2 : 0);
    history.push(...night(bedtime, hours * 3600000, Math.max(pickups, done ? 0 : 1), done, rand));
  }

  // The API answers newest first, with the time as text
  const newestFirst = (list) =>
    list.map((e) => ({ time: e.time.toISOString(), message: e.message })).sort((a, b) => (a.time < b.time ? 1 : -1));

  const json = (data, status = 200) =>
    new Response(JSON.stringify(data), { status, headers: { 'Content-Type': 'application/json' } });

  const realFetch = window.fetch;
  window.fetch = async (url, options = {}) => {
    const path = new URL(url, location.href).pathname;
    if (path.endsWith('/api/me')) return json({ username: 'Seed' });
    if (path.endsWith('/api/events')) return json(newestFirst(today));
    if (path.endsWith('/api/demo-history')) return json(newestFirst(history));
    if (path.endsWith('/api/history')) {
      const since = Date.now() - 7 * 86400000;
      return json(newestFirst([...today, ...history].filter((e) => +e.time >= since)));
    }
    if (path.endsWith('/api/logout')) return json({ ok: true });
    if (path.endsWith('/api/settings')) {
      if (options.method === 'POST') hours = JSON.parse(options.body).hours;
      return json({ hours });
    }
    return realFetch(url, options);
  };
})();
