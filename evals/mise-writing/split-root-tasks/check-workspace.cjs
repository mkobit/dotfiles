const { spawnSync } = require('node:child_process');
const { join } = require('node:path');

module.exports = (_output, context) => {
  const workspace = context.providerResponse?.metadata?.workingDir;
  if (!workspace) {
    return { pass: false, score: 0, reason: 'Workspace unavailable; cannot grade' };
  }

  const result = spawnSync('python3', [join(__dirname, 'grade.py'), workspace], {
    encoding: 'utf8',
    timeout: 30000,
  });
  if (result.error || ![0, 1].includes(result.status)) {
    return {
      pass: false,
      score: 0,
      reason: `Grader unavailable: ${result.error?.message || result.stderr?.trim() || 'no diagnostic'}`,
    };
  }
  return {
    pass: result.status === 0,
    score: result.status === 0 ? 1 : 0,
    reason: (result.status === 0 ? result.stdout : result.stderr).trim(),
  };
};
