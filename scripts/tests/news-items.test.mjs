import test from "node:test";
import assert from "node:assert/strict";
import { NEWS_ITEMS, getNewsItem, latestNewsItem, newsSitemapEntries } from "../../src/lib/newsItems.ts";
import { EN_NEWS } from "../../src/lib/enDesk.ts";

test("news catalogue is real, non-empty, and contains unique slugs", () => {
  assert.ok(NEWS_ITEMS.length >= 5);
  assert.ok(NEWS_ITEMS.every((item) => item && typeof item.slug === "string" && item.slug.length > 0));
  assert.equal(new Set(NEWS_ITEMS.map((item) => item.slug)).size, NEWS_ITEMS.length);
});

test("latest news entry and public sitemap exports are usable", () => {
  const newest = [...NEWS_ITEMS].sort((a, b) => (b.updatedDateIso || b.dateIso).localeCompare(a.updatedDateIso || a.dateIso))[0];
  assert.equal(latestNewsItem()?.slug, newest.slug);
  assert.equal(getNewsItem("us-midterms-2026-democrats-gains-nov")?.dateIso, "2026-11-04");
  assert.equal(newsSitemapEntries().length, NEWS_ITEMS.length);
  assert.ok(newsSitemapEntries().every((item) => item.path.startsWith("/news/")));
  const cop31 = NEWS_ITEMS.find((item) => item.slug === "cop31-overtime-climate-talks-2026");
  const cop31Sitemap = newsSitemapEntries().find((item) => item.path.endsWith(cop31?.slug || ""));
  assert.equal(cop31?.dateIso, "2026-11-21");
  assert.equal(cop31?.updatedDateIso, "2026-11-23");
  assert.equal(cop31Sitemap?.dateIso, cop31?.dateIso, "news sitemap must retain the original publication date");
});


test("25 November news has matching Arabic and English slugs, dates, source URLs and paragraph counts", () => {
  for (const slug of [
    "us-section-301-proposed-tariffs-14-economies-2026",
    "us-q3-gdp-pce-inflation-october-2026",
    "libya-benghazi-naval-officers-drone-attack-2026"
  ]) {
    const ar = getNewsItem(slug);
    const en = EN_NEWS.find((item) => item.slug === slug);
    assert.ok(ar, `missing Arabic news item: ${slug}`);
    assert.ok(en, `missing English news item: ${slug}`);
    assert.equal(ar.dateIso, "2026-11-25");
    assert.equal(en.date, "25 November 2026");
    assert.deepEqual(
      ar.sources.map((source) => source.href).sort(),
      (en.sources || []).map((source) => source.href).sort(),
      `${slug}: source URLs must match in both languages`
    );
    assert.equal(ar.paragraphs.length, en.body.length, `${slug}: paragraph counts must match`);
  }
});

test("26 November news has matching Arabic and English slugs, dates, source URLs and paragraph counts", () => {
  for (const slug of [
    "dr-congo-bundibugyo-ebola-outbreak-12021-cases-2026",
    "uk-net-migration-june-2026-77000",
    "taiwan-ntu-on-device-generative-ai-chips-2026",
    "south-korea-bok-rate-hike-growth-outlook-2026"
  ]) {
    const ar = getNewsItem(slug);
    const en = EN_NEWS.find((item) => item.slug === slug);
    assert.ok(ar, `missing Arabic news item: ${slug}`);
    assert.ok(en, `missing English news item: ${slug}`);
    assert.equal(ar.dateIso, "2026-11-26");
    assert.equal(en.date, "26 November 2026");
    assert.deepEqual(
      ar.sources.map((source) => source.href).sort(),
      (en.sources || []).map((source) => source.href).sort(),
      `${slug}: source URLs must match in both languages`
    );
    assert.equal(ar.paragraphs.length, en.body.length, `${slug}: paragraph counts must match`);
    assert.ok(ar.sources.length >= 2 && (en.sources || []).length >= 2);
  }
});

