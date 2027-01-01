// Release Witness. Use a closed-world planner offline, or an explicit Omega model.
import { InMemoryTraceSink, runAgent, tool } from '@future-agi/omega-core'
import { execFileSync } from 'node:child_process'
import { fileURLToPath } from 'node:url'
import { resolve } from 'node:path'

const script = fileURLToPath(new URL('./triage.py', import.meta.url))
const python = process.env.PYTHON || (process.platform === 'win32' ? 'python' : 'python3')

export async function triage(base, head, ledger, model) {
  let report, failures, uncertain, rerun, review
  const trace = []
  function action(name, description, fn) {
    return tool({ name, description,
      inputSchema: { type: 'object', properties: {}, additionalProperties: false },
      execute() {
        const result = fn()
        trace.push({ name, ...result })
        return result
      }
    })
  }
  const tools = [
    action('compare_reports', 'Read both reports and resume from committed evidence.', () => {
      if (!report) {
        report = JSON.parse(execFileSync(python, ['-X', 'utf8', script, resolve(base), resolve(head),
          '--ledger', resolve(ledger)], { encoding: 'utf8', maxBuffer: 32 * 1024 * 1024 }))
        failures = report.cases.filter(c =>
          ['regression', 'still-failing', 'unbaselined-fail'].includes(c.verdict))
        const failed = new Set(failures)
        uncertain = report.cases.filter(c => !failed.has(c)
          && !['fixed', 'stable'].includes(c.verdict))
      }
      return { total: report.cases.length, reused: report.reused,
        failures: failures.length, ambiguous: uncertain.length }
    }),
    action('isolate_failures', 'Collect failing tests to rerun. Never infer a cause.', () => {
      if (!report) throw Error('Compare first')
      rerun = failures
      return { rerun: rerun.length }
    }),
    action('request_review', 'Prepare a queue for ambiguous and missing evidence.', () => {
      if (!report) throw Error('Compare first')
      review = uncertain
      return { needsHuman: review.length }
    })
  ]
  const decide = () => failures.length ? 'BLOCK' : uncertain.length ? 'REVIEW' : 'NO_FAILURE_OBSERVED'
  function next() {
    if (!report) return 'compare_reports'
    if (failures.length && !rerun) return 'isolate_failures'
    if (uncertain.length && !review) return 'request_review'
  }
  const local = { id: 'local-triage-policy', supports: ['text'],
    async generate() {
      const name = next()
      return name ? { content: '', toolCalls: [{ id: 'step' + trace.length, name, arguments: {} }] }
        : { content: decide() }
    }
  }
  // Collect runtime events locally. Never include payloads or identifiers in the summary.
  const sink = new InMemoryTraceSink()
  const result = await runAgent({
    name: 'Release witness', model: model || local.id, tools, maxTurns: 6,
    instructions: 'First call compare_reports. For failures call isolate_failures. For ambiguous cases call request_review. Run each relevant tool once. Never approve a release.'
  }, 'Triage these CI reports.', { trace: sink, providers: model ? undefined : [local] })
  const events = await sink.list(result.traceId)
  if (next()) throw Error('Incomplete tool evidence. No verdict issued.')
  // The model only receives counts. Its prose never controls the release gate.
  return { planner: model || local.id, run: result.runId, decision: decide(),
    omegaEvents: events.map(event => event.kind),
    trace, new: report.new, reused: report.reused, rerun: rerun || [],
    humanReview: review || [], checked: report.cases.length }
}

if (process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  const [base, head, ledger = 'progress.sqlite3', model] = process.argv.slice(2)
  if (!head) throw Error('Usage: node gate.mjs BASE.xml HEAD.xml [ledger.sqlite3] [vendor:model]')
  console.log(JSON.stringify(await triage(base, head, ledger, model), null, 2))
}
