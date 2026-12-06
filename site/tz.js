/* Київський час для всього сайту — незалежно від поясу на комп'ютері користувача.
   Підключається першим: усі toLocale*String() без timeZone показують Київ,
   а поля «дата/час» читаються й заповнюються за Києвом (helpers KYIV.*). */
(() => {
  const ZONE = "Europe/Kyiv";
  const P = Date.prototype;
  for (const fn of ["toLocaleString", "toLocaleDateString", "toLocaleTimeString"]) {
    const orig = P[fn];
    P[fn] = function (loc, opts) {
      return orig.call(this, loc, opts && opts.timeZone ? opts : { ...(opts || {}), timeZone: ZONE });
    };
  }
  const fmt = new Intl.DateTimeFormat("en-US", {
    timeZone: ZONE, hourCycle: "h23", year: "numeric", month: "2-digit", day: "2-digit",
    hour: "2-digit", minute: "2-digit", second: "2-digit", weekday: "short",
  });
  const DOW = { Sun: 0, Mon: 1, Tue: 2, Wed: 3, Thu: 4, Fri: 5, Sat: 6 };
  // Складові дати/часу за Києвом: {y, m (1–12), d, h, mi, s, dow (0 = неділя)}
  const parts = (t = Date.now()) => {
    const o = {};
    for (const p of fmt.formatToParts(new Date(t))) o[p.type] = p.value;
    return { y: +o.year, m: +o.month, d: +o.day, h: +o.hour % 24, mi: +o.minute, s: +o.second, dow: DOW[o.weekday] };
  };
  const pad = (n) => String(n).padStart(2, "0");
  // Зсув Києва від UTC у мс для моменту t
  const offset = (t) => { const p = parts(t); return Date.UTC(p.y, p.m - 1, p.d, p.h, p.mi, p.s) - Math.floor(t / 1000) * 1000; };
  window.KYIV = {
    ZONE, parts,
    // "YYYY-MM-DD" — київська дата (для <input type=date>)
    date: (t = Date.now()) => { const p = parts(t); return `${p.y}-${pad(p.m)}-${pad(p.d)}`; },
    // "YYYY-MM-DDTHH:mm" — київський час (для <input type=datetime-local>)
    input: (t = Date.now()) => { const p = parts(t); return `${p.y}-${pad(p.m)}-${pad(p.d)}T${pad(p.h)}:${pad(p.mi)}`; },
    // Рядок "YYYY-MM-DD[THH:mm[:ss[.mmm]]]", введений як київський час → мс (NaN, якщо не дата)
    parse: (s) => {
      const m = /^(\d{4})-(\d{2})-(\d{2})(?:[T ](\d{2}):(\d{2})(?::(\d{2})(?:\.(\d{1,3}))?)?)?$/.exec(String(s || "").trim());
      if (!m) return NaN;
      const wall = Date.UTC(+m[1], +m[2] - 1, +m[3], +(m[4] || 0), +(m[5] || 0), +(m[6] || 0), +((m[7] || "0").padEnd(3, "0")));
      let t = wall - offset(wall);
      t = wall - offset(t);  // уточнення біля переходу на літній/зимовий час
      return t;
    },
  };
})();
