import { bindSystemColorScheme } from '../src/system-theme';
import { mountSessionStates } from './session-states-view';

const disposeTheme = bindSystemColorScheme(matchMedia('(prefers-color-scheme: dark)'));
window.addEventListener('pagehide', disposeTheme, { once: true });
mountSessionStates(document.querySelector<HTMLElement>('#session-example')!);
