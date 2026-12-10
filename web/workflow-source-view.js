import {sourcesForProfile} from './workflow-source-map.js';

// Each tab loads the pinned upstream canvas for one part of a Studio recipe.
export function attachSourceViews({profile, panel, header, overview, viewport, media, redraw, close}) {
  const sources = sourcesForProfile(profile);
  if (!sources?.length) return null;

  const tabs = document.createElement('nav');
  tabs.className = 'workflow-source-tabs';
  tabs.setAttribute('aria-label', 'Workflow view');
  const frame = document.createElement('iframe');
  frame.className = 'workflow-source-frame';
  frame.title = 'Original workflow';
  let choice = sources[0];
  let activeNode = null;
  let runState = null;
  let follow = true;
  let listener = null;
  let unsubscribe = null;

  function publish() {
    if (!choice || !panel.isConnected) return;
    const doc = frame.contentDocument;
    if (doc?.querySelector('#source-workflow')) doc.dispatchEvent(new CustomEvent('source-workflow-state', {
      detail: {activeNode, runState, follow, visuals: media?.current || {}},
    }));
  }
  function select(source) {
    choice = source;
    panel.classList.toggle('showing-source', Boolean(source));
    viewport.hidden = Boolean(source);
    frame.hidden = !source;
    for (const tab of tabs.children) tab.setAttribute('aria-pressed', String(tab.value === (source?.id || '')));
    if (source && panel.isConnected) {
      const path = '/web/source-workflow.html?embedded=1&profile=' + encodeURIComponent(source.id);
      if (frame.getAttribute('src') !== path) frame.src = path;
      frame.title = source.label;
      publish();
    } else if (panel.isConnected) requestAnimationFrame(redraw);
  }
  function tab(label, source) {
    const button = document.createElement('button');
    button.type = 'button';
    button.value = source?.id || '';
    button.textContent = label;
    button.addEventListener('click', () => select(source));
    tabs.append(button);
  }
  for (const source of sources) tab(source.label, source);
  tab('Studio recipe', null);
  header.after(tabs);
  overview.after(frame);
  frame.addEventListener('load', () => {
    listener?.abort();
    listener = new AbortController();
    const options = {signal: listener.signal};
    frame.contentDocument?.addEventListener('source-workflow-ready', publish, options);
    frame.contentDocument?.addEventListener('source-workflow-open-model', () => media?.openModel?.(), options);
    frame.contentDocument?.addEventListener('source-workflow-close', () => close(), options);
    publish();
  });
  return {
    open() { unsubscribe = media?.subscribe?.(publish); select(sources[0]); },
    close() { unsubscribe?.(); listener?.abort(); frame.removeAttribute('src'); },
    run(node, state, tracking) {
      activeNode = node == null ? null : String(node);
      runState = state;
      follow = tracking;
      publish();
    },
  };
}
