import { isToolParseError, toolParseTempBump } from "@/lib/coderDrive";

describe("llama-server broken tool-call JSON (HTTP 500) is retried hotter, not repeated unchanged", () => {
  test("recognises the real server message", () => {
    expect(isToolParseError('RuntimeError: HTTP 500: {"error":{"code":500,"message":"Failed to parse tool call arguments as JSON: [json.exception.parse_error.101] parse error at line 1, column 11"}}')).toBe(true);
    expect(isToolParseError("request (20000 tokens) exceeds the available context size (16384 tokens)")).toBe(false);
    expect(isToolParseError(undefined)).toBe(false);
  });
  test("the temperature bump grows per failure and is capped", () => {
    expect(toolParseTempBump(undefined)).toBe(0);
    expect(toolParseTempBump(1)).toBe(0.25);
    expect(toolParseTempBump(2)).toBe(0.5);
    expect(toolParseTempBump(9)).toBe(0.5);
  });
});
