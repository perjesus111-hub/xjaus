const examples = {
  signedOut: ['Signed out', 'A new session requires signing in again.'],
  waiting: ['Waiting for approval', 'The sign-in request is waiting for approval. This example has no device code.'],
  connected: ['Connected', 'An example of successful sign-in. Sign-in alone does not establish game access.'],
  expired: ['Session expired', 'A new sign-in would be needed to continue.'],
  unavailable: ['Session status unavailable', 'The app could not confirm whether a session exists. This is not a signed-out result.'],
} as const;

type FixtureCapabilities = { remotePlay?: unknown; cloud?: unknown };

export function mountSessionStates(host: HTMLElement, capabilities: FixtureCapabilities = {}): void {
  const doc = host.ownerDocument;
  const make = <K extends keyof HTMLElementTagNameMap>(tag: K, copy = '') => {
    const node = doc.createElement(tag);
    node.textContent = copy;
    return node;
  };
  const label = make('label', 'Example state');
  const picker = make('select');
  label.htmlFor = picker.id = 'session-example-state';
  for (const [key, [title]] of Object.entries(examples)) {
    const option = make('option', title);
    option.value = key;
    picker.append(option);
  }
  const status = make('section');
  status.className = 'session-example-result';
  status.setAttribute('role', 'status');
  status.setAttribute('aria-atomic', 'true');
  const render = () => {
    const key = picker.value;
    const [title, detail] = Object.prototype.hasOwnProperty.call(examples, key)
      ? examples[key as keyof typeof examples] : examples.unavailable;
    const list = make('ul');
    const available = (value: unknown) => key === 'connected' && value === true ? 'available in this fixture' : 'unavailable';
    list.append(make('li', `Remote Play: ${available(capabilities.remotePlay)}`), make('li', `Cloud Gaming: ${available(capabilities.cloud)}`));
    status.replaceChildren(make('h2', title), make('p', detail), list);
  };
  host.replaceChildren(
    make('h1', 'XJAUS session states'),
    make('p', 'Offline preview · No live session. These examples cannot sign in, switch accounts, or start a stream.'),
    label, picker, status,
  );
  picker.value = 'signedOut';
  picker.addEventListener('change', render);
  render();
}