test("27 November FAO-WFP hunger outlook has matching Arabic and English facts and sources", () => {
  const slug = "fao-wfp-hunger-hotspots-2026-outlook";
  const ar = getNewsItem(slug);
  const en = EN_NEWS.find((item) => item.slug === slug);
  assert.ok(ar, "missing Arabic item");
  assert.ok(en, "missing English item");
  assert.equal(ar.dateIso, "2026-11-27");
  assert.equal(en.date, "27 November 2026");
  assert.equal(ar.paragraphs.length, 5);
  assert.equal(ar.paragraphs.length, en.body.length);
  assert.deepEqual(
    ar.sources.map((source) => source.href).sort(),
    (en.sources || []).map((source) => source.href).sort()
  );
  assert.equal(ar.sources.length, 2);
  assert.ok(ar.paragraphs.join(" ").includes("توقعات"));
  assert.ok(en.body.join(" ").includes("early-warning"));
  assert.ok(newsSitemapEntries().some((item) => item.path.endsWith(slug)));
});


test("27 November China market-support and France GDP briefings have bilingual source and date parity", () => {
  const entries = [
    {
      slug: "china-state-council-market-stabilization-funds-2026-11-27",
      official: "https://english.www.gov.cn/news/202611/27/content_WS6b091065c6d00ca5f9a0ea19.html",
      independent: "https://www.reuters.com/world/china-strengthen-defense-against-imported-risks-capital-markets-2026-11-27/",
      arTime: /06:32 UTC.*09:32/,
      enTime: /06:32 UTC.*09:32/,
      arCaveat: /لا يضمن ارتفاع السوق/,
      enCaveat: /does not guarantee market gains/i
    },
    {
      slug: "france-q3-gdp-insee-detailed-accounts-2026-11-27",
      official: "https://www.insee.fr/en/statistiques/9167414",
      independent: "https://www.reuters.com/markets/europe/french-economy-contracts-more-than-expected-third-quarter-2026-11-27/",
      arTime: /08:21 UTC.*11:21/,
      enTime: /08:21 UTC.*11:21/,
      arCaveat: /لا تُعرض هنا كتصنيف رسمي/,
      enCaveat: /rather than presenting it as INSEE's formal classification/i
    }
  ];
  for (const item of entries) {
    const ar = getNewsItem(item.slug);
    const en = EN_NEWS.find((entry) => entry.slug === item.slug);
    assert.ok(ar, "missing Arabic item: " + item.slug);
    assert.ok(en, "missing English item: " + item.slug);
    assert.equal(ar.dateIso, "2026-11-27");
    assert.equal(en.date, "27 November 2026");
    assert.equal(ar.paragraphs.length, item.paragraphCount || 5);
    assert.equal(ar.paragraphs.length, en.body.length);
    assert.deepEqual(
      ar.sources.map((source) => source.href).sort(),
      (en.sources || []).map((source) => source.href).sort()
    );
    assert.ok(ar.sources.some((source) => source.href === item.official));
    assert.ok(ar.sources.some((source) => source.href === item.independent));
    assert.match(ar.contextDateLabel, item.arTime);
    assert.match(en.contextDateLabel, item.enTime);
    assert.match(ar.description + " " + ar.paragraphs.join(" "), item.arCaveat);
    assert.match(en.dek + " " + en.body.join(" "), item.enCaveat);
    for (const [index, pattern] of (item.arParagraphs || []).entries()) {
      assert.match(ar.paragraphs[index], pattern);
    }
    for (const [index, pattern] of (item.enParagraphs || []).entries()) {
      assert.match(en.body[index], pattern);
    }
    assert.ok(newsSitemapEntries().some((entry) => entry.path.endsWith(item.slug)));
  }
});


