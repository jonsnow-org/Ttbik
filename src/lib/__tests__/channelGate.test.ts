import { passesChannelGate } from "@/lib/tgMember";

describe("channel gate shared by Athar and Zenobia", () => {
  const fail = (description: string) => () => Promise.reject({ description });

  it("follows Telegram's answer about membership", async () => {
    expect(await passesChannelGate(async () => ({ status: "member" }))).toBe(true);
    expect(await passesChannelGate(async () => ({ status: "restricted", is_member: true }))).toBe(true);
    expect(await passesChannelGate(async () => ({ status: "left" }))).toBe(false);
    expect(await passesChannelGate(fail("Bad Request: PARTICIPANT_ID_INVALID"))).toBe(false);
  });

  it("locks nobody out when the bot cannot check", async () => {
    expect(await passesChannelGate(fail("Bad Request: member list is inaccessible"))).toBe(true);
    expect(await passesChannelGate(fail("Forbidden: bot is not a member of the channel chat"))).toBe(true);
    expect(await passesChannelGate(fail("Bad Request: chat not found"))).toBe(true);
  });
});
