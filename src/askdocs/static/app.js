'use strict';
const $ = (id) => document.getElementById(id);
const MAX_BYTES = 25 * 1024 * 1024;
let count = 0;

// Document text only ever reaches the page through textContent.
function el(tag, props = {}, ...children) {
  const node = Object.assign(document.createElement(tag), props);
  node.append(...children);
  return node;
}

async function api(url, options) {
  let response;
  try {
    response = await fetch(url, options);
  } catch {
    throw new Error('Cannot reach askdocs. Is "askdocs serve" still running?');
  }
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(data.error || `Request failed (${response.status}).`);
  return data;
}

// quiet: announced to screen readers only, when the page already shows the same words.
function say(id, message, isError = false, quiet = false) {
  $(id).classList.toggle('visually-hidden', quiet);
  $(id).textContent = message;
  $(id).classList.toggle('error', isError);
}

const blank = (title, text) => el('div', { className: 'blank' }, el('h3', { textContent: title }), el('p', { textContent: text }));

function idle() {
  $('results').replaceChildren(count
    ? blank('Ready when you are', 'Ask with the words your documents are likely to use.')
    : blank('The shelf is empty', 'Add a document to start asking.'));
}

async function refresh() {
  const docs = await api('/api/documents');
  count = docs.length;
  $('documents').replaceChildren(...docs.map((doc) => {
    const remove = el('button', { type: 'button', textContent: 'Remove', ariaLabel: `Remove ${doc.name}` });
    remove.addEventListener('click', async () => {
      if (!confirm(`Remove ${doc.name} from askdocs? Your original file is not touched.`)) return;
      try {
        await api(`/api/documents/${doc.id}`, { method: 'DELETE' });
        say('upload-status', `Removed ${doc.name}.`);
        say('status', '');
        await refresh();
        idle();
        $('files').focus();
      } catch (error) {
        say('upload-status', error.message, true);
      }
    });
    const missing = doc.empty_pages ? `, ${doc.empty_pages} without text` : '';
    return el('li', {}, el('div', {},
      el('a', { href: `/doc/${doc.id}`, target: '_blank', textContent: doc.name }),
      el('small', { textContent: `${doc.pages} ${doc.pages === 1 ? 'page' : 'pages'}${missing}` })), remove);
  }));
}

async function upload(files) {
  if (!files.length) return;
  const done = [];
  const failed = [];
  for (const file of files) {
    say('upload-status', `Reading ${file.name}…`);
    try {
      if (file.size > MAX_BYTES) throw new Error(`${file.name}: larger than the 25 MB limit.`);
      const result = await api('/api/documents', {
        method: 'POST', body: file, headers: { 'X-Filename': encodeURIComponent(file.name) },
      });
      done.push(`${result.state} ${result.name}`);
    } catch (error) {
      failed.push(error.message);
    }
  }
  say('upload-status', [...failed, done.length ? `Done: ${done.join(', ')}.` : ''].join(' ').trim(), failed.length > 0);
  $('files').value = '';
  await refresh();
  say('status', '');
  idle();
}

function result(hit) {
  const quote = el('blockquote', {}, ...hit.sentences.flatMap((s) => [s.hit ? el('mark', { textContent: s.text }) : s.text, ' ']));
  const pdf = hit.name.toLowerCase().endsWith('.pdf');
  return el('article', {}, quote, el('div', { className: 'cite' },
    el('span', { className: 'page', textContent: `p. ${hit.page}` }),
    el('span', { textContent: hit.name }),
    el('a', {
      href: `/doc/${hit.doc_id}${pdf ? `#page=${hit.page}` : ''}`, target: '_blank',
      textContent: pdf ? 'Open this page' : 'Open the file',
      ariaLabel: pdf ? `Open page ${hit.page} of ${hit.name}` : `Open ${hit.name}`,
    })));
}

$('ask').addEventListener('submit', async (event) => {
  event.preventDefault();
  const question = $('question').value.trim();
  if (!question) return;
  if (!count) return say('status', 'Add a document first.', true);
  $('go').disabled = true;
  $('results').replaceChildren();
  say('status', 'Searching…');
  try {
    const hits = await api('/api/ask', { method: 'POST', body: JSON.stringify({ question }) });
    say('status', hits.length ? `${hits.length} ${hits.length === 1 ? 'passage' : 'passages'}, best match first.` : 'Not found in these documents.', false, !hits.length);
    $('results').replaceChildren(...(hits.length ? hits.map(result)
      : [blank('Not found in these documents', 'No passage contains enough of your question. Try the words the document would use.')]));
  } catch (error) {
    say('status', error.message, true);
  } finally {
    $('go').disabled = false;
  }
});

$('files').addEventListener('change', (event) => upload([...event.target.files]));
for (const type of ['dragover', 'drop']) {
  // Without this a file dropped beside the target would replace the page.
  window.addEventListener(type, (event) => event.preventDefault());
}
$('drop').addEventListener('dragover', () => $('drop').classList.add('over'));
$('drop').addEventListener('dragleave', () => $('drop').classList.remove('over'));
$('drop').addEventListener('drop', (event) => {
  $('drop').classList.remove('over');
  upload([...event.dataTransfer.files]);
});

refresh().then(idle).catch((error) => say('status', error.message, true));
