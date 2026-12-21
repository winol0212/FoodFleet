// FoodFleet small enhancements: auto-dismiss flash messages,
// transparent-to-solid header over the home video hero.
document.addEventListener('DOMContentLoaded', function () {
  document.querySelectorAll('.flash').forEach(function (el) {
    setTimeout(function () {
      el.style.transition = 'opacity .5s';
      el.style.opacity = '0';
      setTimeout(function () { el.remove(); }, 500);
    }, 4500);
  });

  if (document.body.classList.contains('home')) {
    var header = document.querySelector('.header');
    var onScroll = function () {
      header.classList.toggle('scrolled', window.scrollY > 40);
    };
    window.addEventListener('scroll', onScroll, { passive: true });
    onScroll();

    // Filter pill: jump to the hero search bar and focus it.
    document.querySelectorAll('[data-focus-search]').forEach(function (el) {
      el.addEventListener('click', function (e) {
        e.preventDefault();
        var input = document.querySelector('#searchbar input[name="q"]');
        document.querySelector('.hero').scrollIntoView({ behavior: 'smooth' });
        setTimeout(function () { if (input) input.focus(); }, 450);
      });
    });

    // Rail arrows scroll their dish/brand row sideways.
    document.querySelectorAll('.rail-section').forEach(function (section) {
      var rail = section.querySelector('[data-rail]');
      var prev = section.querySelector('[data-rail-prev]');
      var next = section.querySelector('[data-rail-next]');
      if (!rail) return;
      if (prev) prev.addEventListener('click', function () {
        rail.scrollBy({ left: -rail.clientWidth * 0.8, behavior: 'smooth' });
      });
      if (next) next.addEventListener('click', function () {
        rail.scrollBy({ left: rail.clientWidth * 0.8, behavior: 'smooth' });
      });
    });

    // Respect reduced-motion: stop the hero video (poster shows instead).
    var video = document.querySelector('.hero-video');
    if (video && window.matchMedia('(prefers-reduced-motion: reduce)').matches) {
      video.removeAttribute('autoplay');
      video.pause();
    }
  }
});

// Dark-mode toggle (persisted), dish customization modal, PWA registration.
document.addEventListener('DOMContentLoaded', function () {
  var toggle = document.getElementById('themeToggle');
  function syncToggle() {
    if (!toggle) return;
    var dark = document.documentElement.getAttribute('data-theme') === 'dark';
    toggle.setAttribute('aria-pressed', dark ? 'true' : 'false');
    toggle.title = dark ? 'Light mode' : 'Dark mode';
  }
  syncToggle();
  if (toggle) {
    toggle.addEventListener('click', function () {
      var dark = document.documentElement.getAttribute('data-theme') === 'dark';
      var next = dark ? 'light' : 'dark';
      document.documentElement.setAttribute('data-theme', next);
      try { localStorage.setItem('foodfleet-theme', next); } catch (e) {}
      syncToggle();
    });
  }

  // Customize modal: open/close, live total with extras and quantity.
  document.querySelectorAll('[data-customize]').forEach(function (btn) {
    btn.addEventListener('click', function () {
      var modal = document.getElementById('customize-' + btn.dataset.customize);
      if (modal) {
        modal.hidden = false;
        document.body.classList.add('modal-open');
        var first = modal.querySelector('input, select, button');
        if (first) first.focus();
      }
    });
  });
  document.querySelectorAll('.modal-backdrop').forEach(function (backdrop) {
    function close() {
      backdrop.hidden = true;
      document.body.classList.remove('modal-open');
    }
    backdrop.addEventListener('click', function (e) {
      if (e.target === backdrop) close();
    });
    backdrop.querySelectorAll('[data-close]').forEach(function (btn) {
      btn.addEventListener('click', close);
    });
    document.addEventListener('keydown', function (e) {
      if (e.key === 'Escape' && !backdrop.hidden) close();
    });
  });
  document.querySelectorAll('.customize-form').forEach(function (form) {
    var totalEl = form.querySelector('.customize-total');
    var base = parseInt(form.dataset.basePrice, 10) || 0;
    function update() {
      var extras = 0;
      form.querySelectorAll('input[name="addons"]:checked').forEach(function (box) {
        extras += parseInt(box.dataset.addonPrice, 10) || 0;
      });
      var qtySelect = form.querySelector('select[name="qty"]');
      var qty = qtySelect ? parseInt(qtySelect.value, 10) || 1 : 1;
      if (totalEl) totalEl.textContent = (base + extras) * qty;
    }
    form.addEventListener('change', update);
    update();
  });

  if ('serviceWorker' in navigator) {
    window.addEventListener('load', function () {
      navigator.serviceWorker.register('/sw.js').catch(function () {});
    });
  }
});
