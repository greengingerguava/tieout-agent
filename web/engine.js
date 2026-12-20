/* Tie-out engine: a JavaScript port of the tieout Python package.
   Every dollar is computed here by code; nothing is guessed. */
(function (root) {
  'use strict';

  // ---------------------------------------------------------------- seeded random numbers
  function rng(seed) {
    let a = seed >>> 0;
    const next = () => {
      a = (a + 0x6D2B79F5) >>> 0;
      let t = a;
      t = Math.imul(t ^ (t >>> 15), t | 1);
      t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
      return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
    };
    let spare = null;
    const normal = () => {
      if (spare !== null) { const s = spare; spare = null; return s; }
      let u = 0; while (u === 0) u = next();
      const v = next(), r = Math.sqrt(-2 * Math.log(u));
      spare = r * Math.sin(2 * Math.PI * v);
      return r * Math.cos(2 * Math.PI * v);
    };
    const int = (lo, hi) => lo + Math.floor(next() * (hi - lo + 1)); // inclusive
    const shuffle = arr => { const a2 = arr.slice(); for (let i = a2.length - 1; i > 0; i--) { const j = Math.floor(next() * (i + 1)); [a2[i], a2[j]] = [a2[j], a2[i]]; } return a2; };
    return { next, normal, int, shuffle };
  }

  const r2 = x => Math.round(x * 100) / 100;
  const DAY0 = Date.UTC(2024, 0, 1);
  const dayOf = s => Math.round((Date.UTC(+s.slice(0, 4), +s.slice(5, 7) - 1, +s.slice(8, 10)) - DAY0) / 864e5);
  const dateOf = d => new Date(DAY0 + d * 864e5).toISOString().slice(0, 10);

  // ---------------------------------------------------------------- synthetic loan tape
  const STATES = ['CA', 'TX', 'FL', 'NY', 'IL', 'GA', 'OH', 'PA', 'NC', 'AZ', 'WA', 'NJ'];
  const SW = [.16, .13, .11, .08, .06, .07, .06, .06, .06, .06, .08, .07];

  function pick(cum, u) { let lo = 0, hi = cum.length - 1; while (lo < hi) { const m = (lo + hi) >> 1; if (cum[m] < u) lo = m + 1; else hi = m; } return lo; }
  function cumsum(w) { const c = new Float64Array(w.length); let s = 0; for (let i = 0; i < w.length; i++) { s += w[i]; c[i] = s; } for (let i = 0; i < w.length; i++) c[i] /= s; return c; }

  function makeTape(n = 3000, seed = 7) {
    const R = rng(seed);
    const nObl = Math.floor(n * 0.45);
    const w = new Float64Array(nObl);
    for (let i = 0; i < nObl; i++) w[i] = (Math.pow(1 - R.next(), -1 / 2.2) - 1) + 1;
    for (let i = 0; i < 6; i++) w[i] *= 55; // heavy obligors near the concentration caps
    const oc = cumsum(w), sc = cumsum(SW);
    const span = dayOf('2026-07-15');
    const t = {
      n, nObl,
      obl: new Int32Array(n), state: new Uint8Array(n), fico: new Int16Array(n), orig: new Int32Array(n),
      principal: new Float64Array(n), accrued: new Float64Array(n),
      dpdC: new Int16Array(n), dpdP: new Int16Array(n), modified: new Uint8Array(n),
      balP: new Float64Array(n), balPI: new Float64Array(n)
    };
    for (let i = 0; i < n; i++) {
      t.obl[i] = pick(oc, R.next());
      const p = r2(Math.exp(9.4 + 0.7 * R.normal()));
      t.principal[i] = p;
      t.accrued[i] = r2(p * R.next() * 0.02);
      const dc = R.next() < 0.82 ? 0 : R.int(1, 120);
      const sh = R.next() < 0.35 ? R.int(5, 39) : 0;
      t.dpdC[i] = dc; t.dpdP[i] = Math.max(0, dc - sh);
      t.fico[i] = Math.min(830, Math.max(520, Math.round(680 + 55 * R.normal())));
      t.state[i] = pick(sc, R.next());
      t.modified[i] = R.next() < 0.04 ? 1 : 0;
      t.orig[i] = R.int(0, span);
      t.balP[i] = r2(p); t.balPI[i] = r2(p + t.accrued[i]);
    }
    return t;
  }
  const loanId = i => 'L' + (100000 + i);
  const oblId = i => 'MER-' + String(i).padStart(4, '0');

  // ---------------------------------------------------------------- the agreement as code
  const LENDER = {
    dpd_field: 'dpd_contractual', dpd_max: 60, min_fico: 600, excluded_states: ['IL', 'NY'],
    exclude_modified: true, cutoff_date: '2026-06-30', balance_basis: 'principal',
    advance_rate: 0.85, conc_limit: 0.02, conc_base: 'eligible', rounding: 'floor'
  };

  const KNOBS = [
    { name: 'dpd_field', clause: '§1.01(a)', label: 'Days past due measured from', show: v => v === 'dpd_contractual' ? 'Contractual due date' : 'Paid-through date', alts: ['dpd_paid_through'] },
    { name: 'dpd_max', clause: '§1.01(a)', label: 'Delinquency cut-off', show: v => v + ' days', alts: [30, 90] },
    { name: 'min_fico', clause: '§1.01(b)', label: 'Minimum FICO', show: v => String(v), alts: [580, 620] },
    { name: 'excluded_states', clause: '§1.01(c)', label: 'Excluded states', show: v => v.length ? v.join(' and ') : 'None', alts: [['NY'], ['IL'], []] },
    { name: 'exclude_modified', clause: '§1.01(d)', label: 'Modified loans', show: v => v ? 'Excluded' : 'Kept eligible', alts: [false] },
    { name: 'cutoff_date', clause: '§1.01(e)', label: 'Origination cut-off', show: v => v === '2026-06-30' ? '30 June 2026' : '15 July 2026', alts: ['2026-07-15'] },
    { name: 'balance_basis', clause: '§1.02', label: 'Balance used', show: v => v === 'principal' ? 'Principal only' : 'Principal plus interest', alts: ['principal_plus_interest'] },
    { name: 'advance_rate', clause: '§2.01(a)', label: 'Advance rate', show: v => Math.round(v * 100) + '%', alts: [0.80, 0.90] },
    { name: 'conc_limit', clause: '§2.02, Amdt 1', label: 'Obligor concentration limit', show: v => (v * 100).toFixed(1) + '%', alts: [0.015, 0.025] },
    { name: 'conc_base', clause: '§2.02', label: 'Concentration measured against', show: v => v === 'eligible' ? 'Eligible pool' : 'Gross pool', alts: ['gross'] },
    { name: 'rounding', clause: '§2.03', label: 'Final rounding', show: v => ({ floor: 'Down to the dollar', round: 'Nearest dollar', cents: 'Kept cents' })[v], alts: ['round', 'cents'] }
  ];
  const KNOB = Object.fromEntries(KNOBS.map(k => [k.name, k]));

  function hypId(knob, v) {
    if (Array.isArray(v)) v = v.length ? v.join('+') : 'none';
    return knob + '=' + v;
  }
  const HYPS = [];
  KNOBS.forEach(k => k.alts.forEach(v => {
    const def = LENDER[k.name];
    HYPS.push({ knob: k.name, value: v, id: hypId(k.name, v), clause: k.clause,
      text: `${k.label}: ${k.show(v)} instead of ${k.show(def)}` });
  }));
  const HYP = Object.fromEntries(HYPS.map(h => [h.id, h]));

  function apply(hyps) { const p = Object.assign({}, LENDER); hyps.forEach(h => { p[h.knob] = h.value; }); return p; }

  const LINES = ['gross_balance', 'ineligible_balance', 'eligible_balance', 'excess_concentration', 'advance_rate', 'borrowing_base'];
  const LINE_LABEL = { gross_balance: 'Gross pool balance', ineligible_balance: 'Less ineligible', eligible_balance: 'Eligible pool balance', excess_concentration: 'Less excess concentration', advance_rate: 'Advance rate', borrowing_base: 'Borrowing base' };

  // drop: optional Uint8Array marking loans missing from the tape the borrower used
  function compute(t, p, keepRows, drop) {
    const bal = p.balance_basis === 'principal_plus_interest' ? t.balPI : t.balP;
    const dpd = p.dpd_field === 'dpd_paid_through' ? t.dpdP : t.dpdC;
    const ex = new Uint8Array(STATES.length); p.excluded_states.forEach(s => { ex[STATES.indexOf(s)] = 1; });
    const cut = dayOf(p.cutoff_date);
    const elig = new Uint8Array(t.n), reason = keepRows ? new Array(t.n) : null;
    const per = new Float64Array(t.nObl);
    let gross = 0, el = 0, ne = 0, nl = 0;
    for (let i = 0; i < t.n; i++) {
      if (drop && drop[i]) continue;
      nl++; gross += bal[i];
      let r = '';
      if (dpd[i] > p.dpd_max) r = '§1.01(a) delinquent';
      else if (t.fico[i] < p.min_fico) r = '§1.01(b) FICO';
      else if (ex[t.state[i]]) r = '§1.01(c) excluded state';
      else if (p.exclude_modified && t.modified[i]) r = '§1.01(d) modified';
      else if (t.orig[i] > cut) r = '§1.01(e) after cut-off';
      if (keepRows) reason[i] = r;
      if (!r) { elig[i] = 1; el += bal[i]; per[t.obl[i]] += bal[i]; ne++; }
    }
    gross = r2(gross); el = r2(el);
    const cap = p.conc_limit * (p.conc_base === 'eligible' ? el : gross);
    let excess = 0; for (let o = 0; o < t.nObl; o++) if (per[o] > cap) excess += per[o] - cap;
    excess = r2(excess);
    const raw = p.advance_rate * (el - excess);
    const bb = p.rounding === 'floor' ? Math.floor(raw + 1e-9) : p.rounding === 'round' ? Math.round(raw) : r2(raw);
    return { gross_balance: gross, ineligible_balance: r2(gross - el), eligible_balance: el, excess_concentration: excess,
      advance_rate: p.advance_rate, borrowing_base: bb, loans: nl, eligibleLoans: ne,
      elig: keepRows ? elig : null, reason, bal: keepRows ? bal : null, per: keepRows ? per : null, cap };
  }

  const same = (a, b) => LINES.every(k => Math.abs(a[k] - b[k]) < 0.005);
  const dist = (a, b) => LINES.reduce((s, k) => k === 'advance_rate' ? s : s + Math.abs(a[k] - b[k]), 0) + (Math.abs(a.advance_rate - b.advance_rate) > 1e-9 ? 1e12 : 0);

  // ---------------------------------------------------------------- disputes with an answer key
  function makeDispute(t, seed, nCauses, offMenu) {
    const R = rng(seed * 7919 + 13);
    const lender = compute(t, LENDER);
    const k = nCauses || [1, 1, 2, 2, 3][Math.floor(R.next() * 5)];
    for (let tries = 0; tries < 100; tries++) {
      const picks = [], used = new Set();
      for (const h of R.shuffle(HYPS)) {
        if (!used.has(h.knob)) { picks.push(h); used.add(h.knob); }
        if (picks.length === k) break;
      }
      let drop = null;
      if (offMenu) { drop = new Uint8Array(t.n); let c = 0; while (c < 8) { const i = Math.floor(R.next() * t.n); if (!drop[i]) { drop[i] = 1; c++; } } }
      const borrower = compute(t, apply(picks), false, drop);
      if (offMenu) return { seed, lender, borrower, truth: picks, offMenu: true, drop };
      const necessary = picks.every(h => !same(compute(t, apply(picks.filter(x => x !== h))), borrower));
      if (necessary && Math.abs(borrower.borrowing_base - lender.borrowing_base) >= 1)
        return { seed, lender, borrower, truth: picks, offMenu: false, drop: null };
    }
    throw new Error('could not build an identifiable dispute');
  }

  // A dispute the user builds by choosing what the borrower did.
  function customDispute(t, picks, offMenu, seed) {
    const lender = compute(t, LENDER);
    let drop = null;
    if (offMenu) { const R = rng(seed || 99); drop = new Uint8Array(t.n); let c = 0; while (c < 8) { const i = Math.floor(R.next() * t.n); if (!drop[i]) { drop[i] = 1; c++; } } }
    return { seed: null, lender, borrower: compute(t, apply(picks), false, drop), truth: picks, offMenu: !!offMenu, drop, custom: true };
  }

  // ---------------------------------------------------------------- proposer: rank hypotheses (never computes dollars)
  const ELIG = new Set(['dpd_field', 'dpd_max', 'min_fico', 'excluded_states', 'exclude_modified', 'cutoff_date']);
  function deltas(a, b) { const d = {}; LINES.forEach(k => { d[k] = r2(b[k] - a[k]); }); return d; }
  function heuristicRank(lender, borrower) {
    const d = deltas(lender, borrower);
    const score = h => {
      let s = 0;
      if (h.knob === 'balance_basis' && d.gross_balance) s += 3;
      if (ELIG.has(h.knob) && d.ineligible_balance) s += 2;
      if ((h.knob === 'conc_limit' || h.knob === 'conc_base') && d.excess_concentration) s += 2;
      if (h.knob === 'advance_rate' && d.advance_rate) s += Math.abs(h.value - borrower.advance_rate) < 1e-9 ? 5 : -5;
      if (h.knob === 'rounding') s += Math.abs(d.borrowing_base) < 1 ? 1 : -1;
      return s;
    };
    return HYPS.map((h, i) => ({ h, s: score(h), i })).sort((a, b) => b.s - a.s || a.i - b.i).map(x => x.h);
  }

  // ---------------------------------------------------------------- search: code decides what is true
  function combos(ranked, k) {
    const rank = new Map(ranked.map((h, i) => [h.id, i])), out = [];
    const rec = (start, cur, knobs) => {
      if (cur.length === k) { out.push(cur.slice()); return; }
      for (let i = start; i < ranked.length; i++) {
        const h = ranked[i]; if (knobs.has(h.knob)) continue;
        cur.push(h); knobs.add(h.knob); rec(i + 1, cur, knobs); cur.pop(); knobs.delete(h.knob);
      }
    };
    rec(0, [], new Set());
    return out.map((c, i) => ({ c, s: c.reduce((a, h) => a + rank.get(h.id), 0), i })).sort((a, b) => a.s - b.s || a.i - b.i).map(x => x.c);
  }

  function search(t, borrower, ranked, maxSize = 3, budget = 5000) {
    const t0 = performance.now();
    let runs = 0, first = null, best = [], bestD = Infinity, bestC = null;
    for (let k = 1; k <= maxSize; k++) {
      const found = [];
      for (const c of combos(ranked, k)) {
        if (runs >= budget) break;
        runs++;
        const cert = compute(t, apply(c));
        const d = dist(cert, borrower);
        if (d < bestD) { best = c; bestD = d; bestC = cert; }
        if (same(cert, borrower)) { found.push(c); first = first || runs; }
      }
      if (found.length) return { solutions: found, runs, first, ms: performance.now() - t0, closest: found[0], residual: null };
    }
    const base = compute(t, LENDER);
    if (dist(base, borrower) <= bestD) { best = []; bestC = base; }
    const residual = {}; LINES.forEach(k => { residual[k] = r2(borrower[k] - bestC[k]); });
    return { solutions: [], runs, first: null, ms: performance.now() - t0, closest: best, residual };
  }

  // Walk from the lender's number to the borrower's, one change at a time.
  function waterfall(t, sol) {
    const steps = [], applied = [];
    let prev = compute(t, LENDER, true);
    for (const h of sol) {
      applied.push(h);
      const cur = compute(t, apply(applied), true);
      let n = 0, fb = 0; const sample = [];
      for (let i = 0; i < t.n; i++) if (prev.elig[i] !== cur.elig[i]) {
        n++; fb += cur.bal[i];
        if (sample.length < 6) sample.push({ id: loanId(i), obligor: oblId(t.obl[i]), balance: cur.bal[i], now: cur.elig[i] ? 'eligible' : 'ineligible', why: cur.elig[i] ? prev.reason[i] : cur.reason[i] });
      }
      steps.push({ h, delta: r2(cur.borrowing_base - prev.borrowing_base), running: cur.borrowing_base, flipped: n, flippedBalance: r2(fb), sample,
        lineDelta: deltas(prev, cur) });
      prev = cur;
    }
    return steps;
  }

  const money = x => (x < 0 ? '−$' : '$') + Math.abs(x).toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 });

  function explain(lender, borrower, steps, others, residual) {
    const gap = r2(borrower.borrowing_base - lender.borrowing_base);
    if (residual) {
      const left = LINES.filter(k => Math.abs(residual[k]) >= 0.01).map(k => `${LINE_LABEL[k].toLowerCase()} ${money(residual[k])}`);
      const summary = `The ${money(gap)} gap is not fully explained by any convention in the agreement. ` +
        (steps.length ? `The closest fit (${steps.map(s => s.h.id).join(' + ')}) still leaves ` : 'Even the closest fit leaves ') +
        `${left.join(', ')} unexplained. That pattern usually means the borrower worked from a different loan list, such as a stale or edited tape. Ask for their loan-level file before signing.`;
      const email = `Hi team,\n\nOur June borrowing base recomputation does not match your certificate (${money(lender.borrowing_base)} vs ${money(borrower.borrowing_base)}), and we cannot reconcile it from the tape you sent. Could you share the loan-level file behind your certificate, including which loans you treated as eligible?\n\nThanks`;
      return { summary, email };
    }
    let summary = `The ${money(gap)} gap is fully explained by ${steps.length} convention difference${steps.length > 1 ? 's' : ''}, and every certificate line matches to the cent.`;
    if (others && others.length) summary += ` Warning: ${others.length} other combination${others.length > 1 ? 's' : ''} also match exactly (${others.join('; ')}), so ask the borrower which one they used.`;
    const email = `Hi team,\n\nWe recomputed the June borrowing base at ${money(lender.borrowing_base)} against your ${money(borrower.borrowing_base)}. We can reproduce your figure exactly if the following were applied:\n` +
      steps.map(s => `- ${s.h.text} (${s.h.clause}): ${money(s.delta)}`).join('\n') +
      `\n\nOur reading of the agreement as amended is that ${steps.map(s => s.h.clause).join(', ')} apply as written. Could you confirm, or send the calculation you used? Loan-level detail attached.\n\nThanks`;
    return { summary, email };
  }

  function runTieout(t, d, mode) {
    const t0 = performance.now();
    const ranked = mode === 'brute' ? HYPS.slice() : heuristicRank(d.lender, d.borrower);
    const res = search(t, d.borrower, ranked);
    const sol = res.solutions.length ? res.solutions[0] : res.closest;
    const steps = waterfall(t, sol);
    const others = res.solutions.slice(1).map(s => s.map(h => h.id).join(' + '));
    const ex = explain(d.lender, d.borrower, steps, others, res.solutions.length ? null : res.residual);
    return { mode, ranked, res, steps, others, ex, ms: performance.now() - t0 };
  }

  const sameSet = (a, b) => a.length === b.length && a.every(h => b.some(x => x.id === h.id));

  const api = { rng, makeTape, makeDispute, customDispute, compute, LENDER, KNOBS, KNOB, HYPS, HYP, LINES, LINE_LABEL, apply,
    heuristicRank, search, waterfall, explain, runTieout, same, sameSet, deltas, money, loanId, oblId, STATES, dateOf, r2 };
  if (typeof module !== 'undefined' && module.exports) module.exports = api; else root.Tieout = api;
})(typeof window !== 'undefined' ? window : globalThis);
