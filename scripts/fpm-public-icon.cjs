'use strict';
const { chmod, copyFile } = require('node:fs/promises');
const { constants } = require('node:fs');

async function stagePublicIcon(source, destination) {
  await copyFile(source, destination, constants.COPYFILE_EXCL);
  await chmod(destination, 0o644);
}
exports.stagePublicIcon = stagePublicIcon;
