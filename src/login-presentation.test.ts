import {it,expect} from 'vitest';
import {readFileSync} from 'node:fs';

const html = readFileSync(new URL('../index.html', import.meta.url), 'utf8');
const css = readFileSync(new URL('./styles.css', import.meta.url), 'utf8');

it('keeps Xbox sign-in as the only action and its feedback accessible', () => {
  const login = html.match(/<section id="login-screen"[\s\S]*?<\/section>/)?.[0] ?? '';
  expect(login.match(/<button\b/g)).toHaveLength(1);
  expect(login).toContain('id="btn-login"');
  expect(login).toContain('aria-describedby="login-session-note"');
  expect(login).toContain('id="login-feedback" class="login-feedback" aria-live="polite" hidden');
});

it('gives the sign-in screen a decorative real-console surface, not another action card', () => {
  const login = html.match(/<section id="login-screen"[\s\S]*?<\/section>/)?.[0] ?? '';
  expect(login).toContain('class="login-hardware" aria-hidden="true"');
  expect(css).toContain('xbox-series-x-user-front.png');
  expect(css).toMatch(/\.login-card\s*\{[^}]*border:\s*0/);
});

it('keeps sign-in guidance readable in both color schemes', () => {
  expect(css).toMatch(/\.login-content #login-session-note,\s*\.login-content #login-status\s*\{\s*color:\s*var\(--text-secondary\)/);
});
