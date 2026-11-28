// Android shell: top app bar per page, full-screen pages, bottom navigation (Home, Settings, Logs, More).
// Runs in the app's WebView; the service, keep-alive, updater and vault stay native (W1).
import { h, icon, clear, append } from '../shared/dom.js';
import { t } from '../shared/strings.js';
import { connectBridge } from '../shared/bridge.js';
import { initTheme } from '../shared/theme.js';
import { snackbarHost } from '../shared/widgets.js';
import { createSettingsCore } from '../shared/settings-core.js';
import { closeSheet } from './sheet.js';
import { homePage } from './pages/home.js';
import { settingsPage } from './pages/settings.js';
import { logsPage } from './pages/logs.js';
import { morePage, profilesPage, keepRunningPage, updatesPage, aboutPage } from './pages/more.js';

initTheme();

const TABS = [
  { route: 'home', label: 'nav.home', icon: 'dashboard' },
  { route: 'settings', label: 'nav.settings', icon: 'settings' },
  { route: 'logs', label: 'nav.logs', icon: 'logs' },
  { route: 'more', label: 'nav.more', icon: 'more' },
];

async function main() {
  const root = document.getElementById('app');
  const bridge = await connectBridge('android');
  const core = await createSettingsCore(bridge);
  const snackbar = snackbarHost();
  const app = { bridge, core, snackbar, status: await bridge.call('runtime.status'), go };
  bridge.on('status', (s) => { app.status = s; });

  const backBtn = h('button', { class: 'icon-btn', type: 'button', attrs: { 'aria-label': t('settings.back') }, on: { click: () => goBack() } }, icon('back'));
  const title = h('h1', { class: 'appbar-title' });
  const actions = h('div', { class: 'appbar-actions', style: { display: 'flex' } });
  const appbar = h('header', { class: 'appbar' }, backBtn, title, actions);
  const pageHost = h('main', { class: 'page' });
  const nav = h('nav', { class: 'navbar', attrs: { 'aria-label': t('app.name') } });
  const navBtns = TABS.map((tab) => {
    const b = h('button', { class: 'nav-btn', type: 'button', on: { click: () => go(tab.route) } }, h('span', { class: 'nav-pill' }, icon(tab.icon)), h('span', { text: t(tab.label) }));
    nav.append(b);
    return b;
  });
  clear(root).append(appbar, pageHost, nav, snackbar.el);
  root.removeAttribute('aria-busy');
  pageHost.addEventListener('scroll', () => appbar.classList.toggle('scrolled', pageHost.scrollTop > 4), { passive: true });

  let page = null;
  let parent = null;
  async function render() {
    closeSheet();
    const route = location.hash.replace(/^#\/?/, '') || 'home';
    const [name, arg] = route.split('/');
    if (page && page.destroy) page.destroy();
    TABS.forEach((tab, i) => {
      if (tab.route === name || (tab.route === 'home' && !TABS.some((x) => x.route === name))) navBtns[i].setAttribute('aria-current', 'page');
      else navBtns[i].removeAttribute('aria-current');
    });
    let make;
    if (name === 'settings') make = settingsPage;
    else if (name === 'logs') make = logsPage;
    else if (name === 'more') make = { profiles: profilesPage, keep: keepRunningPage, updates: updatesPage, about: aboutPage }[arg] || morePage;
    else make = homePage;
    page = await make(app, arg);
    parent = page.back || null;
    backBtn.hidden = !parent;
    title.textContent = page.title || '';
    append(clear(actions), page.actions || []);
    pageHost.className = `page${page.flush ? ' flush' : ''}`;
    clear(pageHost).append(page.el);
    pageHost.scrollTop = 0;
    appbar.classList.remove('scrolled');
    if (page.mounted) page.mounted();
  }
  function go(route) { if (location.hash === `#/${route}`) render(); else location.hash = `#/${route}`; }
  function goBack() { if (closeSheet()) return true; if (parent) { go(parent); return true; } return false; }
  // The host calls this for the system Back button; false means «let Android handle it».
  window.mudaBack = goBack;
  app.setTitle = (s) => { title.textContent = s; };
  app.setBack = (r) => { parent = r; backBtn.hidden = !r; };
  window.addEventListener('hashchange', render);
  await render();
  window.__ready = true;
}

main().catch((e) => {
  console.error(e);
  document.body.append(h('pre', { text: t('common.error', { msg: e.message }) }));
});