test("28 November news has matching Arabic and English facts, source URLs and dates", () => {
  const entries = [
    {
      slug: "uk-dwp-cyberattack-services-outage-2026-11-28",
      dateLabel: /28 نوفمبر 2026/,
      enDate: "28 November 2026",
      paragraphCount: 6,
      updatedDateIso: "2026-11-29",
      arContext: /GOV\.UK.*27 نوفمبر.*29 نوفمبر/,
      enContext: /GOV\.UK.*27 November.*29 November/,
      sources: [
        "https://www.gov.uk/government/news/temporary-disruption-to-some-dwp-online-services",
        "https://www.reuters.com/business/finance/uk-pensions-department-says-it-was-targeted-cyberattack-2026-11-28/",
        "https://apnews.com/article/britain-cyberattack-welfare-pensions-department-dwp-7ea75dd0b1b54f2ec7242cb9b8fa6c1d",
        "https://www.theguardian.com/technology/2026/nov/29/uk-cyber-attack-risk-other-departments-dwp-hack",
      ],
      arCaveat: /لا يوجد دليل على تعرض البيانات الشخصية للاختراق/,
      enCaveat: /no evidence.*personal details had been compromised/i
    },
    {
      slug: "yemen-balhaf-cargo-ship-boarding-crew-safe-2026-11-28",
      dateLabel: /28 نوفمبر 2026/,
      enDate: "28 November 2026",
      sources: [
        "https://www.ukmto.org/-/media/ukmto/products/20261128-ukmto_warning_225_26.pdf",
        "https://www.reuters.com/world/middle-east/armed-group-boards-cargo-ship-off-yemen-takes-control-ukmto-says-2026-11-28/",
        "https://apnews.com/article/19eb404b1863bb84773a81a64eb307d1"
      ],
      arCaveat: /لم تُعلن هوية المنفذين/,
      enCaveat: /attackers have not been identified/i
    },
    {
      slug: "uganda-bundibugyo-mrna-ebola-phase1-trial-2026-11-28",
      dateLabel: /28 نوفمبر 2026/,
      enDate: "28 November 2026",
      sources: [
        "https://uvri.go.ug/news/africas-first-mrna-phase-i-bundibugyo-ebolavirus-vaccine-trial-launched-uganda-virus-research",
        "https://www.aljazeera.com/news/2026/11/28/uganda-starts-mrna-ebola-vaccine-trial-in-first-for-africa",
        "https://gna.org.gh/2026/11/uganda-launches-africas-1st-trial-of-mrna-vaccine-against-bundibugyo-ebola/"
      ],
      arCaveat: /لم تثبت الفعالية الوقائية بعد/,
      enCaveat: /protective efficacy has not yet been established/i
    },
    {
      slug: "itlos-argentina-uk-sea-lion-provisional-measures-2026-11-28",
      dateLabel: /28 نوفمبر 2026/,
      enDate: "28 November 2026",
      sources: [
        "https://www.itlos.org/fileadmin/itlos/documents/press_releases_english/PR_406_en.pdf",
        "https://www.itlos.org/fileadmin/itlos/documents/cases/37/Order_281126/C37_Order_28.11.2026_orig.pdf",
        "https://www.reuters.com/business/energy/international-court-rejects-argentinas-request-stop-uk-oil-activity-near-2026-11-28/",
        "https://apnews.com/article/britain-argentina-falklands-drilling-oil-0ebac77a05fb8933c371b7c898e80155"
      ],
      arCaveat: /لا يحسم السيادة أو الموضوع النهائي/,
      enCaveat: /does not settle sovereignty or the merits/i
    }
  ];
  for (const item of entries) {
    const ar = getNewsItem(item.slug);
    const en = EN_NEWS.find((entry) => entry.slug === item.slug);
    assert.ok(ar, "missing Arabic item: " + item.slug);
    assert.ok(en, "missing English item: " + item.slug);
    assert.equal(ar.dateIso, "2026-11-28");
    assert.match(ar.dateLabel, item.dateLabel);
    assert.equal(en.date, item.enDate);
    assert.equal(ar.paragraphs.length, item.paragraphCount || 5);
    assert.equal(ar.paragraphs.length, en.body.length);
    assert.deepEqual(ar.sources.map((source) => source.href).sort(), item.sources.slice().sort());
    assert.deepEqual((en.sources || []).map((source) => source.href).sort(), item.sources.slice().sort());
    assert.ok(ar.contextDateLabel?.includes("28 نوفمبر"), "Arabic context must show the 28 November date");
    assert.ok(en.contextDateLabel?.includes("28 November"), "English context must show the 28 November date");
    if (item.arContext) assert.match(ar.contextDateLabel, item.arContext);
    if (item.enContext) assert.match(en.contextDateLabel, item.enContext);
    if (item.updatedDateIso) {
      assert.equal(ar.updatedDateIso, item.updatedDateIso);
      assert.equal(en.updatedDateIso, item.updatedDateIso);
      assert.equal(ar.updatedDateLabel, "29 نوفمبر 2026");
      assert.equal(en.updatedDateLabel, "29 November 2026");
      assert.equal(newsSitemapEntries().find((entry) => entry.path.endsWith(item.slug))?.dateIso, ar.dateIso, "news sitemap must retain the original publication date");
      assert.match(ar.contextDateLabel, /آخر تحديث: 29 نوفمبر 2026/);
      assert.match(en.contextDateLabel, /last updated: 29 November 2026/);
    }
    assert.match(ar.description + " " + ar.paragraphs.join(" "), item.arCaveat);
    assert.match(en.dek + " " + en.body.join(" "), item.enCaveat);
    assert.ok(newsSitemapEntries().some((entry) => entry.path.endsWith(item.slug)));
  }
});

