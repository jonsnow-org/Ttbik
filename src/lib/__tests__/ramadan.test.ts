import { nextRamadan, ramadanTimetable, daysUntil, hoursLabel } from "../ramadan";
import { getPrayerCity } from "../prayerCities";

describe("Ramadan timetable", () => {
  it("finds Ramadan 1448 from late 2026 by the Umm al-Qura calendar", () => {
    const { hijriYear, days } = nextRamadan(new Date("2026-12-24T10:00:00Z"));
    expect(hijriYear).toBe(1448);
    expect(days.length).toBeGreaterThanOrEqual(29);
    expect(days.length).toBeLessThanOrEqual(30);
    expect(days[0].toISOString().slice(0, 10)).toBe("2027-02-08");
    expect(daysUntil(days[0], new Date("2026-12-24T10:00:00Z"))).toBe(46);
  });
  it("keeps the running Ramadan while it lasts", () => {
    const { hijriYear, days } = nextRamadan(new Date("2027-02-20T10:00:00Z"));
    expect(hijriYear).toBe(1448);
    expect(days[0].toISOString().slice(0, 10)).toBe("2027-02-08");
  });
  it("gives imsak 10 minutes before Fajr and a sensible fast in Damascus", () => {
    const city = getPrayerCity("damascus")!;
    const rows = ramadanTimetable(city, nextRamadan(new Date("2026-12-24T10:00:00Z")).days);
    expect(rows[0].imsak).toMatch(/^0[3-5]:\d\d$/);
    expect(rows[0].maghrib).toMatch(/^1[78]:\d\d$/);
    expect(rows[0].fastMinutes).toBeGreaterThan(11 * 60);
    expect(rows[0].fastMinutes).toBeLessThan(15 * 60);
    expect(hoursLabel(754)).toBe("12 س 34 د");
  });
  it("has the Syrian cities", () => {
    for (const s of ["aleppo", "homs", "hama", "latakia", "idlib", "deir-ez-zor", "tripoli"]) expect(getPrayerCity(s)).toBeTruthy();
  });
});
