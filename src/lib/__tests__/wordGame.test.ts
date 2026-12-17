import {
  MAX_GUESSES,
  WORD_LEN,
  isValidGuess,
  scoreGuess,
  shareText,
  wordOfDayGame,
} from "../wordGame";

describe("Arabic daily word game", () => {
  it("uses six attempts like the Wordle-style mechanic", () => {
    expect(MAX_GUESSES).toBe(6);
  });

  it("accepts exactly five Arabic letters", () => {
    expect(WORD_LEN).toBe(5);
    expect(isValidGuess("مدرسة")).toBe(true);
    expect(isValidGuess("مدرس")).toBe(false);
    expect(isValidGuess("abcde")).toBe(false);
  });

  it("scores duplicate letters without awarding extra matches", () => {
    expect(scoreGuess("تمممح", "تمساح")).toEqual([
      "correct", "correct", "absent", "absent", "correct",
    ]);
  });

  it("uses one stable answer for the same UTC day", () => {
    const early = wordOfDayGame(new Date("2026-12-17T01:00:00.000Z"));
    const late = wordOfDayGame(new Date("2026-12-17T23:59:00.000Z"));
    expect(early).toEqual(late);
  });

  it("shares the score against the six-attempt limit", () => {
    expect(shareText(1, [scoreGuess("مدرسة", "مدرسة")], true, "https://example.com"))
      .toContain("1/6");
  });
});
