// Unit tests of the server-side policy/route code in src/lib/__tests__ (the same set jest.media.config.js
// targets from athar/, where jest used to live only). Runs from the repository root: `npm test`.
// No database, network or model is needed; each test stubs the clients it uses.
const tsconfig = { module: "commonjs", target: "es2020", esModuleInterop: true };

module.exports = {
  testEnvironment: "node",
  testMatch: ["<rootDir>/src/lib/__tests__/*.test.ts"],
  moduleNameMapper: {
    "^@/(.*)$": "<rootDir>/src/$1",
    "\\.css$": "<rootDir>/test/styleMock.js",
  },
  transform: {
    "^.+\\.ts$": ["ts-jest", { diagnostics: false, isolatedModules: true, tsconfig }],
    "^.+\\.tsx$": ["ts-jest", { diagnostics: false, isolatedModules: true, tsconfig: { ...tsconfig, jsx: "react-jsx" } }],
  },
  roots: ["<rootDir>/src/lib"],
  // Several suites run a real PostgreSQL engine compiled to WASM (src/lib/__tests__/pgDb.ts, in a child process) and then poll
  // the state it returns; under the default 5 s a correct test can time out while the engine answers. No test is skipped by
  // this: a real failure still fails, it just is not cut off by the clock.
  testTimeout: 30000,
};
