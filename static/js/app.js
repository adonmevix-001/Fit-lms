// Small helpers shared by every page.
document.addEventListener('click', (e) => {
  // close the mobile menu when tapping outside the sidebar
  if (document.body.classList.contains('nav-open') && !e.target.closest('#sidebar') && !e.target.closest('.menu-btn')) {
    document.body.classList.remove('nav-open');
  }
  // "mark all" buttons on attendance sheets: <button data-mark-all="Present">
  const all = e.target.closest('[data-mark-all]');
  if (all) {
    const value = all.dataset.markAll;
    all.closest('form').querySelectorAll(`input[type=radio][value="${value}"]`).forEach(r => { r.checked = true; });
  }
  // photo lightbox
  const ph = e.target.closest('[data-lightbox]');
  if (ph) openLightbox(ph);
});

// Auto-hide success messages after a few seconds
setTimeout(() => {
  document.querySelectorAll('.flash-success').forEach(f => { f.style.transition = 'opacity .4s'; f.style.opacity = '0'; setTimeout(() => f.remove(), 400); });
}, 5000);

/* ------------------------------------------------------------------ lightbox */
function openLightbox(start) {
  const group = [...(start.closest('.gallery') || document).querySelectorAll('[data-lightbox]')];
  let i = Math.max(group.indexOf(start), 0);
  const box = document.createElement('div');
  box.className = 'lightbox';
  box.setAttribute('role', 'dialog');
  box.setAttribute('aria-modal', 'true');
  box.innerHTML = '<a class="lb-open" target="_blank" rel="noopener">Open original</a>' +
    '<button class="lb-close" aria-label="Close">×</button>' +
    (group.length > 1 ? '<button class="lb-prev" aria-label="Previous">‹</button><button class="lb-next" aria-label="Next">›</button>' : '') +
    '<img alt=""><div class="lb-cap"></div>';
  const img = box.querySelector('img'), cap = box.querySelector('.lb-cap'), open = box.querySelector('.lb-open');
  function show() {
    const el = group[i];
    img.src = el.dataset.lightbox; open.href = el.dataset.lightbox;
    cap.textContent = (el.dataset.caption || '') + (group.length > 1 ? `  ·  ${i + 1} / ${group.length}` : '');
  }
  function close() { box.remove(); document.removeEventListener('keydown', onKey); start.focus(); }
  function step(d) { i = (i + d + group.length) % group.length; show(); }
  function onKey(e) {
    if (e.key === 'Escape') close();
    if (e.key === 'ArrowRight') step(1);
    if (e.key === 'ArrowLeft') step(-1);
  }
  box.addEventListener('click', (e) => {
    if (e.target.closest('.lb-prev')) return step(-1);
    if (e.target.closest('.lb-next')) return step(1);
    if (e.target === box || e.target.closest('.lb-close')) close();
  });
  document.addEventListener('keydown', onKey);
  document.body.appendChild(box);
  show();
  box.querySelector('.lb-close').focus();
}

/* ------------------------------------------------------------------ file picker preview */
function fmtSize(b) { return b > 1048576 ? (b / 1048576).toFixed(1) + ' MB' : Math.max(1, Math.round(b / 1024)) + ' KB'; }

document.querySelectorAll('input[data-picker]').forEach((input) => {
  const out = input.parentElement.querySelector('.picked');
  const zone = input.parentElement.querySelector('.dropzone');
  function render() {
    out.innerHTML = '';
    [...input.files].forEach((f) => {
      const ok = f.type.startsWith('image/') || f.type.startsWith('video/');
      const tile = document.createElement('div');
      tile.className = 'pf' + (ok ? '' : ' bad');
      tile.title = f.name;
      if (f.type.startsWith('image/')) {
        const im = document.createElement('img'); im.src = URL.createObjectURL(f); tile.appendChild(im);
      } else if (f.type.startsWith('video/')) {
        const v = document.createElement('video'); v.src = URL.createObjectURL(f) + '#t=0.1'; v.muted = true; v.preload = 'metadata'; tile.appendChild(v);
      } else {
        tile.textContent = 'Not a photo or video';
      }
      const sz = document.createElement('span'); sz.className = 'sz'; sz.textContent = fmtSize(f.size); tile.appendChild(sz);
      out.appendChild(tile);
    });
  }
  input.addEventListener('change', render);
  if (zone) {
    zone.addEventListener('dragover', (e) => { e.preventDefault(); zone.classList.add('over'); });
    zone.addEventListener('dragleave', () => zone.classList.remove('over'));
    zone.addEventListener('drop', (e) => {
      e.preventDefault(); zone.classList.remove('over');
      if (e.dataTransfer.files.length) { input.files = e.dataTransfer.files; render(); }
    });
  }
});

/* ------------------------------------------------------------------ uploads with a progress bar */
document.querySelectorAll('form[data-upload-progress]').forEach((form) => {
  form.addEventListener('submit', (e) => {
    const hasFiles = [...form.querySelectorAll('input[type=file]')].some(i => i.files.length);
    if (!hasFiles || !window.FormData) return;           // plain submit when nothing to upload
    e.preventDefault();
    const box = form.querySelector('.upload-progress'), bar = box && box.querySelector('.progress span'),
          label = box && box.querySelector('span.small'), btn = form.querySelector('button[type=submit]');
    if (box) box.classList.remove('hidden');
    if (btn) btn.disabled = true;
    const xhr = new XMLHttpRequest();
    xhr.open('POST', form.action || location.href);
    xhr.setRequestHeader('X-Requested-With', 'XMLHttpRequest');
    xhr.upload.onprogress = (ev) => {
      if (!ev.lengthComputable || !bar) return;
      const p = Math.round(ev.loaded * 100 / ev.total);
      bar.style.width = p + '%';
      if (label) label.textContent = p < 100 ? `Uploading… ${p}%` : 'Processing…';
    };
    xhr.onload = () => {
      let data = null;
      try { data = JSON.parse(xhr.responseText); } catch (_) { /* not JSON */ }
      if (xhr.status === 200 && data && data.redirect) { location.href = data.redirect; return; }
      if (btn) btn.disabled = false;
      if (label) label.textContent = xhr.status === 413
        ? 'Upload too large. Try fewer or shorter videos at a time.'
        : 'Upload failed. Please try again.';
    };
    xhr.onerror = () => { if (btn) btn.disabled = false; if (label) label.textContent = 'Network error. Please try again.'; };
    xhr.send(new FormData(form));
  });
});
