// Edit one source block from the current rendered Markdown document.
const base = new URL('..', import.meta.url).href.replace(/\/$/, '');
const doc = document.querySelector('.av-doc');
const section = document.createElement('section');
const open = document.createElement('button');
const status = document.createElement('p');
open.type = 'button';
open.textContent = 'Edit document';
status.setAttribute('role', 'status');
section.append(open, status);
doc.before(section);

function blocks(html) {
  const holder = document.createElement('div');
  holder.innerHTML = html;
  const selector = 'h1[data-sourcepos],h2[data-sourcepos],h3[data-sourcepos],h4[data-sourcepos],h5[data-sourcepos],h6[data-sourcepos],p[data-sourcepos],pre[data-sourcepos],li[data-sourcepos],blockquote[data-sourcepos],table[data-sourcepos]';
  return [...holder.querySelectorAll(selector)].filter(node => !node.parentElement.closest(selector));
}

function choices(html) {
  return blocks(html).map(node => {
    const match = /^(\d+):\d+-(\d+):(\d+)$/.exec(node.dataset.sourcepos || '');
    if (!match) return null;
    const first = Number(match[1]);
    const last = Number(match[2]) - (match[3] === '0' ? 1 : 0);
    if (last < first) return null;
    return {lines: `${first}-${last}`, first, last, label: node.textContent.trim().slice(0, 100)};
  }).filter(Boolean);
}

open.addEventListener('click', async () => {
  open.disabled = true;
  status.textContent = 'Reading document…';
  try {
    const response = await fetch(`${base}/source`);
    if (!response.ok) throw new Error(await response.text());
    const source = await response.json();
    if (!source.editable || typeof source.text !== 'string') throw new Error(source.why || 'Document is unavailable');
    const holder = document.createElement('div');
    holder.innerHTML = source.html;
    if (holder.innerHTML !== doc.innerHTML) throw new Error('The document changed. Reload it before editing.');
    let options = choices(source.html);
    if (!options.length) throw new Error('No editable blocks were found.');
    const form = document.createElement('form');
    const label = document.createElement('label');
    const select = document.createElement('select');
    const fieldLabel = document.createElement('label');
    const field = document.createElement('textarea');
    const save = document.createElement('button');
    const close = document.createElement('button');
    select.name = 'block';
    label.textContent = 'Block ';
    for (const option of options) {
      const item = document.createElement('option');
      item.value = option.lines;
      item.textContent = `${option.lines}: ${option.label}`;
      select.append(item);
    }
    field.name = 'block_text';
    fieldLabel.textContent = 'Markdown ';
    fieldLabel.append(field);
    label.append(select);
    save.type = 'submit';
    save.textContent = 'Save block';
    close.type = 'button';
    close.textContent = 'Close editor';
    form.append(label, fieldLabel, save, close);
    section.append(form);
    let lines = source.text.split('\n');
    let recovery = null;
    let was = '';
    function choose() {
      const block = options.find(item => item.lines === select.value);
      was = lines.slice(block.first - 1, block.last).join('\n');
      field.value = was;
    }
    select.addEventListener('change', () => {
      recovery?.remove();
      recovery = null;
      choose();
    });
    close.addEventListener('click', () => { form.remove(); open.disabled = false; status.textContent = ''; open.focus(); });
    form.addEventListener('submit', async event => {
      event.preventDefault();
      save.disabled = true;
      try {
        const result = await fetch(`${base}/save`, {method: 'POST', headers: {'Content-Type': 'application/json'},
          body: JSON.stringify({lines: select.value, was, text: field.value, rev: source.rev})});
        if (!result.ok) throw new Error(await result.text());
        const answer = await result.json();
        if (!answer.ok) throw Object.assign(new Error(answer.said), {changed: answer.changed});
        form.remove();
        open.disabled = false;
        status.textContent = 'Saved';
        open.focus();
      } catch (error) {
        status.textContent = `Not saved: ${error.message}`;
        if (error.changed && !recovery) {
          recovery = document.createElement('div');
          const review = document.createElement('button');
          review.type = 'button';
          review.textContent = 'Review latest';
          recovery.append(review);
          form.append(recovery);
          review.addEventListener('click', async () => {
            review.disabled = true;
            try {
              const response = await fetch(`${base}/source`);
              if (!response.ok) throw new Error(await response.text());
              const latest = await response.json();
              if (!latest.editable || typeof latest.text !== 'string') throw new Error(latest.why || 'Document is unavailable');
              const available = choices(latest.html);
              if (!available.length) throw new Error('No editable blocks were found.');
              const latestLines = latest.text.split('\n');
              const label = document.createElement('label');
              const pick = document.createElement('select');
              pick.name = 'latest_block';
              const text = document.createElement('pre');
              const accept = document.createElement('button');
              label.textContent = 'Latest block ';
              for (const block of available) {
                const option = document.createElement('option');
                option.value = block.lines;
                option.textContent = `${block.lines}: ${block.label}`;
                pick.append(option);
              }
              if (available.some(block => block.lines === select.value)) pick.value = select.value;
              const show = () => {
                const block = available.find(item => item.lines === pick.value);
                text.textContent = latestLines.slice(block.first - 1, block.last).join('\n');
              };
              pick.addEventListener('change', show);
              label.append(pick);
              accept.type = 'button';
              accept.textContent = 'Use latest as base';
              accept.addEventListener('click', () => {
                const block = available.find(item => item.lines === pick.value);
                const draft = field.value;
                source.rev = latest.rev;
                lines = latestLines;
                options = available;
                select.replaceChildren(...[...pick.options].map(option => option.cloneNode(true)));
                select.value = block.lines;
                was = lines.slice(block.first - 1, block.last).join('\n');
                field.value = draft;
                recovery.remove();
                recovery = null;
                status.textContent = 'Review your draft, then save.';
                field.focus();
              });
              recovery.replaceChildren(label, text, accept);
              show();
              pick.focus();
            } catch (error) { status.textContent = `Cannot read latest: ${error.message}`; review.disabled = false; }
          });
        }
      }
      finally { save.disabled = false; }
    });
    choose();
    status.textContent = '';
    select.focus();
  } catch (error) {
    status.textContent = error.message;
    open.disabled = false;
  }
});
