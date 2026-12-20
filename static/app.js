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