test("29 November news has matching Arabic and English facts, dates, sources and caveats", () => {
  const entries = [
    {
      slug: "spain-general-election-sigma-dos-survey-2026-11-29",
      arContext: "19:59 CET",
      enContext: "19:59 CET",
      eventTimes: ["19:08 UTC", "19:00 UTC", "20:00 UTC"],
      sources: [
        "https://www.rtve.es/noticias/20261129/elecciones-2026-sondeo-posibles-resultados/17319702.shtml",
        "https://www.reuters.com/world/europe/spains-right-appears-course-majority-election-survey-shows-2026-11-29/",
        "https://www.aljazeera.com/news/2026/11/29/exit-poll-puts-spains-conservatives-and-far-right-within-reach-of-majority",
        "https://www.interior.gob.es/opencms/es/detalle/articulo/Una-web-y-una-app-facilitaran-el-seguimiento-en-tiempo-real-de-los-resultados-electorales-del-29N/"
      ],
      arCaveat: /ليست نتائج رسمية/,
      enCaveat: /not official results/i,
      arMethod: /عينة عشوائية طبقية/,
      enMethod: /stratified random sample/i,
      arParagraphs: [/129–134/, /175 و184/],
      enParagraphs: [/129–134/, /175–184/]
    },
    {
      slug: "afghanistan-kunar-school-explosion-2026-11-29",
      arContext: "05:30 UTC",
      enContext: "05:30 UTC",
      sources: [
        "https://apnews.com/article/afghanistan-school-explosion-843fe51fe82d739eab076b2fbd4d8eb0",
        "https://www.unicef.org/press-releases/unicef-statement-explosion-near-school-kunar-province-afghanistanunicef-statement",
        "https://unama.unmissions.org/en/news/unama-saddened-by-reports-of-civilian-casualties-in-kunar-explosion"
      ],
      arCaveat: /سبب الانفجار لا يزال قيد التحقيق/,
      enCaveat: /cause remains under investigation/i
    },
    {
      slug: "myanmar-airstrikes-casualty-reports-2026-11-29",
      arContext: "08:21 UTC",
      enContext: "08:21 UTC",
      eventTimes: ["16:00", "19:50", "05:30 UTC", "09:30 UTC", "13:20 UTC"],
      sources: [
        "https://apnews.com/article/airstrikes-myanmar-military-school-wedding-civil-war-e4d4d09af55efd4dda796f193ec01cea",
        "https://www.reuters.com/world/asia-pacific/myanmar-military-strikes-kill-dozens-rakhine-kayah-states-residents-say-2026-11-29/",
        "https://www.afp.com/en/airstrikes-wedding-venue-other-sites-kill-least-30-myanmar"
      ],
      arCaveat: /لم تتمكن من التحقق مستقلاً/,
      enCaveat: /could not independently verify/i,
      arParagraphs: [/49 قتيلاً/, /16:00 و19:50/],
      enParagraphs: [/49 people and injured more than 90/, /4:00 p.m. and 7:50 p.m./]
    },
    {
      slug: "opec-plus-production-baselines-june-2027-2026-11-29",
      arContext: "08:28 UTC",
      enContext: "08:28 UTC",
      sources: [
        "https://www.opec.org/pr-detail/2063628-29-november-2026.html",
        "https://www.reuters.com/business/energy/opec-set-keep-oil-output-unchanged-iran-war-capacity-rifts-persist-2026-11-29/"
      ],
      arCaveat: /لم يحدد البيان رقماً جديداً للإنتاج/,
      enCaveat: /did not set new production figures/i
    }
  ];

  assert.deepEqual(NEWS_ITEMS.slice(0, 4).map((item) => item.slug), entries.map((item) => item.slug));
  assert.deepEqual(EN_NEWS.slice(0, 4).map((item) => item.slug), entries.map((item) => item.slug));

  for (const item of entries) {
    const ar = getNewsItem(item.slug);
    const en = EN_NEWS.find((entry) => entry.slug === item.slug);
    assert.ok(ar, "missing Arabic item: " + item.slug);
    assert.ok(en, "missing English item: " + item.slug);
    assert.equal(ar.dateIso, "2026-11-29");
    assert.equal(ar.dateLabel, "29 نوفمبر 2026");
    assert.equal(en.date, "29 November 2026");
    assert.equal(ar.paragraphs.length, 5);
    assert.equal(ar.paragraphs.length, en.body.length);
    assert.deepEqual(ar.sources.map((source) => source.href).sort(), item.sources.slice().sort());
    assert.deepEqual((en.sources || []).map((source) => source.href).sort(), item.sources.slice().sort());
    assert.ok(ar.contextDateLabel?.includes(item.arContext));
    assert.ok(en.contextDateLabel?.includes(item.enContext));
    if (item.arMethod) assert.match(ar.paragraphs[3], item.arMethod);
    if (item.enMethod) assert.match(en.body[3], item.enMethod);
    for (const time of item.eventTimes || []) {
      assert.ok(ar.contextDateLabel?.includes(time), "Arabic event time missing: " + time);
      assert.ok(en.contextDateLabel?.includes(time), "English event time missing: " + time);
    }
    assert.match(ar.description + " " + ar.paragraphs.join(" "), item.arCaveat);
    assert.match(en.dek + " " + en.body.join(" "), item.enCaveat);
    assert.ok(newsSitemapEntries().some((entry) => entry.path.endsWith(item.slug)));
  }
});


