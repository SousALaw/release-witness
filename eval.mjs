// Run a no-network Omega evaluation over independently labelled CI transitions.
import { evaluateDataset } from '@future-agi/omega-core'
import { mkdtempSync, writeFileSync, rmSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { triage } from './gate.mjs'

const examples = [
  ['pass', 'fail', 'BLOCK', 1, 0],
  ['fail', 'skip', 'REVIEW', 0, 1],
  ['fail', 'missing', 'REVIEW', 0, 1],
  ['fail', 'pass', 'NO_FAILURE_OBSERVED', 0, 0],
  ['pass', 'mixed', 'REVIEW', 0, 1],
  ['missing', 'fail', 'BLOCK', 1, 0],
  ['skip', 'pass', 'REVIEW', 0, 1],
  ['fail', 'fail', 'BLOCK', 1, 0],
  ['fail', 'suppressed', 'REVIEW', 0, 1],
  ['fail', 'skipped', 'REVIEW', 0, 1],
  ['fail', 'completed', 'NO_FAILURE_OBSERVED', 0, 0],
  ['pass', 'pass', 'NO_FAILURE_OBSERVED', 0, 0]
]
function xml(kind, name) {
  const tc = body => '<testcase name="' + name + '">' + body + '</testcase>'
  const body = {pass: tc(''), fail: tc('<failure/>'), skip: tc('<skipped/>'),
    suppressed: `<testcase name="${name}" status="notrun" result="suppressed"/>`,
    skipped: `<testcase name="${name}" status="run" result="skipped"/>`,
    completed: `<testcase name="${name}" status="run" result="completed"/>`,
    missing: '', mixed: tc('<error/>') + tc('')}[kind]
  return '<testsuite name="ci"><testcase name="control"/>' + body + '</testsuite>'
}
const root = mkdtempSync(join(tmpdir(), 'witness-eval-'))
try {
  const experiment = await evaluateDataset(async ({before, after}, {exampleId}) => {
    const [a, b, db] = ['base.xml', 'head.xml', 'cache.sqlite3'].map(x => join(root, exampleId+x))
    writeFileSync(a, xml(before, exampleId))
    writeFileSync(b, xml(after, exampleId))
    const r = await triage(a, b, db)
    return { decision: r.decision, rerun: r.rerun.length, review: r.humanReview.length, trace: r.trace }
  }, {
    data: examples.map(([before, after, decision, rerun, review], i) =>
      ({ id: 'case' + i, inputs: {before, after}, referenceOutputs: {decision, rerun, review} })),
    evaluators: [({outputs, referenceOutputs}) => Object.entries(referenceOutputs)
      .map(([key, expected]) => ({key, score: Number(outputs[key] === expected)}))],
    experimentPrefix: 'release-witness'
  })
  console.log(JSON.stringify(experiment, null, 2))
  if (experiment.stats.targetErrors || experiment.stats.evaluatorErrors ||
      experiment.rows.length !== examples.length || experiment.rows.some(
      r => r.scores.length !== 3 || r.scores.some(x => x.score !== 1))) process.exitCode = 1
} finally {
  rmSync(root, { recursive: true, force: true })
}
