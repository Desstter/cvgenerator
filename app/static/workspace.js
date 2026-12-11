(() => {
  const byId = id => document.getElementById(id);
  const panel = byId('workspace-panel');
  const date = value => value ? new Date(value).toLocaleString([], {dateStyle:'medium', timeStyle:'short'}) : '';
  const colors = {jade:'#11685f', ink:'#26469b', plum:'#77356a'};
  const palette = byId('palette');
  palette.value = localStorage.getItem('cv-theme') || 'jade';
  function theme() {
    const color = colors[palette.value] || colors.jade;
    document.documentElement.style.setProperty('--accent', color);
    localStorage.setItem('cv-theme', palette.value);
  }
  theme();
  palette.onchange = theme;
  function row(job, label, at, link) {
    const item = document.createElement('li');
    const name = document.createElement('strong');
    name.textContent = [job.title, job.company].filter(Boolean).join(' · ');
    const status = document.createElement('span');
    status.textContent = [label, date(at)].filter(Boolean).join('  /  ');
    item.append(name, status);
    if (link && /^https:\/\//i.test(link)) {
      const anchor = document.createElement('a');
      anchor.href = link;
      anchor.target = '_blank';
      anchor.rel = 'noopener noreferrer';
      anchor.textContent = 'View ↗';
      item.append(anchor);
    }
    return item;
  }
  let last;
  async function refresh() {
    try {
      const profile = byId('profile-select').value;
      const response = await fetch('/api/activity?profile=' + encodeURIComponent(profile), {cache:'no-store'});
      if (!response.ok) throw Error();
      const data = await response.json();
      if (byId('profile-select').value !== profile) return;
      panel.hidden = false;
      const provider = byId('provider-select');
      provider.options[0].textContent = data.policy_error ? 'OpenAI · check campaign'
        : data.model ? 'OpenAI · ' + data.model : 'OpenAI';
      provider.title = data.policy_error || 'OpenAI only';
      const c = data.counts;
      byId('cv-count').textContent = data.cvs;
      byId('sent-count').textContent = c.submitted || 0;
      byId('pending-count').textContent = (c.uncertain || 0) + (c.submitting || 0);
      byId('short-count').textContent = data.scout.length;
      byId('workspace-state').textContent = data.sync_pending ? 'Saved locally · sync pending' :
        data.paired ? 'Paired workspace' + (data.sync_at ? ' · ' + date(data.sync_at) : '') : 'Local workspace';
      byId('recent-jobs').replaceChildren(...data.recent.map(x => row(x, x.state.replaceAll('_',' '), x.at)));
      byId('scout-jobs').replaceChildren(...data.scout.map(x => row(x, x.score == null ? '' : x.score + '/100', null, x.source_url)));
      byId('scout-date').textContent = date(data.scout_at);
      byId('workspace-details').hidden = !data.recent.length && !data.scout.length;
      document.body.classList.toggle('paired', data.paired);
      const key = JSON.stringify([data.profile, data.latest_cvs, data.cvs]);
      if (last && key !== last) loadHistory();
      last = key;
    } catch {
      byId('workspace-state').textContent = 'Workspace unavailable';
    }
  }
  byId('profile-select').addEventListener('change', refresh);
  window.addEventListener('focus', refresh);
  setInterval(() => { if (!document.hidden) refresh(); }, 30000);
  refresh();
})();
