// Platine → „Wie funktioniert das?“: Baustein wählen, Details zeigen, Leitungen hervorheben.
(function () {
  var bild = document.querySelector('.schaltbild');
  var karte = document.querySelector('.karte-figur');

  function waehle(id, scrollen) {
    document.querySelectorAll('.block').forEach(function (b) {
      b.classList.toggle('gewaehlt', b.dataset.block === id);
      b.classList.remove('nachbar');
    });
    document.querySelectorAll('.leitung').forEach(function (l) {
      var an = id && (l.dataset.von === id || l.dataset.zu === id);
      l.classList.toggle('aktiv', !!an);
      if (an) {
        [l.dataset.von, l.dataset.zu].forEach(function (n) {
          var g = document.getElementById('b-' + n);
          if (g && n !== id) g.classList.add('nachbar');
        });
      }
    });
    if (bild) bild.classList.toggle('auswahl', !!id);
    var d = null;
    document.querySelectorAll('.detail').forEach(function (x) {
      var an = x.id === 'd-' + (id || '');
      x.classList.toggle('sichtbar', an);
      if (an) d = x;
    });
    if (karte) {
      var farbe = d ? getComputedStyle(d).getPropertyValue('--b') : '';
      karte.style.setProperty('--b', farbe || '#8fc13a');
      karte.querySelectorAll('.aktiv').forEach(function (t) { t.classList.remove('aktiv'); });
      if (id) karte.querySelectorAll('.b-' + id).forEach(function (t) { t.classList.add('aktiv'); });
    }
    if (scrollen && d) {
      var r = document.getElementById('details').getBoundingClientRect();
      if (r.top > window.innerHeight * 0.55 || r.top < 0) {
        document.getElementById('details').scrollIntoView({ behavior: 'smooth', block: 'start' });
      }
    }
    if (window.werkstattMelde) werkstattMelde('auswahl:' + (id || ''));
  }
  window.werkstattWaehle = waehle;

  document.querySelectorAll('.block').forEach(function (b) {
    b.addEventListener('click', function () { waehle(b.dataset.block, true); });
    b.addEventListener('keydown', function (ev) {
      if (ev.key === 'Enter' || ev.key === ' ') { ev.preventDefault(); waehle(b.dataset.block, true); }
    });
  });
  document.addEventListener('click', function (ev) {
    var a = ev.target.closest ? ev.target.closest('a[data-oeffne]') : null;
    if (!a) return;
    var d = document.getElementById(a.dataset.oeffne);
    if (d) d.open = true;
  });
  waehle('', false);
  document.getElementById('d-') && document.getElementById('d-').classList.add('sichtbar');
})();
