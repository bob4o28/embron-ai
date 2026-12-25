// The Backup and check screen: what the self-check sees, and the copies with a button to put one back.
export default async function (el, { lib: { h, fill, act, toast }, api }) {
  const checks = h('div', { class: 'lines' }), copies = h('div', { class: 'lines' }), said = h('div', { 'aria-live': 'polite', style: 'margin-bottom:18px', hidden: true }), state = h('b', {});
  const what = c => [['notes', 'note'], ['chats', 'chat'], ['schedules', 'reminder'], ['jobs', 'job']].filter(([k]) => c[k]).map(([k, n]) => `${c[k]} ${n}${c[k] === 1 ? '' : 's'}`).join(', ') || 'nothing in it';
  const WHY = { 'before-restore': 'made before you put one back', 'before-update': 'made before an update' };
  const day = t => new Date(t * 1000).toLocaleDateString([], { weekday: 'short', day: 'numeric', month: 'short' }) + ', ' + new Date(t * 1000).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
  let when;
  const back = (c, row) => fill(row, h('div', { class: 'grow' }, h('b', {}, `Go back to ${day(c.made)}?`),
    h('p', { class: 'soft' }, 'Notes, chats, reminders and settings become what they were then. What you have now is saved first, so you can undo this. Result files stay.'),
    h('div', { class: 'row' }, h('button', { class: 'btn main', onclick: act(async () => {
      const r = await api('restore', { name: c.name });
      state.textContent = 'Embron starts again now.'; said.hidden = false;
      fill(said, h('p', { class: 'warn' }, state, r.missed ? ` Reminders left out because their time has passed: ${r.missed}.` : '',
        r.segments.length ? ` Your own tools in this backup (${r.segments.join(', ')}) are put back on the laptop with: sudo python3 /opt/embron/backup.py restore` : ''));
      said.scrollIntoView({ block: 'center' }); fill(copies); when = c.made; again();
    }) }, 'Go back to this'), h('button', { class: 'btn', onclick: load }, 'Keep what I have'))));
  const again = (n = 0) => setTimeout(() => fetch('/api/health').then(r => { if (!r.ok) throw 0; return load(); }).then(() => { state.textContent = `Done. Embron is as it was on ${day(when)}.`; }).catch(() => n < 20 && el.isConnected && again(n + 1)), 3000);
  const load = async () => {
    const d = await api('now');
    fill(checks, d.checks.map(c => h('div', {}, h('div', { class: 'grow' }, h('b', {}, c.name), h('div', { class: 'soft' }, c.text)),
      h('span', { class: c.ok ? 'ok' : c.ok === false ? 'no' : 'soft' }, c.ok ? 'OK' : c.ok === false ? 'Check' : 'Unknown'))));
    fill(copies, d.copies.length ? d.copies.map(c => { const row = h('div', {}, h('div', { class: 'grow' }, h('b', {}, day(c.made)),
      h('div', { class: 'soft' }, [c.readable ? what(c.counts) : 'can\'t be read', c.laptop && c.pc ? 'laptop and PC' : c.pc ? 'only on the PC' : 'only on the laptop', WHY[c.why]].filter(Boolean).join(' · '))),
      c.readable && h('button', { class: 'btn quiet', disabled: !c.laptop && !d.awake, onclick: () => back(c, row) }, 'Go back')); return row; })
      : h('p', { class: 'empty' }, 'No backups yet. The first one is made tonight.'));
  };
  fill(el, said, h('section', {}, h('h2', {}, 'Self-check'), checks), h('div', { style: 'height:24px' }),
    h('section', {}, h('div', { class: 'head' }, h('h2', {}, 'Backups'), h('button', { class: 'btn', onclick: act(async () => { await api('make', {}); toast('Backup made'); await load(); }) }, 'Back up now')), copies,
      h('p', { class: 'soft', style: 'margin-top:10px' }, 'Finished parts and pictures are not in a backup, and neither are passwords and tokens.')));
  fill(checks, h('p', { class: 'empty' }, 'Checking.'));
  await load();
}
