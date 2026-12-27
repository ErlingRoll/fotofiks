// Only loaded in the app's sandboxed preview. The parent owns project requests.
(() => {
  if (window.parent === window) return;
  const origin = new URL(document.URL).origin;
  const send = (type, data = {}) => parent.postMessage({ type, ...data }, origin);
  const fields = [];
  const history = [];
  const dirty = new Set();
  let editing = false;
  let pending = null;
  let last = null;
  let timer;
  let error = '';
  let finish = '';
  let saved = false;

  const styles = document.createElement('style');
  styles.textContent = `
    .album-count:not([hidden]) {
      display: inline-flex;
      align-items: center;
      gap: .55rem;
      cursor: pointer;
      font: 500 .9rem/1.4 system-ui, sans-serif;
      padding: .65rem .75rem;
      color: var(--ink, inherit);
    }
    .album-count input { width: 1.1rem; height: 1.1rem; margin: 0; accent-color: #7751ad; }
    .album-field {
      display: block;
      min-width: 0;
      width: 100%;
      resize: none;
      field-sizing: content;
      margin: 0;
      padding: .22em .32em;
      color: inherit;
      background: color-mix(in srgb, currentColor 3%, transparent);
      border: 1px dashed color-mix(in srgb, currentColor 40%, transparent);
      border-radius: 6px;
      font: inherit;
      letter-spacing: inherit;
      text-align: inherit;
      overflow-wrap: anywhere;
    }
    .album-field::placeholder { color: inherit; opacity: .72; font: 400 1rem/1.5 system-ui, sans-serif; letter-spacing: normal; }
    .album-field:hover { border-style: solid; }
    .album-field:focus { outline: 2px solid #9163dc; outline-offset: -2px; border-color: transparent; }
    .chapter:has(.album-field)::after { display: none; }
    .chapter span { flex-shrink: 0; }
    .chapter + .description[hidden] + .spread { margin-top: clamp(1.4rem, 3vw, 3rem); }
    figcaption h2[hidden] + p { margin-top: 0; }
    .album-field[aria-invalid=true] { outline: 2px solid #e46260; }
    figcaption:has(.album-field) p { margin-top: .55rem; font-size: 1rem; }
    .album-field:read-only { opacity: .85; }
    @media (max-width: 42rem) { .album-field { padding: .36em .28em; } }
  `;
  document.head.append(styles);

  function status() {
    send('album:status', { undo: history.length > 0, dirty: !!pending || dirty.size > 0, error, saved });
  }

  function save() {
    clearTimeout(timer);
    if (pending || error) return;
    if (!dirty.size) {
      status();
      if (finish) {
        const action = finish;
        finish = '';
        toggle(false);
        send('album:finished', { action });
      }
      return;
    }
    const field = dirty.values().next().value;
    const { input, key, itemId, previous } = field;
    if ((key === 'albumTitle' || key === 'chapter') && !input.value.trim()) {
      fail(field, 'Enter a title or heading, or choose Undo.');
      return;
    }
    pending = { field, value: input.value };
    status();
    send('album:save', { change: { field: key, itemId, previous, value: input.value } });
  }

  function fail(field, message) {
    const leaving = !!finish;
    finish = '';
    error = message;
    field.input.setAttribute('aria-invalid', 'true');
    for (const { input } of fields) {
      input.disabled = false;
      input.readOnly = false;
    }
    if (leaving) field.input.focus();
    status();
  }

  function changed(field) {
    error = '';
    field.input.removeAttribute('aria-invalid');
    // After a lost reply, even reverting to the old value needs confirmation.
    if (field.input.value !== field.previous || pending?.field === field || field.unconfirmed) dirty.add(field);
    else dirty.delete(field);
    status();
    clearTimeout(timer);
    timer = setTimeout(save, 500);
  }

  function undo() {
    if (finish || !history.length) return;
    const { field, value } = history.pop();
    last = null;
    field.draft = field.input.value = value;
    field.syncCount?.();
    field.input.focus();
    field.input.scrollIntoView({ block: 'nearest' });
    changed(field);
    save();
  }

  function add(host, key, label, limit, itemId = null, placeholder = label) {
    const input = document.createElement('textarea');
    input.className = 'album-field';
    input.rows = 1;
    input.placeholder = placeholder;
    input.setAttribute('aria-label', label);
    input.maxLength = limit;
    const number = host.querySelector('span');
    const value = number ? host.textContent.slice(number.textContent.length) : host.textContent;
    input.value = value;
    const field = { host, key, input, number, itemId, previous: value, draft: value };
    fields.push(field);
    const single = ['albumTitle', 'chapter', 'title'].includes(key);
    input.required = key === 'albumTitle' || key === 'chapter';
    input.onkeydown = event => {
      if (single && event.key === 'Enter' && !event.isComposing) {
        event.preventDefault();
        input.blur();
      }
    };
    input.oninput = () => {
      if (single) input.value = input.value.replace(/\n/g, ' ');
      if (field !== last) history.push({ field, value: field.draft });
      last = field;
      field.draft = input.value;
      changed(field);
    };
    input.onblur = () => {
      last = null;
      if (dirty.has(field)) save();
      else field.draft = input.value = field.previous;
    };
  }

  function addCount(summary) {
    const label = document.createElement('label');
    label.className = 'album-count';
    const input = document.createElement('input');
    input.type = 'checkbox';
    input.value = summary.hidden ? 'hidden' : 'shown';
    label.append(input, document.querySelector('figure video') ? 'Show item count' : 'Show photo count');
    summary.before(label);
    const field = {
      host: label, input, key: 'countDisplay', previous: input.value, draft: input.value,
      syncCount() {
        input.checked = input.value === 'shown';
        summary.hidden = !input.checked;
      },
    };
    fields.push(field);
    input.onchange = () => {
      history.push({ field, value: field.draft });
      last = null;
      field.draft = input.value = input.checked ? 'shown' : 'hidden';
      field.syncCount();
      changed(field);
      save();
    };
  }

  function buildFields() {
    const header = document.querySelector('header');
    const title = header.querySelector('h1');
    add(title, 'albumTitle', 'Album title', 120);
    const summary = header.querySelector('p');
    if (summary) addCount(summary);
    let intro = header.querySelector('.introduction');
    if (!intro) {
      intro = document.createElement('div');
      intro.className = 'introduction';
      (header.querySelector('p') || title).after(intro);
    }
    add(intro, 'introduction', 'Introduction', 2000, null, 'Add an introduction');
    document.querySelectorAll('.chapter').forEach((heading, i) => {
      let description = heading.nextElementSibling;
      if (!description.matches('.description')) {
        description = document.createElement('div');
        description.className = 'description';
        heading.after(description);
      }
      const id = description.nextElementSibling.querySelector('figure').dataset.fotofiksId;
      add(heading, 'chapter', 'Chapter ' + (i + 1) + ' heading', 120, id);
      add(description, 'description', 'Chapter ' + (i + 1) + ' description', 1000, id, 'Add a chapter description');
    });
    document.querySelectorAll('figure').forEach((figure, i) => {
      const caption = figure.querySelector('figcaption') || document.createElement('figcaption');
      const title = caption.querySelector('h2') || document.createElement('h2');
      const text = caption.querySelector('p') || document.createElement('p');
      caption.replaceChildren(title, text);
      figure.append(caption);
      const id = figure.dataset.fotofiksId;
      add(title, 'title', 'Title ' + (i + 1), 120, id, 'Add a title');
      add(text, 'caption', 'Caption ' + (i + 1), 1000, id, 'Add a caption');
    });
  }

  function toggle(active) {
    const anchor = document.elementFromPoint(innerWidth / 2, innerHeight / 2)?.closest('figure, .chapter, .spread, .album-cover');
    const top = anchor?.getBoundingClientRect().top;
    editing = active;
    if (!fields.length) buildFields();
    for (const field of fields) {
      const { host, input, number, previous } = field;
      input.readOnly = false;
      field.draft = input.value = previous;
      if (field.syncCount) {
        input.disabled = false;
        field.syncCount();
        host.hidden = !active;
        continue;
      }
      host.hidden = !active && !previous;
      host.replaceChildren(...(number ? [number] : []), active ? input : previous);
    }
    for (const caption of document.querySelectorAll('figcaption')) {
      caption.hidden = !active && !caption.textContent;
    }
    if (anchor && scrollY > 0) scrollBy(0, anchor.getBoundingClientRect().top - top);
    last = null;
    status();
  }

  addEventListener('keydown', event => {
    if (editing && event.key === 'Escape' && !event.isComposing && !document.querySelector('dialog[open]')) {
      event.preventDefault();
      requestFinish('close');
    }
  });

  function requestFinish(action) {
    finish = action;
    for (const { input } of fields) {
      if (input.type === 'checkbox') input.disabled = true;
      else input.readOnly = true;
    }
    error = '';
    save();
  }

  addEventListener('message', event => {
    if (event.source !== parent || event.origin !== origin) return;
    const message = event.data;
    if (message?.type === 'init') send('album:ready');
    if (message?.type === 'edit' && !editing) toggle(true);
    if (!editing) return;
    if (message.type === 'undo') undo();
    if (message.type === 'discard' && error && !pending) send('album:finished', { action: 'close' });
    if (message.type === 'retry' && !pending) {
      error = '';
      save();
    }
    if (message.type === 'done' || message.type === 'close') {
      requestFinish(message.type);
    }
    if (message.type === 'result' && pending) {
      const { field, value } = pending;
      pending = null;
      if (message.error) {
        field.unconfirmed = true;
        fail(field, message.error);
        return;
      }
      saved = true;
      field.unconfirmed = false;
      field.previous = message.value;
      field.input.removeAttribute('aria-invalid');
      if (field.input.value === value || field.input.value === message.value) {
        dirty.delete(field);
        if (document.activeElement !== field.input || finish) {
          field.draft = field.input.value = message.value;
        }
      }
      save();
    }
  });
  send('album:ready');
})();
