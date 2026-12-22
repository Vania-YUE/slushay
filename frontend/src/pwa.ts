/// <reference types="vite/client" />
import { useSyncExternalStore } from 'react';

interface InstallPrompt extends Event {
  prompt(): Promise<unknown>;
}

let prompt: InstallPrompt | null = null;
const changes = new EventTarget();
function update(event: InstallPrompt | null) {
  prompt = event;
  changes.dispatchEvent(new Event('change'));
}

function subscribe(notify: () => void) {
  changes.addEventListener('change', notify);
  return () => changes.removeEventListener('change', notify);
}

export function useInstallPrompt() {
  const event = useSyncExternalStore(subscribe, () => prompt);
  if (!event) return null;
  return async () => {
    update(null);
    await event.prompt();
  };
}

if (import.meta.env.PROD && 'serviceWorker' in navigator) {
  window.addEventListener('beforeinstallprompt', event => {
    event.preventDefault();
    update(event as InstallPrompt);
  });
  window.addEventListener('appinstalled', () => update(null));
  navigator.serviceWorker.register('/sw.js', { updateViaCache: 'none' }).catch(() => {
    console.warn('离线启动暂不可用');
  });
}
