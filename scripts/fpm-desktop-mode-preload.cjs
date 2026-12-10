'use strict';
// Normalize just the public FPM desktop inputs; do not relax the build's private umask.
const fs = require('node:fs');
const crypto = require('node:crypto');
const {createRequire} = require('node:module');
const Module = require('node:module');
const iconHelper = JSON.stringify(require.resolve('./fpm-public-icon.cjs'));
const target = require.resolve('app-builder-lib/out/targets/FpmTarget');
const source = fs.readFileSync(target, 'utf8');
const expected = 'e2dd925448d63f255bcd1d96da3a301cd73104fff4c54af8f29065e089f3076a';
const anchor = 'const desktopFilePath = await this.helper.writeDesktopEntry(this.options);';
const iconAnchor = 'args.push(`${icon.file}=/usr/share/icons/hicolor/${sizeName}/apps/${packager.executableName}${extWithDot}`);';
if (source.split(iconAnchor).length !== 2 || require.cache[target] || require('app-builder-lib/package.json').version !== '26.15.3' ||
    crypto.createHash('sha256').update(source).digest('hex') !== expected || source.split(anchor).length !== 2) {
  throw new Error('Unsupported FPM target; review desktop mode normalization');
}
const original = Module._extensions['.js'];
Module._extensions['.js'] = (module, filename) => {
  if (filename !== target) return original(module, filename);
  // The icon resolver can return original files or private generated files.
  // Give FPM its own 0644 copy, leaving both inputs and process umask alone.
  module._compile(source.replace(iconAnchor, `const publicIcon = await packager.getTempFile(extWithDot);
            await require(${iconHelper}).stagePublicIcon(icon.file, publicIcon);
            args.push(publicIcon + '=/usr/share/icons/hicolor/' + sizeName + '/apps/' + packager.executableName + extWithDot);`).replace(anchor, `${anchor}\n        await (0, promises_1.chmod)(desktopFilePath, 0o644);`), filename);
};
try {
  createRequire(__filename)(target);
} finally {
  Module._extensions['.js'] = original;
}
