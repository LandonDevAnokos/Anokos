// Anokos website: hero scroll progress, pill nav, reveal on scroll, carousel.
(function () {
  document.documentElement.classList.add('js');
  const reduceMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches;

  // Hero scroll progress (0 at the top, 1 when the pinned hero is done).
  // logo3d.js reads it from window.anokosHeroProgress.
  const hero = document.querySelector('.hero');
  window.anokosHeroProgress = 0;
  function heroProgress() {
    if (!hero) return;
    const r = hero.getBoundingClientRect();
    const total = r.height - window.innerHeight;
    const p = total > 0 ? Math.min(1, Math.max(0, -r.top / total)) : 0;
    window.anokosHeroProgress = p;
    hero.style.setProperty('--p', p.toFixed(4));
  }
  window.addEventListener('scroll', heroProgress, { passive: true });
  window.addEventListener('resize', heroProgress);
  heroProgress();

  document.addEventListener('DOMContentLoaded', () => {
    // Pill nav: highlight the section in view
    const pills = Array.from(document.querySelectorAll('.pills a'));
    const sections = pills.map((a) => document.querySelector(a.getAttribute('href'))).filter(Boolean);
    function setActive() {
      const y = window.innerHeight * 0.35;
      let current = sections[0];
      for (const s of sections) if (s.getBoundingClientRect().top <= y) current = s;
      for (const a of pills) {
        const on = a.getAttribute('href') === '#' + current.id;
        if (on && !a.classList.contains('is-active')) {
          a.scrollIntoView({ block: 'nearest', inline: 'nearest' });
        }
        a.classList.toggle('is-active', on);
      }
    }
    window.addEventListener('scroll', setActive, { passive: true });
    setActive();

    // Reveal elements as they come into view
    const io = new IntersectionObserver((entries) => {
      for (const e of entries) {
        if (e.isIntersecting) {
          e.target.classList.add('is-in');
          io.unobserve(e.target);
        }
      }
    }, { rootMargin: '0px 0px -10% 0px', threshold: 0.12 });
    document.querySelectorAll('.reveal').forEach((el) => io.observe(el));

    document.querySelectorAll('[data-carousel]').forEach(initCarousel);
  });

  function initCarousel(root) {
    const track = root.querySelector('.carousel-track');
    const cards = Array.from(track.children);
    const dots = root.querySelector('.dots');
    const play = root.querySelector('.play');
    let index = 0;
    let paused = reduceMotion;
    let timer = null;

    cards.forEach((card, i) => {
      const b = document.createElement('button');
      b.type = 'button';
      b.setAttribute('role', 'tab');
      b.setAttribute('aria-label', 'Card ' + (i + 1) + ' of ' + cards.length);
      b.addEventListener('click', () => { go(i); restart(); });
      dots.appendChild(b);
    });
    const dotEls = Array.from(dots.children);

    function go(i) {
      index = (i + cards.length) % cards.length;
      const card = cards[index];
      track.scrollTo({ left: card.offsetLeft - (track.clientWidth - card.offsetWidth) / 2, behavior: reduceMotion ? 'auto' : 'smooth' });
      mark();
    }
    function mark() {
      dotEls.forEach((d, i) => {
        d.classList.toggle('is-active', i === index);
        d.setAttribute('aria-selected', i === index ? 'true' : 'false');
      });
    }
    function nearest() {
      const mid = track.scrollLeft + track.clientWidth / 2;
      let best = 0;
      let bestD = Infinity;
      cards.forEach((c, i) => {
        const d = Math.abs(c.offsetLeft + c.offsetWidth / 2 - mid);
        if (d < bestD) { bestD = d; best = i; }
      });
      return best;
    }
    let scrollT = null;
    track.addEventListener('scroll', () => {
      clearTimeout(scrollT);
      scrollT = setTimeout(() => { index = nearest(); mark(); }, 80);
    }, { passive: true });

    function restart() {
      clearInterval(timer);
      if (!paused) timer = setInterval(() => go(index + 1), 6000);
    }
    function setPaused(p) {
      paused = p;
      play.classList.toggle('is-paused', p);
      play.setAttribute('aria-label', p ? 'Play' : 'Pause');
      restart();
    }
    play.addEventListener('click', () => setPaused(!paused));
    track.addEventListener('pointerdown', () => restart());

    // Drag with the mouse (touch already scrolls natively). Snapping is off while
    // dragging, then the nearest card (or the next one, after a flick) is centered.
    let drag = null;
    let snapTimer = null;
    let suppressClick = false;
    let endListener = null;
    track.addEventListener('dragstart', (e) => e.preventDefault());
    track.addEventListener('pointerdown', (e) => {
      if (e.pointerType !== 'mouse' || e.button !== 0) return;
      clearTimeout(snapTimer);
      if (endListener) track.removeEventListener('scrollend', endListener);
      suppressClick = false;
      drag = { x: e.clientX, left: track.scrollLeft, start: nearest(), moved: false, lastX: e.clientX, lastT: performance.now(), v: 0 };
      track.setPointerCapture(e.pointerId);
      track.classList.add('is-dragging', 'no-snap');
    });
    track.addEventListener('pointermove', (e) => {
      if (!drag) return;
      const dx = e.clientX - drag.x;
      if (Math.abs(dx) > 4) drag.moved = true;
      track.scrollLeft = drag.left - dx;
      const now = performance.now();
      const dt = Math.max(now - drag.lastT, 1);
      drag.v = drag.v * 0.6 + ((e.clientX - drag.lastX) / dt) * 0.4; // px per ms
      drag.lastX = e.clientX;
      drag.lastT = now;
    });
    function endDrag(e) {
      if (!drag) return;
      if (track.hasPointerCapture(e.pointerId)) track.releasePointerCapture(e.pointerId);
      track.classList.remove('is-dragging');
      let target = nearest();
      const flick = performance.now() - drag.lastT < 100 && Math.abs(drag.v) > 0.35;
      if (flick && target === drag.start) target = drag.start + (drag.v < 0 ? 1 : -1);
      target = Math.max(0, Math.min(cards.length - 1, target));
      suppressClick = drag.moved;
      drag = null;
      go(target);
      restart();
      // Turn snapping back on once the smooth scroll has settled, and make sure
      // the card is centered even if the smooth scroll was cut short.
      const card = cards[target];
      const left = card.offsetLeft - (track.clientWidth - card.offsetWidth) / 2;
      const finish = () => {
        clearTimeout(snapTimer);
        track.removeEventListener('scrollend', onEnd);
        if (Math.abs(track.scrollLeft - left) > 2) track.scrollTo({ left, behavior: 'auto' });
        track.classList.remove('no-snap');
      };
      const onEnd = () => { if (Math.abs(track.scrollLeft - left) <= 2) finish(); };
      endListener = onEnd;
      track.addEventListener('scrollend', onEnd);
      snapTimer = setTimeout(finish, 1200);
    }
    track.addEventListener('pointerup', endDrag);
    track.addEventListener('pointercancel', endDrag);
    track.addEventListener('click', (e) => {
      if (suppressClick) { e.preventDefault(); e.stopPropagation(); suppressClick = false; }
    }, true);
    track.addEventListener('keydown', (e) => {
      if (e.key === 'ArrowRight') { go(index + 1); restart(); e.preventDefault(); }
      if (e.key === 'ArrowLeft') { go(index - 1); restart(); e.preventDefault(); }
    });

    // Only run the timer while the carousel is on screen
    new IntersectionObserver((entries) => {
      if (entries[0].isIntersecting) restart();
      else clearInterval(timer);
    }, { threshold: 0.3 }).observe(root);

    mark();
    setPaused(paused);
  }
})();
