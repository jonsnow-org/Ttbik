import { createInvoice, isNowPaymentsConfigured, NOWPAYMENTS_PAY_CURRENCY } from "@/lib/nowpayments";

describe("NOWPayments invoice routing", () => {
  const keep = { ...process.env };
  const fetchMock = jest.spyOn(global, "fetch");

  beforeEach(() => {
    process.env.NOWPAYMENTS_API_KEY = "test-api-key";
    fetchMock.mockReset();
  });
  afterAll(() => {
    fetchMock.mockRestore();
  });
  afterEach(() => {
    process.env = { ...keep };
  });

  it("fixes every shared invoice to USDT on TRON", async () => {
    fetchMock.mockResolvedValueOnce({
      ok: true,
      json: async () => ({ invoice_url: "https://nowpayments.example/invoice/test" }),
    } as Response);
    expect(isNowPaymentsConfigured()).toBe(true);
    expect(NOWPAYMENTS_PAY_CURRENCY).toBe("usdttrc20");

    const result = await createInvoice({
      priceAmount: 12.5,
      orderId: "TEST-ORDER",
      orderDescription: "Test order",
      ipnCallbackUrl: "https://example.test/ipn",
      successUrl: "https://example.test/success",
      cancelUrl: "https://example.test/cancel",
    });
    expect(result).toEqual({ ok: true, invoiceUrl: "https://nowpayments.example/invoice/test" });
    const [, init] = fetchMock.mock.calls[0];
    const body = JSON.parse(String(init?.body));
    expect(body).toMatchObject({
      price_amount: 12.5,
      price_currency: "usd",
      pay_currency: "usdttrc20",
      order_id: "TEST-ORDER",
    });
  });

  it("surfaces provider errors instead of silently creating a different-coin invoice", async () => {
    fetchMock.mockResolvedValueOnce({
      ok: false,
      json: async () => ({ message: "Currency is disabled" }),
    } as Response);
    const result = await createInvoice({
      priceAmount: 5,
      orderId: "TEST-FAILED",
      orderDescription: "Test",
      ipnCallbackUrl: "https://example.test/ipn",
      successUrl: "https://example.test/success",
      cancelUrl: "https://example.test/cancel",
    });
    expect(result).toEqual({ ok: false, error: "Currency is disabled" });
    expect(JSON.parse(String(fetchMock.mock.calls[0][1]?.body)).pay_currency).toBe("usdttrc20");
  });
});