test("29 November music news has matching Arabic and English facts, dates and sources", () => {
  const slug = "mike-love-beach-boys-death-2026-11-29";
  const ar = getNewsItem(slug);
  const en = EN_NEWS.find((item) => item.slug === slug);
  assert.ok(ar, "missing Arabic Mike Love item");
  assert.ok(en, "missing English Mike Love item");
  assert.equal(ar.dateIso, "2026-11-29");
  assert.equal(ar.dateLabel, "29 نوفمبر 2026");
  assert.equal(en.date, "29 November 2026");
  assert.equal(ar.paragraphs.length, 5);
  assert.equal(ar.paragraphs.length, en.body.length);
  assert.deepEqual(ar.sources.map((source) => source.href).sort(), (en.sources || []).map((source) => source.href).sort());
  assert.ok(ar.contextDateLabel.includes("28 نوفمبر 2026"));
  assert.ok(en.contextDateLabel.includes("28 November 2026"));
  assert.match(ar.description + " " + ar.paragraphs.join(" "), /لم يُعلن سبب الوفاة/);
  assert.match(en.dek + " " + en.body.join(" "), /No cause of death was announced/i);
  assert.ok(ar.sources.some((source) => source.href.includes("apnews.com")));
  assert.ok(ar.sources.some((source) => source.href.includes("reuters.com")));
  assert.ok(newsSitemapEntries().some((entry) => entry.path.endsWith(slug)));
});
