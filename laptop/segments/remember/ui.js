// The Notes screen.
export default async function (el, { lib: { h, fill, form, act, toast, ago }, api }) {
  const list = h('div', { class: 'lines' });
  const draw = notes => fill(list, notes.length ? notes.map(n => {
    const row = h('div', {}, h('div', { class: 'grow' }, n.text, h('div', { class: 'soft' }, ago(n.created))),
      h('button', { class: 'btn quiet', onclick: () => fill(row, h('div', { class: 'grow' }, form({ label: 'Save', fields: [{ name: 'text', type: 'long', label: 'Note', default: n.text, required: true }] },
        async p => draw(await api('notes', { ...p, id: n.id })), { cancel: async () => draw(await api('notes')) }))) }, 'Edit'),
      h('button', { class: 'btn quiet', onclick: act(async () => { draw(await api('notes', { id: n.id }, 'DELETE')); toast('Note deleted'); }) }, 'Delete'));
    return row;
  }) : h('p', { class: 'empty' }, 'No notes yet. Save facts like “our press brake takes 3 mm minimum inner radius”.'));
  fill(el, form({ label: 'Save note', fields: [{ name: 'text', type: 'long', label: 'New note', required: true, rows: 2, placeholder: 'The lathe takes blanks up to 600 mm' }] },
    async p => { draw(await api('notes', p)); toast('Saved'); }), h('div', { style: 'height:22px' }), list);
  draw(await api('notes'));
}
