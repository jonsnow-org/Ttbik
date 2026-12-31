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
  assert.equal(ar.paragraphs.length, 6);
  assert.equal(ar.paragraphs.length, en.body.length);
  assert.deepEqual(
    ar.sources.map((source) => source.href).sort(),
    (en.sources || []).map((source) => source.href).sort()
  );
  assert.equal(ar.sources.length, 6);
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
    assert.equal(ar.paragraphs.length, 5);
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
    assert.ok(newsSitemapEntries().some((entry) => entry.path.endsWith(item.slug)));
  }
});


test("28 November news has matching Arabic and English facts, source URLs and dates", () => {
  const entries = [
    {
      slug: "uk-dwp-cyberattack-services-outage-2026-11-28",
      dateLabel: /28 نوفمبر 2026/,
      enDate: "28 November 2026",
      sources: [
        "https://www.gov.uk/government/news/temporary-disruption-to-some-dwp-online-services",
        "https://www.reuters.com/business/finance/uk-pensions-department-says-it-was-targeted-cyberattack-2026-11-28/",
        "https://apnews.com/article/britain-cyberattack-welfare-pensions-department-dwp-7ea75dd0b1b54f2ec7242cb9b8fa6c1d"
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
    assert.equal(ar.paragraphs.length, 5);
    assert.equal(ar.paragraphs.length, en.body.length);
    assert.deepEqual(ar.sources.map((source) => source.href).sort(), item.sources.slice().sort());
    assert.deepEqual((en.sources || []).map((source) => source.href).sort(), item.sources.slice().sort());
    assert.ok(ar.contextDateLabel?.includes("28 نوفمبر"), "Arabic context must show the 28 November date");
    assert.ok(en.contextDateLabel?.includes("28 November"), "English context must show the 28 November date");
    assert.match(ar.description + " " + ar.paragraphs.join(" "), item.arCaveat);
    assert.match(en.dek + " " + en.body.join(" "), item.enCaveat);
    assert.ok(newsSitemapEntries().some((entry) => entry.path.endsWith(item.slug)));
  }
});


test("2 December 2026 UAE Quad withdrawal is bilingual, source-matched and separates announcement from publication time", () => {
  const slug = "uae-quad-sudan-withdrawal-2026-12-02";
  const ar = getNewsItem(slug);
  const en = EN_NEWS.find((item) => item.slug === slug);
  assert.ok(ar, "missing Arabic UAE withdrawal item");
  assert.ok(en, "missing English UAE withdrawal item");
  assert.equal(ar.dateIso, "2026-12-02");
  assert.equal(ar.dateLabel, "2 ديسمبر 2026");
  assert.equal(en.date, "2 December 2026");
  assert.equal(ar.paragraphs.length, 5);
  assert.equal(ar.paragraphs.length, en.body.length);
  assert.deepEqual(ar.sources.map((source) => source.href).sort(), (en.sources || []).map((source) => source.href).sort());
  for (const domain of ["mofa.gov.ae/mediahub/news/2026/12/2/uae-sudan","mofa.gov.ae/en/MediaHub/News/2026/12/2/uae-Sudan","reuters.com/world/middle-east/uae-withdraws-quad-grouping-set-up-end-war-sudan-2026-12-02","apnews.com/article/sudan-war-rsf-united-arab-emirates-us-51875c3eaf00c36b7ec17e75d6cc60e4"]) {
    assert.ok(ar.sources.some((source) => source.href.includes(domain)), "missing source " + domain);
  }
  assert.deepEqual(ar.contextDateLabel.match(/\d+/g), en.contextDateLabel.match(/\d+/g));
  assert.match(ar.contextDateLabel, /08:20 UTC \(11:20/);
  assert.match(en.contextDateLabel, /08:20 UTC \(11:20/);
  assert.match(ar.paragraphs.join(" "), /بأثر فوري/);
  assert.match(en.body.join(" "), /effective immediately/i);
  assert.match(ar.paragraphs.join(" "), /تنفي أبوظبي الاتهامات بتقديم دعم لقوات الدعم السريع/);
  assert.match(en.body.join(" "), /The UAE denies the allegations that it has supported the Rapid Support Forces/i);
  assert.doesNotMatch(ar.paragraphs.join(" "), /لأي طرف/);
  assert.doesNotMatch(en.body.join(" "), /either side/i);
  assert.ok(newsSitemapEntries().some((item) => item.path.endsWith(slug)));
});

test("2 December 2026 NICE CaRi-Heart guidance is bilingual, source-matched and preserves its clinical limits", () => {
  const slug = "nice-cari-heart-htg788-ai-cardiac-risk-2026-12-02";
  const ar = getNewsItem(slug);
  const en = EN_NEWS.find((item) => item.slug === slug);
  assert.ok(ar, "missing Arabic CaRi-Heart item");
  assert.ok(en, "missing English CaRi-Heart item");
  assert.equal(ar.dateIso, "2026-12-02");
  assert.equal(ar.dateLabel, "2 ديسمبر 2026");
  assert.equal(en.date, "2 December 2026");
  assert.equal(ar.paragraphs.length, 5);
  assert.equal(ar.paragraphs.length, en.body.length);
  assert.deepEqual(ar.sources.map((source) => source.href).sort(), (en.sources || []).map((source) => source.href).sort());
  assert.ok(ar.sources.some((source) => source.href === "https://www.nice.org.uk/guidance/htg788"));
  assert.match(ar.contextDateLabel, /00:01.*03:01/);
  assert.match(en.contextDateLabel, /00:01.*03:01/);
  assert.match(ar.paragraphs.join(" "), /لا يُظهر التصوير مرضاً انسدادياً/);
  assert.match(en.body.join(" "), /CTCA does not show obstructive CAD/i);
  assert.doesNotMatch(ar.paragraphs.join(" "), /30 و80|50%/);
  assert.doesNotMatch(en.body.join(" "), /30 to 80|50%/);
  assert.match(ar.paragraphs.join(" "), /ثلاث سنوات/);
  assert.match(en.body.join(" "), /three-year evidence-generation period/i);
  assert.match(ar.paragraphs.join(" "), /لا يوجد دليل مباشر/);
  assert.match(en.body.join(" "), /no direct evidence/i);
  assert.match(ar.paragraphs.join(" "), /لا يجوز استخدام النتيجة المنخفضة/);
  assert.match(en.body.join(" "), /must not be used to stop or reduce preventive treatment/i);
  assert.ok(newsSitemapEntries().some((item) => item.path.endsWith(slug)));
});


test("2 December 2026 Gaza winter storm report is bilingual and attributes preliminary shelter estimates", () => {
  const slug = "gaza-winter-storm-flooding-shelters-hospitals-2026-12-02";
  const ar = getNewsItem(slug);
  const en = EN_NEWS.find((item) => item.slug === slug);
  assert.ok(ar, "missing Arabic Gaza storm item");
  assert.ok(en, "missing English Gaza storm item");
  assert.equal(ar.dateIso, "2026-12-02");
  assert.equal(ar.dateLabel, "2 ديسمبر 2026");
  assert.equal(en.date, "2 December 2026");
  assert.equal(ar.paragraphs.length, 5);
  assert.equal(ar.paragraphs.length, en.body.length);
  assert.deepEqual(ar.sources.map((source) => source.href).sort(), (en.sources || []).map((source) => source.href).sort());
  for (const href of [
    "https://www.reuters.com/business/environment/heavy-rain-floods-tents-hospitals-war-battered-gaza-2026-12-02/",
    "https://www.aljazeera.com/news/2026/12/2/winter-storm-exposes-gazas-fragile-shelters-risks-meningitis-outbreak",
    "https://www.unicef.org/sop/stories/how-unicef-helping-children-gaza-strip-survive-winter",
  ]) assert.ok(ar.sources.some((source) => source.href === href), "missing source " + href);
  assert.match(ar.contextDateLabel, /13:41 UTC \(16:41/);
  assert.match(en.contextDateLabel, /13:41 UTC \(16:41/);
  assert.match(ar.paragraphs.join(" "), /أكثر من 20 ألف خيمة/);
  assert.match(en.body.join(" "), /more than 20,000 tents/);
  assert.match(ar.paragraphs.join(" "), /المكتب الإعلامي الحكومي/);
  assert.match(en.body.join(" "), /Government Media Office estimated/i);
  assert.match(ar.paragraphs.join(" "), /ليس تأكيداً لانتشار وبائي جديد/);
  assert.match(en.body.join(" "), /not confirmation of a new outbreak/i);
  assert.match(ar.paragraphs.join(" "), /1.4 مليون شخص/);
  assert.match(en.body.join(" "), /1.4 million people/);
  assert.ok(newsSitemapEntries().some((item) => item.path.endsWith(slug)));
});

test("3 December post-quantum cryptography coverage preserves the two distinct US assessments in both languages", () => {
  const slug = "post-quantum-cryptography-ai-discoveries-2026-12-03";
  const ar = getNewsItem(slug);
  const en = EN_NEWS.find((item) => item.slug === slug);
  assert.ok(ar, "missing Arabic post-quantum item");
  assert.ok(en, "missing English post-quantum item");
  assert.equal(ar.dateIso, "2026-12-03");
  assert.equal(ar.dateLabel, "3 ديسمبر 2026");
  assert.equal(en.date, "3 December 2026");
  assert.equal(ar.updatedDateIso, "2026-12-06");
  assert.equal(en.updatedDateIso, "2026-12-06");
  assert.equal(ar.updatedDateLabel, "6 ديسمبر 2026");
  assert.equal(en.updatedDateLabel, "6 December 2026");
  assert.equal(ar.paragraphs.length, 6);
  assert.equal(ar.paragraphs.length, en.body.length);
  assert.deepEqual(
    ar.sources.map((source) => source.href).sort(),
    (en.sources || []).map((source) => source.href).sort()
  );
  assert.ok(ar.sources.some((source) => source.href.includes("nsa.gov/Press-Room/Press-Releases-Statements/Press-Release-View/Article/4662430")));
  assert.ok(ar.sources.some((source) => source.href.includes("nsa.gov/Press-Room/Press-Releases-Statements/Press-Release-View/Article/4662453")));
  assert.ok(ar.sources.some((source) => source.href.includes("investing.com/news/stock-market-news/openai-anthropic-speed-up-efforts-to-prevent-cryptography-attacks")));
  assert.ok(ar.sources.some((source) => source.href.includes("openai.com/index/joint-statement-recent-advances-cryptography")));
  assert.ok(ar.sources.some((source) => source.href.includes("anthropic.com/news/joint-statement-cryptography")));
  assert.ok(ar.sources.some((source) => source.href.includes("whitehouse.gov/wp-content/uploads/2026/12/Encryption-Statement.pdf")));
  assert.match(ar.paragraphs.join(" "), /لا يرى.*تهديداً فورياً واسع النطاق/);
  assert.match(en.body.join(" "), /did not present an immediate and widespread threat/i);
  assert.match(ar.paragraphs.join(" "), /لا تثبت البيانات أن RSA.*قد كُسرت عملياً/);
  assert.match(en.body.join(" "), /do not establish that RSA.*has been practically broken/i);
  assert.match(ar.paragraphs.join(" "), /النصف الأول من 2027/);
  assert.match(en.body.join(" "), /first half of 2027/);
  assert.match(ar.paragraphs.join(" "), /لم تنشرا طرق الاكتشاف/);
  assert.match(en.body.join(" "), /did not publish their methods/);
  assert.match(ar.contextDateLabel, /آخر تحديث: 6 ديسمبر 2026/);
  assert.match(en.contextDateLabel, /last updated: 6 December 2026/);
  assert.ok(newsSitemapEntries().some((entry) => entry.path.endsWith(slug)));
});



test("17 December House veto-override update has matching Arabic and English facts, dates and sources", () => {
  const slug = "us-house-overrides-epstein-veto-senate-vote-2026-12-17";
  const ar = getNewsItem(slug);
  const en = EN_NEWS.find((item) => item.slug === slug);
  assert.ok(ar, "missing Arabic item");
  assert.ok(en, "missing English item");
  assert.equal(ar.dateIso, "2026-12-17");
  assert.equal(ar.dateLabel, "17 ديسمبر 2026");
  assert.equal(en.date, "17 December 2026");
  assert.equal(ar.paragraphs.length, 5);
  assert.equal(ar.paragraphs.length, en.body.length);
  assert.deepEqual(
    ar.sources.map((source) => source.href).sort(),
    (en.sources || []).map((source) => source.href).sort()
  );
  assert.ok(ar.sources.some((source) => source.href === "https://clerk.house.gov/Votes/2026379"));
  assert.ok(ar.sources.some((source) => source.href === "https://www.dailypress.senate.gov/thursday-december-17-2026/"));
  assert.ok(ar.sources.some((source) => source.href === "https://www.whitehouse.gov/briefings-statements/2026/12/congressional-bill-h-r-185-vetoed/"));
  assert.ok(ar.sources.some((source) => source.href === "https://www.theguardian.com/us-news/live/2026/dec/17/donald-trump-vote-epstein-files-congress-reaction-howard-lutnick-ai-latest-news-updates"));
  assert.ok(ar.sources.some((source) => source.href === "https://www.bbc.com/news/articles/c6x2wvzz2ez1o"));
  assert.ok(ar.sources.some((source) => source.href === "https://apnews.com/article/de06349c70ec020b657821abf48e9105"));
  assert.match(ar.contextDateLabel, /22:03/);
  assert.match(en.contextDateLabel, /22:03/);
  assert.match(ar.contextDateLabel, /آخر تحديث تحريري/);
  assert.match(en.contextDateLabel, /Editorial update/);
  assert.ok(ar.paragraphs.join(" ").includes("415 صوتاً"));
  assert.ok(en.body.join(" ").includes("415 in favour"));
  assert.ok(ar.paragraphs.join(" ").includes("98 صوتاً مقابل صوت واحد"));
  assert.ok(en.body.join(" ").includes("98–1"));
  assert.ok(newsSitemapEntries().some((item) => item.path.endsWith(slug)));
});

test("15 December South Korea AI for All launch is bilingual, source-aligned and keeps the performance/free-service caveats", () => {
  const slug = "south-korea-ai-for-all-agents-launch-2026-12-15";
  const ar = getNewsItem(slug);
  const en = EN_NEWS.find((item) => item.slug === slug);
  assert.ok(ar, "missing Arabic launch report");
  assert.ok(en, "missing English launch report");
  assert.equal(ar.dateIso, "2026-12-15");
  assert.equal(en.date, "15 December 2026");
  assert.equal(ar.paragraphs.length, 6);
  assert.equal(ar.paragraphs.length, en.body.length);
  assert.deepEqual(
    ar.sources.map((source) => source.href).sort(),
    (en.sources || []).map((source) => source.href).sort()
  );
  assert.ok(ar.sources.some((source) => source.href.includes("en.yna.co.kr/view/AEN20261215001300320")));
  assert.ok(ar.sources.some((source) => source.href.includes("reuters.com/business/media-telecom/south-korea-launch-free-homegrown-ai-service")));
  assert.ok(ar.sources.some((source) => source.href.includes("youtube.com/watch?v=4x0XYXGqAAU")));
  assert.ok(ar.sources.some((source) => source.href.includes("msit.go.kr/eng/bbs/view.do")));
  assert.match(ar.contextDateLabel, /01:00 UTC.*04:00/);
  assert.match(en.contextDateLabel, /01:00 UTC.*04:00/);
  assert.match(ar.paragraphs.join(" "), /تقييماتها الداخلية/);
  assert.match(en.body.join(" "), /internal evaluations/);
  assert.match(ar.paragraphs.join(" "), /بعض الخدمات المتخصصة.*مدفوعة/);
  assert.match(en.body.join(" "), /specialised services.*may be monetised/i);
  assert.match(ar.paragraphs.join(" "), /اضطرابات مؤقتة/);
  assert.match(en.body.join(" "), /temporary disruptions/i);
  assert.match(ar.paragraphs.join(" "), /مقياسان مختلفان/);
  assert.match(en.body.join(" "), /different measures/i);
  assert.match(ar.paragraphs.join(" "), /170 ملياراً للبنية التحتية/);
  assert.match(en.body.join(" "), /170 billion won for infrastructure/i);
  assert.match(ar.paragraphs.join(" "), /خارج كوريا/);
  assert.match(en.body.join(" "), /outside South Korea/);
  assert.ok(newsSitemapEntries().some((entry) => entry.path.endsWith(slug)));
});

test("15 December ESA space-exploration resolution is bilingual and distinguishes preparation from full approval", () => {
  const slug = "esa-space-exploration-resolution-2026-12-15";
  const ar = getNewsItem(slug);
  const en = EN_NEWS.find((item) => item.slug === slug);
  assert.ok(ar, "missing Arabic ESA report");
  assert.ok(en, "missing English ESA report");
  assert.equal(ar.dateIso, "2026-12-15");
  assert.equal(en.date, "15 December 2026");
  assert.equal(ar.paragraphs.length, 6);
  assert.equal(ar.paragraphs.length, en.body.length);
  assert.deepEqual(
    ar.sources.map((source) => source.href).sort(),
    (en.sources || []).map((source) => source.href).sort()
  );
  assert.ok(ar.sources.some((source) => source.href.includes("esa.int/articles/esa-member-states")));
  assert.ok(ar.sources.some((source) => source.href.includes("reuters.com/business/aerospace-defense/esa-chief")));
  assert.ok(ar.sources.some((source) => source.href.includes("admin.ch/en/newnsb/")));
  assert.match(ar.contextDateLabel, /15 ديسمبر 2026.*روما/);
  assert.match(en.contextDateLabel, /15 December 2026.*Rome/);
  assert.match(ar.paragraphs.join(" "), /260 مليون يورو/);
  assert.match(en.body.join(" "), /€260 million/);
  assert.match(ar.paragraphs.join(" "), /100 مليون يورو.*100 مليون يورو.*60 مليون يورو/);
  assert.match(en.body.join(" "), /€100 million.*€100 million.*€60 million/);
  assert.match(ar.paragraphs.join(" "), /لا يوافق على برنامج تطوير كامل/);
  assert.match(en.body.join(" "), /does not approve a complete development programme/i);
  assert.match(ar.paragraphs.join(" "), /إعادة توزيع لأموال استكشاف موجودة/);
  assert.match(en.body.join(" "), /reallocation of existing exploration funds/i);
  assert.ok(newsSitemapEntries().some((entry) => entry.path.endsWith(slug)));
});

test("16 December OpenAI Foundation grants and Bhutan malaria certification are bilingual, source-aligned and preserve limitations", () => {
  for (const [slug, expectedParagraphs] of [
    ["openai-foundation-200m-tb-newborn-health-grants-2026-12-16", 5],
    ["bhutan-who-malaria-free-certification-2026-12-16", 5]
  ]) {
    const ar = getNewsItem(slug);
    const en = EN_NEWS.find((item) => item.slug === slug);
    assert.ok(ar, `missing Arabic item: ${slug}`);
    assert.ok(en, `missing English item: ${slug}`);
    assert.equal(ar.dateIso, "2026-12-16");
    assert.equal(en.date, "16 December 2026");
    assert.equal(ar.paragraphs.length, expectedParagraphs);
    assert.equal(ar.paragraphs.length, en.body.length);
    assert.deepEqual(
      ar.sources.map((source) => source.href).sort(),
      (en.sources || []).map((source) => source.href).sort()
    );
    assert.equal(ar.sources.length, 2);
    assert.ok(newsSitemapEntries().some((entry) => entry.path.endsWith(slug)));
  }
  const openaiAr = getNewsItem("openai-foundation-200m-tb-newborn-health-grants-2026-12-16");
  const openaiEn = EN_NEWS.find((item) => item.slug === "openai-foundation-200m-tb-newborn-health-grants-2026-12-16");
  assert.match(openaiAr.contextDateLabel, /14:00 UTC.*17:00/);
  assert.match(openaiEn.contextDateLabel, /14:00 UTC.*17:00/);
  assert.match(openaiAr.paragraphs.join(" "), /200 مليون دولار/);
  assert.match(openaiEn.body.join(" "), /\$200 million/);
  assert.match(openaiAr.paragraphs.join(" "), /صور وجوه.*25 ألف طفل/);
  assert.match(openaiEn.body.join(" "), /facial images.*25,000 children/);
  assert.match(openaiAr.paragraphs.join(" "), /ليست دليلاً على تحقق نتائج علاجية/);
  assert.match(openaiEn.body.join(" "), /not evidence that clinical or diagnostic benefits have already been achieved/);

  const bhutanAr = getNewsItem("bhutan-who-malaria-free-certification-2026-12-16");
  const bhutanEn = EN_NEWS.find((item) => item.slug === "bhutan-who-malaria-free-certification-2026-12-16");
  assert.match(bhutanAr.contextDateLabel, /نوفمبر 2021.*لا تاريخ الشهادة/);
  assert.match(bhutanEn.contextDateLabel, /November 2021.*not the certification/);
  assert.match(bhutanAr.paragraphs.join(" "), /ثلاث سنوات متتالية/);
  assert.match(bhutanEn.body.join(" "), /three consecutive years/);
  assert.match(bhutanAr.paragraphs.join(" "), /الحالات المستوردة/);
  assert.match(bhutanEn.body.join(" "), /imported cases remain possible/);
});


test("21 December South Sudan IPC update preserves the original date and has bilingual parity", () => {
  const slug = "fao-wfp-hunger-hotspots-2026-outlook";
  const ar = getNewsItem(slug);
  const en = EN_NEWS.find((item) => item.slug === slug);
  assert.ok(ar, "missing Arabic update");
  assert.ok(en, "missing English update");
  assert.equal(ar.dateIso, "2026-11-27", "original publication date must remain stable");
  assert.equal(en.date, "27 November 2026", "English original publication date must remain stable");
  assert.equal(ar.updatedDateIso, "2026-12-21");
  assert.equal(en.updatedDateIso, "2026-12-21");
  assert.equal(ar.paragraphs.length, en.body.length);
  assert.deepEqual(
    ar.sources.map((source) => source.href).sort(),
    (en.sources || []).map((source) => source.href).sort()
  );
  assert.ok(ar.paragraphs.join(" ").includes("ليس إعلاناً"));
  assert.ok(en.dek.includes("not a declaration"));
  assert.ok(ar.sources.some((source) => source.href.includes("ipcinfo.org")));
});


test("21 December NASA EXCITE launch separates event and publication dates in both languages", () => {
  const slug = "nasa-excite-antarctic-balloon-flight-2026-12-19";
  const ar = getNewsItem(slug);
  const en = EN_NEWS.find((item) => item.slug === slug);
  assert.ok(ar);
  assert.ok(en);
  assert.equal(ar.dateIso, "2026-12-21");
  assert.equal(en.date, "21 December 2026");
  assert.equal(ar.paragraphs.length, en.body.length);
  assert.deepEqual(
    ar.sources.map((source) => source.href).sort(),
    (en.sources || []).map((source) => source.href).sort()
  );
  assert.ok(ar.contextDateLabel.includes("19 ديسمبر 2026"));
  assert.ok(en.contextDateLabel.includes("19 December 2026"));
  assert.ok(ar.paragraphs.join(" ").includes("لم تعرض"));
  assert.ok(en.body.join(" ").includes("did not report scientific findings"));
  assert.ok(ar.sources.some((source) => source.href.includes("nasa.gov")));
});

test("22 December US AI-chip export-control vote is bilingual, source-aligned and not mislabelled as enacted", () => {
  const slug = "us-congress-ai-chip-export-controls-s6088-2026-12-22";
  const ar = getNewsItem(slug);
  const en = EN_NEWS.find((item) => item.slug === slug);
  assert.ok(ar, "missing Arabic report");
  assert.ok(en, "missing English report");
  assert.equal(ar.dateIso, "2026-12-22");
  assert.equal(en.date, "22 December 2026");
  assert.equal(ar.paragraphs.length, en.body.length);
  assert.deepEqual(
    ar.sources.map((source) => source.href).sort(),
    (en.sources || []).map((source) => source.href).sort()
  );
  assert.match(ar.contextDateLabel, /21:34 UTC.*00:34 إسطنبول/);
  assert.match(en.contextDateLabel, /21:34 UTC.*00:34 Istanbul/);
  assert.match(ar.paragraphs.join(" "), /331 صوتاً/);
  assert.match(en.body.join(" "), /331 votes to none/);
  assert.match(ar.paragraphs.join(" "), /لا ينبغي وصفه بأنه قانون نافذ/);
  assert.match(en.dek, /had not yet become law/);
  assert.ok(ar.sources.some((source) => source.href.includes("clerk.house.gov")));
  assert.ok(ar.sources.some((source) => source.href.includes("govinfo.gov")));
  assert.ok(ar.sources.some((source) => source.href.includes("apnews.com")));
  assert.ok(newsSitemapEntries().some((entry) => entry.path.endsWith(slug)));
});


test("23 December Kenya Bundibugyo Ebola update has bilingual dates, sources and regional caveat", () => {
  const slug = "kenya-bundibugyo-ebola-outbreak-over-2026-12-23";
  const ar = getNewsItem(slug);
  const en = EN_NEWS.find((item) => item.slug === slug);
  assert.ok(ar, "missing Arabic Kenya Ebola item");
  assert.ok(en, "missing English Kenya Ebola item");
  assert.equal(ar.dateIso, "2026-12-23");
  assert.equal(en.date, "23 December 2026");
  assert.equal(ar.paragraphs.length, 5);
  assert.equal(ar.paragraphs.length, en.body.length);
  assert.deepEqual(
    ar.sources.map((source) => source.href).sort(),
    (en.sources || []).map((source) => source.href).sort()
  );
  assert.ok(ar.sources.some((source) => source.href === "https://www.afro.who.int/countries/kenya/news/kenya-completes-42-days-no-new-ebola-cases"));
  assert.ok(ar.sources.some((source) => source.href === "https://www.reuters.com/business/healthcare-pharmaceuticals/kenya-declares-end-ebola-outbreak-after-42-day-countdown-2026-12-23/"));
  assert.ok(ar.sources.some((source) => source.href === "https://www.health.go.ke/kenya-officially-declares-end-ebola-bundibugyo-outbreak"));
  assert.match(ar.contextDateLabel, /15:38/);
  assert.match(en.contextDateLabel, /15:38/);
  assert.match(ar.contextDateLabel, /05:57 UTC.*08:57/);
  assert.match(en.contextDateLabel, /05:57 UTC.*08:57/);
  assert.match(ar.description + " " + ar.paragraphs.join(" "), /جمهورية الكونغو الديمقراطية/);
  assert.match(en.dek + " " + en.body.join(" "), /Democratic Republic of the Congo/);
  assert.ok(newsSitemapEntries().some((item) => item.path.endsWith(slug)));
});


test("23 December Sudan Blue Nile displacement update has matching bilingual figures, dates and sources", () => {
  const slug = "sudan-blue-nile-displacement-378439-2026-12-23";
  const ar = getNewsItem(slug);
  const en = EN_NEWS.find((item) => item.slug === slug);
  assert.ok(ar, "missing Arabic Sudan displacement item");
  assert.ok(en, "missing English Sudan displacement item");
  assert.equal(ar.dateIso, "2026-12-23");
  assert.equal(en.date, "23 December 2026");
  assert.equal(ar.paragraphs.length, 5);
  assert.equal(ar.paragraphs.length, en.body.length);
  assert.deepEqual(
    ar.sources.map((source) => source.href).sort(),
    (en.sources || []).map((source) => source.href).sort()
  );
  assert.ok(ar.sources.some((source) => source.href === "https://news.un.org/en/story/2026/12/1169061"));
  assert.ok(ar.sources.some((source) => source.href === "https://h.aa.com.tr/en/middle-east/over-378-000-displaced-amid-escalating-insecurity-in-sudan-s-blue-nile-state-un/4168919"));
  assert.ok(ar.sources.some((source) => source.href === "https://dtm.iom.int/reports/dtm-focused-flash-alert-blue-nile-state-update-007"));
  assert.ok(ar.sources.some((source) => source.href === "https://reliefweb.int/report/sudan/dtm-sudan-focused-flash-alert-blue-nile-state-update-007-publication-date-22-december-2026"));
  assert.match(ar.contextDateLabel, /IOM DTM Update 007.*22 ديسمبر.*ReliefWeb.*23 ديسمبر/);
  assert.match(en.contextDateLabel, /IOM DTM Update 007.*22 December.*ReliefWeb.*23 December/);
  assert.match(ar.description + " " + ar.paragraphs.join(" "), /378,439/);
  assert.match(en.dek + " " + en.body.join(" "), /378,439/);
  assert.match(ar.contextDateLabel, /11 يناير.*12 ديسمبر/);
  assert.match(en.contextDateLabel, /11 January.*12 December/);
  assert.match(ar.description, /ليس إجمالي النازحين في السودان كله/);
  assert.match(en.dek, /not Sudan's nationwide displacement total/);
  assert.ok(newsSitemapEntries().some((item) => item.path.endsWith(slug)));
});


test("27 December SK hynix HBM4E update has matched Arabic and English dates, sources and caveats", () => {
  const slug = "sk-hynix-hbm4e-mass-production-2026-12-27";
  const ar = getNewsItem(slug);
  const en = EN_NEWS.find((item) => item.slug === slug);
  assert.ok(ar, "missing Arabic HBM4E item");
  assert.ok(en, "missing English HBM4E item");
  assert.equal(ar.dateIso, "2026-12-27");
  assert.equal(en.date, "27 December 2026");
  assert.equal(ar.paragraphs.length, 4);
  assert.equal(ar.paragraphs.length, en.body.length);
  assert.deepEqual(
    ar.sources.map((source) => source.href).sort(),
    (en.sources || []).map((source) => source.href).sort()
  );
  assert.equal(ar.sources.length, 2);
  assert.ok(ar.description.includes("تنسب الشركة"));
  assert.ok(en.dek.includes("The company reports"));
  assert.ok(ar.paragraphs.join(" ").includes("لم تحدد المصادر موقع مصنع الإنتاج"));
  assert.ok(en.body.join(" ").includes("did not identify the manufacturing plant"));
  assert.ok(newsSitemapEntries().some((item) => item.path.endsWith(slug)));
});

test("25 December Pope Leo XIV message keeps the event, separate homily and bilingual timestamps aligned", () => {
  const slug = "pope-leo-xiv-christmas-message-2026-12-25";
  const ar = getNewsItem(slug);
  const en = EN_NEWS.find((item) => item.slug === slug);
  assert.ok(ar, "missing Arabic Pope Leo Christmas item");
  assert.ok(en, "missing English Pope Leo Christmas item");
  assert.equal(ar.dateIso, "2026-12-25");
  assert.equal(en.date, "25 December 2026");
  assert.equal(ar.paragraphs.length, 5);
  assert.equal(ar.paragraphs.length, en.body.length);
  assert.deepEqual(
    ar.sources.map((source) => source.href).sort(),
    (en.sources || []).map((source) => source.href).sort()
  );
  assert.ok(ar.sources.some((source) => source.href === "https://www.vatican.va/content/leo-xiv/en/messages/urbi/documents/20261225-urbi-et-orbi-natale.html"));
  assert.ok(ar.sources.some((source) => source.href === "https://press.vatican.va/content/leo-xiv/en/events/event.dir.html/content/vaticanevents/en/2026/12/25/urbi-et-orbi-natale.html"));
  assert.ok(ar.sources.some((source) => source.href.includes("reuters.com/world/europe/pope-leo-sounds-alarm")));
  assert.ok(ar.sources.some((source) => source.href.startsWith("https://apnews.com/article/")));
  assert.match(ar.paragraphs[1], /أوكرانيا.*غزة.*السودان/);
  assert.match(en.body[1], /Ukraine.*Gaza.*Sudan/);
  assert.match(ar.paragraphs[3], /عظة.*صباح اليوم.*الذكاء الاصطناعي/);
  assert.match(en.body[3], /separate.*homily.*artificial intelligence/i);
  assert.match(ar.contextDateLabel, /11:00 UTC.*14:00 إسطنبول/);
  assert.match(en.contextDateLabel, /11:00 UTC.*14:00 Istanbul/);
  assert.match(ar.contextDateLabel, /لا تعرض الصفحتان.*ساعة نشر منفصلة/);
  assert.match(en.contextDateLabel, /neither page reviewed displayed a separate publication time/);
  assert.ok(newsSitemapEntries().some((item) => item.path.endsWith(slug)));
});

test("25 December Ukraine Christmas ceasefire report keeps dates, disputed claims and bilingual sources aligned", () => {
  const slug = "ukraine-christmas-ceasefire-reports-2026-12-25";
  const ar = getNewsItem(slug);
  const en = EN_NEWS.find((item) => item.slug === slug);
  assert.ok(ar, "missing Arabic Ukraine ceasefire item");
  assert.ok(en, "missing English Ukraine ceasefire item");
  assert.equal(ar.dateIso, "2026-12-25");
  assert.equal(en.date, "25 December 2026");
  assert.equal(ar.updatedDateIso, "2026-12-26");
  assert.equal(ar.updatedDateLabel, "26 ديسمبر 2026");
  assert.equal(en.updatedDateIso, "2026-12-26");
  assert.equal(en.updatedDateLabel, "26 December 2026");
  assert.equal(ar.paragraphs.length, 8);
  assert.equal(ar.paragraphs.length, en.body.length);
  assert.deepEqual(
    ar.sources.map((source) => source.href).sort(),
    (en.sources || []).map((source) => source.href).sort()
  );
  assert.ok(ar.sources.some((source) => source.href.includes("president.gov.ua/en/news/")));
  assert.ok(ar.sources.some((source) => source.href.includes("reuters.com/world/europe/")));
  assert.ok(ar.sources.some((source) => source.href.startsWith("https://apnews.com/article/")));
  assert.ok(ar.sources.some((source) => source.href === "https://npu.gov.ua/news/u-kyievi-vnaslidok-vorozhoho-obstrilu-odna-liudyna-zahynula-13-poraneni-politsiia-dokumentuie-naslidky-rosiiskoi-ataky"));
  assert.ok(ar.sources.some((source) => source.href === "https://www.reuters.com/world/europe/mayor-says-missiles-struck-kyiv-after-christmas-ceasefire-2026-12-25/"));
  assert.ok(ar.sources.some((source) => source.href === "https://apnews.com/article/08ca5e9d0296462084e720b09efafcf0"));
  assert.ok(ar.sources.some((source) => source.href === "https://www.president.gov.ua/en/news/rozvidniki-gur-zdobuli-chitku-informaciyu-pro-pidgotovku-ros-107985"));
  assert.match(ar.paragraphs[0], /26 ديسمبر.*13 شخصاً/);
  assert.match(en.body[0], /26 December.*13 other people were injured/);
  assert.match(ar.paragraphs[2], /تحذير منسوب.*لم يتسن التحقق منه بصورة مستقلة/);
  assert.match(en.body[2], /attributed Ukrainian warning.*not been independently verified/i);
  assert.match(ar.contextDateLabel, /23 ديسمبر 23:00.*25 ديسمبر/);
  assert.match(ar.contextDateLabel, /آخر تحديث تحريري: 26 ديسمبر 2026/);
  assert.match(en.contextDateLabel, /23 December at 23:00.*25 December/);
  assert.match(en.contextDateLabel, /Last editorial update: 26 December 2026/);
  assert.match(ar.paragraphs[5], /لم تحصل على تأكيد مستقل/);
  assert.match(en.body[5], /could not immediately obtain independent confirmation/i);
  assert.match(ar.paragraphs[6], /مخطط لهما/);
  assert.match(en.body[6], /planned 48-hour pauses/);
  assert.ok(newsSitemapEntries().some((item) => item.path.endsWith(slug)));
});

test("28 December 2026 news updates have matching Arabic and English facts, dates and source links", () => {
  const entries = [
    {
      slug: "cuba-us-strikes-diplomatic-break-2026-12-28",
      sources: [
        "https://www.reuters.com/world/americas/trump-says-us-military-launched-precision-strike-against-cuba-2026-12-28/",
        "https://efe.com/mundo/2026-12-28/cuba-relaciones-diplomaticas-eeuu-ataque-militar-habana/",
        "https://www.reuters.com/world/americas/cubas-diaz-canel-rejects-us-justification-strike-says-military-ready-respond-2026-12-28/"
      ],
      arCaveat: /تُنسب التفسيرات إلى الجهات/,
      enCaveat: /explanations are attributed to the parties/i
    },
    {
      slug: "singapore-megaspeed-nvidia-server-transfer-charges-2026-12-28",
      sources: [
        "https://www.police.gov.sg/media-hub/news/2026/12/20261228_megaspeed_international_pte_ltd_charged_for_conspiring_to_illegally_transfer_servers_containing_nvidia_chips_which_were_benefits_of_criminal_conduct",
        "https://www.reuters.com/world/asia-pacific/singapore-prosecutors-say-they-have-informed-megaspeed-intent-press-charges-2026-12-28/",
        "https://www.judiciary.gov.sg/hearing-list/hearing-list-details/ds-4-100001952658"
      ],
      arCaveat: /لا يعني تقديم الاتهامات.*حكماً نهائياً/,
      enCaveat: /filing of charges does not mean.*final finding/i
    },
    {
      slug: "nasa-artemis-iii-sls-short-stack-rollout-2026-12-28",
      sources: [
        "https://www.nasa.gov/blogs/missions/2026/12/28/artemis-iii-sls-short-stack-rolls-to-pad-for-tanking-test/",
        "https://www.space.com/space-exploration/artemis/short-stack-of-giant-sls-rocket-rolls-out-space-photo-of-the-day-for-dec-28-2026"
      ],
      arCaveat: /لا يعني إطلاق Artemis III/,
      enCaveat: /does not mean Artemis III has launched/i
    }
  ];
  for (const item of entries) {
    const ar = getNewsItem(item.slug);
    const en = EN_NEWS.find((entry) => entry.slug === item.slug);
    assert.ok(ar, "missing Arabic item: " + item.slug);
    assert.ok(en, "missing English item: " + item.slug);
    assert.equal(ar.dateIso, "2026-12-28");
    assert.equal(en.date, "28 December 2026");
    assert.equal(ar.paragraphs.length, 4);
    assert.equal(ar.paragraphs.length, en.body.length);
    assert.deepEqual(ar.sources.map((source) => source.href).sort(), item.sources.slice().sort());
    assert.deepEqual((en.sources || []).map((source) => source.href).sort(), item.sources.slice().sort());
    assert.match(ar.contextDateLabel, /تاريخ الحدث/);
    assert.match(en.contextDateLabel, /Event date/);
    assert.match(ar.description + " " + ar.paragraphs.join(" "), item.arCaveat);
    assert.match(en.dek + " " + en.body.join(" "), item.enCaveat);
    assert.ok(newsSitemapEntries().some((entry) => entry.path.endsWith(item.slug)));
  }
});


test("29 December Google security incident and WFP Sudan update have bilingual parity and traceable sources", () => {
  const entries = [
    {
      slug: "google-gemini-model-code-intrusion-2026-12-29",
      date: "29 December 2026",
      sources: [
        "https://blog.google/innovation-and-ai/technology/safety-security/unauthorized-exfiltration-testing-environment/",
        "https://www.sec.gov/Archives/edgar/data/1652044/000165204426000091/goog-20261224.htm",
        "https://www.reuters.com/technology/google-says-attacker-stole-code-two-gemini-ai-models-testing-environment-breach-2026-12-29/"
      ]
    },
    {
      slug: "wfp-sudan-assistance-reach-falls-december-2026",
      date: "29 December 2026",
      sources: [
        "https://reliefweb.int/report/sudan/wfp-sudan-country-brief-december-2026",
        "https://thesudantimes.com/sudan/refugee-food-aid-cuts-east-sudan/"
      ]
    }
  ];
  for (const entry of entries) {
    const ar = getNewsItem(entry.slug);
    const en = EN_NEWS.find((item) => item.slug === entry.slug);
    assert.ok(ar, "missing Arabic item: " + entry.slug);
    assert.ok(en, "missing English item: " + entry.slug);
    assert.equal(ar.dateIso, "2026-12-29");
    assert.equal(en.date, entry.date);
    assert.equal(ar.paragraphs.length, en.body.length);
    assert.deepEqual(
      ar.sources.map((source) => source.href).sort(),
      (en.sources || []).map((source) => source.href).sort()
    );
    assert.deepEqual(ar.sources.map((source) => source.href).sort(), entry.sources.sort());
    assert.ok(ar.contextDateLabel && en.contextDateLabel);
    assert.ok(ar.paragraphs.length >= 4);
    assert.ok(newsSitemapEntries().some((item) => item.path.endsWith(entry.slug)));
  }

  const googleAr = getNewsItem("google-gemini-model-code-intrusion-2026-12-29");
  const googleEn = EN_NEWS.find((item) => item.slug === googleAr?.slug);
  assert.ok(googleAr?.paragraphs.join(" ").includes("أوزان النماذج نفسها"));
  assert.ok(googleEn?.body.join(" ").includes("models' weights were stolen"));
  const wfpAr = getNewsItem("wfp-sudan-assistance-reach-falls-december-2026");
  const wfpEn = EN_NEWS.find((item) => item.slug === wfpAr?.slug);
  assert.ok(wfpAr?.paragraphs.join(" ").includes("2.5 مليون"));
  assert.ok(wfpEn?.body.join(" ").includes("2.5 million"));
});
