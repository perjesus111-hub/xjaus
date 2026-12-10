// @vitest-environment happy-dom
import { describe, expect, it } from 'vitest';
import { mountSessionStates } from '../preview/session-states-view';

describe('offline session-state preview', () => {
  it('starts signed out and exposes an announced, read-only result for each fixture', () => {
    const host = document.createElement('main');
    mountSessionStates(host);
    const status = host.querySelector('[role=status]')!;
    expect(host.textContent).toContain('No live session');
    expect(status.textContent).toContain('Signed out');
    const picker = host.querySelector('select')!;
    expect(host.querySelector('label')?.textContent).toBe('Example state');
    expect(host.querySelector('label')?.htmlFor).toBe(picker.id);
    for (const [state, title] of [['waiting', 'Waiting for approval'], ['connected', 'Connected'], ['expired', 'Session expired'], ['unavailable', 'Session status unavailable']]) {
      picker.value = state;
      picker.dispatchEvent(new Event('change'));
      expect(status.querySelector('h2')?.textContent).toBe(title);
      expect(status.textContent).toContain('Remote Play: unavailable');
      expect(status.textContent).toContain('Cloud Gaming: unavailable');
    }
    expect(host.querySelector('a, button, form, input')).toBeNull();
  });

  it.each([undefined, null, 'true', 1, {}, false, true])('accepts only a boolean true capability, and only in the connected fixture: %j', value => {
    const host = document.createElement('main');
    mountSessionStates(host, { remotePlay: value, cloud: value });
    const picker = host.querySelector('select')!;
    const status = host.querySelector('[role=status]')!;
    for (const state of ['connected', 'expired']) {
      picker.value = state;
      picker.dispatchEvent(new Event('change'));
      const label = state === 'connected' && value === true ? 'available in this fixture' : 'unavailable';
      for (const feature of ['Remote Play', 'Cloud Gaming']) expect(status.textContent).toContain(`${feature}: ${label}`);
    }
  });
});
