// The Reminders screen.
export default async function (el, { lib: { h, fill, act, toast }, api }) {
  const pad = n => String(n).padStart(2, '0'), d = new Date(Date.now() + 3600e3);
  const at = h('input', { type: 'datetime-local', id: 'r-at', value: `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:00` });
  const time = h('input', { type: 'time', id: 'r-time', value: '07:30' });
  const text = h('input', { type: 'text', id: 'r-text', required: true, placeholder: 'Call the sheet supplier' });
  const every = h('select', { id: 'r-every' }, [['once', 'Once'], ['day', 'Every day'], ['weekday', 'Every weekday'], ['weekend', 'At weekends'],
    ...['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday'].map(x => [x.toLowerCase(), 'Every ' + x])].map(([v, l]) => h('option', { value: v }, l)));
  const cmd = h('input', { type: 'checkbox', role: 'switch', id: 'r-cmd' });
  const once = h('div', { class: 'field' }, h('label', { for: 'r-at' }, 'When'), at), rep = h('div', { class: 'field', hidden: true }, h('label', { for: 'r-time' }, 'At'), time);
  const label = h('label', { for: 'r-text' }, 'Remind me to');
  every.onchange = () => { once.hidden = every.value !== 'once'; rep.hidden = !once.hidden; };
  cmd.onchange = () => { label.textContent = cmd.checked ? 'Message for Embron' : 'Remind me to'; text.placeholder = cmd.checked ? 'home' : 'Call the sheet supplier'; };
  const list = h('div', { class: 'lines' });
  const draw = rows => fill(list, rows.length ? rows.map(r => h('div', {}, h('div', { class: 'grow' }, h('b', {}, r.text),
    h('div', { class: 'soft' }, (r.kind === 'command' ? 'Embron does this ' : '') + r.when + (r.every === 'once' ? '' : `, every ${r.every[0].toUpperCase() + r.every.slice(1)}`.replace('Day', 'day').replace('Weekday', 'weekday').replace('Weekend', 'weekend')))),
    h('button', { class: 'btn quiet', onclick: act(async () => { draw(await api('items', { id: r.id }, 'DELETE')); toast('Removed'); }) }, 'Remove'))) : h('p', { class: 'empty' }, 'Nothing planned.'));
  fill(el, h('form', { class: 'form', onsubmit: act(async () => {
    draw(await api('items', { text: text.value, every: every.value, at: at.value, time: time.value, kind: cmd.checked ? 'command' : 'remind' }));
    text.value = ''; toast('Added');
  }) }, h('div', { class: 'field' }, label, text), h('div', { class: 'field' }, h('label', { for: 'r-every' }, 'How often'), every), once, rep,
    h('label', { class: 'field switch', for: 'r-cmd' }, cmd, h('span', {}, 'Embron does it, instead of reminding me')),
    h('div', { class: 'row' }, h('button', { class: 'btn main' }, 'Add'))), h('div', { style: 'height:22px' }), list);
  draw(await api('items'));
}
