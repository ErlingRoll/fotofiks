(() => {
  const photos = [...document.querySelectorAll('[data-album-photo]')];
  const viewer = document.querySelector('#photo-viewer');
  if (!photos.length || typeof viewer?.showModal !== 'function') return;

  const surface = viewer.querySelector('.photo-viewer-surface');
  const stage = viewer.querySelector('.photo-viewer-stage');
  const image = viewer.querySelector('.photo-viewer-image');
  const closeButton = viewer.querySelector('.photo-viewer-close');
  const previous = viewer.querySelector('.photo-viewer-previous');
  const next = viewer.querySelector('.photo-viewer-next');
  const count = viewer.querySelector('.photo-viewer-count');
  const error = viewer.querySelector('.photo-viewer-error');
  let current = 0;
  let opener = null;
  let fullscreen = false;
  let touch = null;

  function notifyPreview(state) {
    if (window.parent !== window) window.parent.postMessage(`fotofix:album-photo-${state}`, '*');
  }

  function warm(index) {
    const neighbor = photos[index]?.querySelector('img');
    if (neighbor) neighbor.loading = 'eager';
  }
  if ('IntersectionObserver' in window) {
    const indices = new Map(photos.map((photo, index) => [photo, index]));
    const observer = new IntersectionObserver(entries => {
      for (const entry of entries) if (entry.isIntersecting) {
        warm(indices.get(entry.target) + 1);
        observer.unobserve(entry.target);
      }
    });
    photos.forEach(photo => observer.observe(photo));
  }

  function show(index) {
    warm(index - 1);
    warm(index + 1);
    current = index;
    const photo = photos[index];
    image.alt = photo.querySelector('img').alt;
    image.src = photo.href;
    image.hidden = false;
    error.hidden = true;
    previous.setAttribute('aria-disabled', String(index === 0));
    next.setAttribute('aria-disabled', String(index === photos.length - 1));
    count.textContent = `${index + 1} / ${photos.length}`;
  }

  function browse(direction) {
    const index = current + direction;
    if (index >= 0 && index < photos.length) show(index);
  }

  function open(event, index) {
    if (index < 0 || event.button !== 0 || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
    event.preventDefault();
    opener = event.currentTarget;
    show(index);
    viewer.showModal();
    notifyPreview('open');
    if (document.fullscreenEnabled) surface.requestFullscreen?.().catch(() => {});
  }

  function leave() {
    if (document.fullscreenElement === surface) document.exitFullscreen().catch(() => {});
    viewer.close();
  }

  photos.forEach((photo, index) => photo.addEventListener('click', (event) => open(event, index)));
  const cover = document.querySelector('[data-cover-photo]');
  if (cover) {
    const index = photos.findIndex((photo) => photo.href === cover.href);
    cover.addEventListener('click', (event) => open(event, index));
  }
  if (photos.length === 1) previous.hidden = next.hidden = count.hidden = true;

  closeButton.addEventListener('click', leave);
  previous.addEventListener('click', () => browse(-1));
  next.addEventListener('click', () => browse(1));
  viewer.addEventListener('cancel', (event) => {
    event.preventDefault();
    leave();
  });
  viewer.addEventListener('close', () => {
    notifyPreview('close');
    image.hidden = true;
    touch = null;
    opener?.focus({ preventScroll: true });
    opener = null;
  });
  document.addEventListener('fullscreenchange', () => {
    if (document.fullscreenElement === surface) {
      fullscreen = true;
      if (!viewer.open) document.exitFullscreen().catch(() => {});
    }
    else if (fullscreen) {
      fullscreen = false;
      if (viewer.open) viewer.close();
    }
  });

  viewer.addEventListener('keydown', (event) => {
    if (event.key !== 'ArrowLeft' && event.key !== 'ArrowRight') return;
    event.preventDefault();
    browse(event.key === 'ArrowLeft' ? -1 : 1);
  });
  image.addEventListener('error', () => {
    if (!viewer.open) return;
    image.hidden = true;
    error.hidden = false;
  });
  stage.addEventListener('pointerdown', (event) => {
    if (event.pointerType === 'touch' && event.isPrimary) touch = { id: event.pointerId, x: event.clientX, y: event.clientY };
  });
  stage.addEventListener('pointerup', (event) => {
    if (touch?.id !== event.pointerId) return;
    const dx = event.clientX - touch.x;
    const dy = event.clientY - touch.y;
    touch = null;
    if (Math.abs(dx) >= 45 && Math.abs(dx) > Math.abs(dy)) browse(dx < 0 ? 1 : -1);
  });
  stage.addEventListener('pointercancel', (event) => {
    if (touch?.id === event.pointerId) touch = null;
  });
})();
