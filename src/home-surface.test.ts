import {it,expect} from 'vitest';
import {readFileSync} from 'node:fs';

const html=readFileSync(new URL('../index.html',import.meta.url),'utf8');
const css=readFileSync(new URL('./styles.css',import.meta.url),'utf8');

it('preserves both Home destinations as actual buttons',()=>{
 expect(html).toMatch(/<button class="dashboard-action-card"[^>]*data-home-action="cloud"/);
 expect(html).toMatch(/<button class="dashboard-action-card"[^>]*data-home-action="consoles"/);
});

it('removes the outer Home card without removing its featured content',()=>{
 expect(html).toContain('id="panel-home"');
 expect(html).toContain('id="featured-hero"');
 expect(css).toMatch(/\.app-main #panel-home\s*\{[^}]*border:\s*0;[^}]*background:\s*transparent/);
});
