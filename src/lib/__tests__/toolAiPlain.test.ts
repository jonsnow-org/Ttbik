import { plainToolText } from "@/lib/toolAi";

describe("plainToolText", () => {
  it("drops Markdown marks the tool pages would show literally", () => {
    expect(plainToolText("**التوصية:** اعتمد المنتج  \n## عنوان\nنص")).toBe("التوصية: اعتمد المنتج\nعنوان\nنص");
    expect(plainToolText("2 * 3 = 6")).toBe("2 * 3 = 6");
  });
});
