// The Home lab screen: refreshes while it is open.
export default async function (el, { lib: { h, fill }, api }) {
  const pc = x => x == null ? null : Math.round(x * 100) + '%';
  const box = (title, facts) => h('section', {}, h('h2', {}, title), h('dl', { class: 'facts' }, facts.filter(f => f[1] != null).map(([k, v, cls]) => h('div', {}, h('dt', {}, k), h('dd', { class: cls || '' }, v)))));
  const draw = s => {
    const l = s.laptop, b = l.battery, d = s.desktop;
    fill(el, box('Laptop', [['Power', l.mains == null ? null : l.mains ? 'Mains' : 'On battery', l.mains === false ? 'no' : ''],
      ['Battery', b && `${b.capacity}%` + (b.temp_c != null ? `, ${Math.round(b.temp_c)} °C` : '')], ['Processor', l.cpu_c && Math.round(l.cpu_c) + ' °C'],
      ['Load', pc(l.load / l.cores)], ['Memory used', pc(l.memory)], ['Disk used', `${pc(l.disk)}, ${Math.round(l.disk_free_gb)} GB free`], ['Running for', l.up_days < 1 ? Math.round(l.up_days * 24) + ' hours' : Math.round(l.up_days) + ' days']]),
      h('div', { style: 'height:24px' }),
      d ? box('AI desktop', [['State', d.busy ? 'Working' : 'Awake'], ['LM Studio', d.lmstudio ? 'Answers' : 'No answer', d.lmstudio ? '' : 'no'], ['Graphics memory free', d.vram_free_mb != null ? (d.vram_free_mb / 1024).toFixed(1) + ' GB' : null],
        ['Last used by hand', d.idle_s != null ? (d.idle_s < 90 ? 'Now' : Math.round(d.idle_s / 60) + ' min ago') : null]]) : box('AI desktop', [['State', 'Asleep or off']]),
      h('div', { style: 'height:24px' }),
      h('section', {}, h('h2', {}, 'Services'), h('div', { class: 'lines' }, s.services.length ? s.services.map(([n, up]) => h('div', {}, h('span', { class: 'grow' }, n), h('span', { class: up ? 'ok' : 'no' }, up ? 'Up' : 'Down'))) : h('p', { class: 'empty' }, 'Add services to check in Settings.'))));
  };
  fill(el, h('p', { class: 'soft' }, 'Checking the laptop, the desktop and your services.'));
  draw(await api('now'));
  const t = setInterval(async () => { if (!el.isConnected) return clearInterval(t); if (!document.hidden) api('now').then(draw).catch(() => {}); }, 15000);
}
