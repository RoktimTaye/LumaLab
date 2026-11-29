import type { FullResult, Reporter, TestResult } from '@playwright/test/reporter'

// Default assertion reporters may print upload response bodies (bearer tokens).
// Counts/status only: no errors, attachments, console, network bodies or images.
export default class SanitizedReporter implements Reporter {
  private passed = 0
  private failed = 0
  onTestEnd(_test: unknown, result: TestResult) {
    if (result.status === 'passed') this.passed++
    else this.failed++
  }
  onEnd(result: FullResult) {
    process.stdout.write(JSON.stringify({ status: result.status, passed: this.passed, failed: this.failed }) + '\n')
  }
  printsToStdio() { return true }
}
