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
};
