// The offline campaigns run serially against one disposable profile.
// Let the runner flush failure reports before the parent stops it.
export const suiteBudgetMs = 14 * 60_000;
export const runnerBudgetMs = suiteBudgetMs + 30_000;
