// Configuration page: the system architecture (midterm prototype as built, and the planned deployment).
(() => {
  'use strict';
  const page = document.getElementById('page-configuration');
  if (!page) return;
  const box = document.createElement('section');
  box.className = 'panel architecture-panel';
  box.setAttribute('aria-labelledby', 'architecture-title');
  const fig = (src, title, text) => '<figure><figcaption><strong>' + title + '</strong> ' + text + '</figcaption>' +
    '<a href="' + src + '" target="_blank" rel="noopener" title="Open full size"><img src="' + src + '" alt="' + title + '" loading="lazy"></a></figure>';
  box.innerHTML = '<div class="panel-header"><div><h2 id="architecture-title">System architecture</h2>' +
    '<p>Click a diagram to open it full size.</p></div></div><div class="architecture-figs">' +
    fig('img/architecture.png', 'Midterm prototype (built).', 'Simulated UWB positions (venue-sim: JuPedSim + UWB model) → one local fog node (this backend) → this dashboard.') +
    fig('img/planned_architecture.png', 'Planned deployment.', 'N UWB anchors per area → one fog node per area (positions stay local) → optional cloud with anonymous zone totals only.') +
    '</div>';
  page.append(box);
})();
