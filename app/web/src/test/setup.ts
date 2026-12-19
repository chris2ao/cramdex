import "@testing-library/jest-dom/vitest";
import { configure, getConfig } from "@testing-library/react";
// Node predefines a broken experimental localStorage global that shadows
// jsdom's; this installs a working in-memory Storage on window for all tests.
import "../stores/testLocalStorage";

// The full suite runs 35 test files across parallel vitest workers; under
// worker CPU contention, findBy*/waitFor's default 1000ms asyncUtilTimeout
// is occasionally too tight for a real (non-fake-timer) state update to
// commit and re-render before the poll gives up, producing an intermittent
// "Unable to find role=..." failure that never reproduces when a file is
// run in isolation (confirmed across Quiz.test.tsx and BookReader.test.tsx
// during Plan 4 Task 4's investigation). Raising the ceiling to 5000ms
// gives real updates enough runway under contention without changing what
// any test asserts: a genuinely broken UI still times out and fails, just
// with a longer budget.
configure({ asyncUtilTimeout: 5000 });

// findBy*/waitFor return as soon as the text is there, but React runs effects
// (key handlers, store writes) a moment after that. On a busy machine a test
// then presses a key nobody listens for yet. So wait one more turn of the
// queue React uses for that work before going on.
const { asyncWrapper } = getConfig();
const nextTurn = globalThis.setImmediate;
configure({
  asyncWrapper: async (cb) => {
    const result = await asyncWrapper(cb);
    await new Promise<void>((resolve) => { nextTurn(() => resolve()); });
    return result;
  },
});
