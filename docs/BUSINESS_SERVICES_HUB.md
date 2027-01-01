# Business Services Hub

**Owner brief:** 2027-01-01  
**Canonical product:** Sham AI / Ttbik  
**Implementation branch:** `feat/business-services-hub`

## Product decision

Do not build 12 disconnected SaaS applications. Use three existing surfaces with distinct responsibilities:

1. **Sham AI public website:** discovery, SEO landing page, free business tools, clearly stated readiness, and acquisition of service requests.
2. **Jobs & Store Telegram bot / Mini App:** provider profiles, professional specialties, service requests, sealed proposals, requester selection and direct contact after selection. This is the existing operational marketplace surface.
3. **Literium:** editorial, writing, research and applied-learning support. It links to Sham's service hub; it does not become a second services marketplace or share finance records with Ttbik.

Telegram site bot `@Admen10bot` exposes the hub from its existing `خدمات وأرباح` menu. The Jobs & Store bot remains the place for actual service requests and provider bids.

## What has been implemented

- Added six business-service specialities to the Jobs & Store remote-professional taxonomy:
  - WhatsApp / Instagram store operations.
  - Business data clean-up and workflow automation.
  - Turkish supplier sourcing.
  - Import-shipment coordination.
  - Arabic–Turkish commercial contract and document translation.
  - Applied skills training.
- These categories are part of the existing `REMOTE_CATEGORIES` and `PROFESSIONAL_CATEGORIES` constants. Existing profile, provider-matching and tender flows consume these constants, so the bot and Mini App use the same vocabulary and remote-region matching rule.
- Added the public `/business-services` landing page.
- Added a shared service navigation entry, Telegram site-bot web-app route and sitemap entry.
- Added a link card from the Literium web article feed and native Android/Kotlin article feed to Sham's public hub.
- Added regression coverage for category visibility, remote matching and service navigation.
- No shared payment wallet, cross-project user table, or external-money custody was introduced.

## Idea routing and readiness

| Original idea | Current surface | Current state | Commercial model once delivery is proven |
|---|---|---|---|
| Store operations for Instagram / WhatsApp | Public hub → Jobs & Store tender | Request-for-proposal category exists; no managed-operations subscription or staffed fulfilment promise | Monthly operating retainer plus success-based fee only under a written agreement |
| Used-car inspection | Public hub partner queue | Not orderable; needs qualified inspection centres and report QA | Fixed inspection fee; optional seller documentation fee |
| Dental / beauty clinic OS | Sham AI product roadmap | Not deployed; no patient data collection | Monthly clinic SaaS licence after KVKK/security review |
| Verified Turkish suppliers | Public hub → tender category | Sourcing request can be bid on; supplier verification database not yet present | Paid supplier dossier or verified referral commission only after checks |
| Residence / visa paperwork | Public hub educational boundary | Public checklist/language support only; no legal representation, document custody or outcome promise | Fixed admin-preparation fee through qualified partner, only after legal review |
| Home maintenance | Existing Jobs & Store professional categories | Existing professional discovery and service tender flow | Provider subscription or per-completed-job fee only after service-quality workflow |
| Import-shipment coordination | Public hub → tender category | Quote coordination only; no live shipment control or customs price guarantee | Per-shipment coordination fee after verified carrier partner and shipment evidence |
| Business data clean-up / automation | Public hub → tender category + free tools | Request-for-proposal category exists; no secure file intake or managed data pipeline yet | One-time setup project plus monthly maintenance |
| Used industrial equipment inspection | Public hub partner queue | Not orderable; requires independent technicians, ownership checks and inspection evidence | Seller-side listing fee and buyer inspection fee after partner validation |
| Practical skills academy | Public hub → tender category + Literium | Trainer proposals and Literium content cross-link; no accredited programme or certificates | Cohort fee with reviewed work and human feedback; no false accreditation |
| Rotating savings groups | Deferred roadmap | No money collection, lending, payout, escrow or fund administration | Only records/reminders after legal approval; never custody by default |
| Commercial contract / document translation | Public hub → tender category + Literium writing support | Human language-review proposals; no legal certification or notarisation | Per-page / per-contract fee with specialist review |

**Important:** A visible category means a user can ask for offers. It does not mean the platform currently has a verified active provider, an available appointment, a price quote, a legal licence, an escrow guarantee or a completed service. Public copy must preserve that distinction.

## Transaction and trust boundaries

- Jobs & Store service tenders do not hold funds. The requester and selected professional exchange contact after selection and settle their arrangement directly.
- The existing Jobs & Store product-order escrow remains separate. Do not reuse it for service tenders until an explicit service-specific scope, dispute states, evidence, cancellation rules and provider settlement model are designed and tested.
- Do not transfer funds between Ttbik, Literium, Sham Media, ad-bot wallets, NOWPayments, Stripe, TON or Telegram Stars. Each product keeps its own ledger and provider account.
- Do not introduce deposits, payouts, subscription charges, provider commissions or recurring billing merely by adding a service label.
- A platform commission should only be recognised after evidence of a completed job, an agreed fee contract and a reconciled payment. Leads, bids, a selected offer and an unverified claim are not revenue.
- Never advertise a provider as verified, insured or guaranteed unless the relevant credential, agreement, scope and renewal date have been checked.

## Sensitive / regulated lanes

- Clinics: do not collect patient records, diagnoses, health identifiers or appointment notes in the current service marketplace. A future clinic product requires a dedicated data-controller/processor design, strict access rules, encryption, retention/deletion, audit, incident handling and Turkish KVKK review.
- Car / machinery inspection: accept reports only from qualified, independently checked specialists. Keep raw evidence, inspection time, checklist version, inspector identity and limitations; do not invent TSE credentials or guarantee condition.
- Residence / visa: direct applicants to the official government portal; provide general checklists and translation only, and do not submit as an unauthorised intermediary or retain identity documents.
- Contracts: distinguish translation from legal advice, sworn translation and notarisation. Route those services only to appropriately authorised professionals.
- Savings groups: record-only concept at first. No pooled funds, custody, money transfers, automated rotation, credit scoring or default penalties without legal approval and a separately designed regulated arrangement.

## Acquisition and monetisation sequence

1. **Demand validation:** use the public landing page, free tools and bot deep-links to gather real requests. Track service category, region, request completion, proposals received, selected proposal and completion confirmation.
2. **Supply activation:** recruit and verify at least one active provider in a narrow service/city or remote niche before promoting guaranteed fulfilment.
3. **Manual concierge pilot:** start with a small number of store-operations and data-clean-up clients. Scope each delivery, get client consent, define service levels and document before/after outcome.
4. **Monetisation proof:** measure qualified requests, proposal rate, acceptance, completed work, repeat purchase, gross fee and refund/dispute rate. Only then decide between subscriptions, lead fees or success commissions.
5. **Productise:** convert repeated operational work into a SaaS workflow or Mini App module only after the pilot reveals the real workflow.
6. **Scale:** supplier and shipment sourcing, skills cohorts, equipment/car inspection and clinic products each need separate partner readiness and quality gates.

No conversion, earnings, provider count or audience figure should be published until it is measured from an identifiable source. Use the existing site analytics and bot event model where possible, but do not add new PII collection for marketing convenience.

## Conversion measurement

- The existing public page-view tracker writes conversion events as `evt:<event-name>:<page-path>` into the existing `page_views` table.
- The business hub uses these page-CTA events: `business_service_request`, `business_services_provider`, `business_services_banner`, and `business_services_shop`.
- The Jobs & Store Mini App records deeper funnel milestones after the server confirms success: `business_services_provider_profile_saved`, `business_service_tender_posted`, `business_service_bid_submitted`, and `business_service_awarded`.
- The site-ad funnel records server-side milestones: `site_ad_order_created`, `site_ad_payment_started`, `site_ad_payment_instructions_shown`, `site_ad_payment_confirmed`, and `site_ad_activated`. Payment is counted only when the existing atomic PENDING→PAID transition succeeds once; activation is counted only on the first paid activation.
- System-confirmed banner events use a fixed synthetic session marker and contain no reservation code or customer identity. Their dashboard counts are event counts, not unique visitors.
- The owner-only analytics dashboard renders Arabic labels for those events in its existing 30-day conversions report. A click measures interest only; a created order, started invoice, or displayed transfer instructions are not payment. Verified payment is not activation until the ad passes review; an awarded service bid is not proof that work was completed or money settled.
- The tracker keeps its existing bot/automation filter and stores no account identity or raw IP. The current admin analytics endpoint remains the only place that aggregates these records.

## Acceptance gates for the next engineering phase

- A test provider can register one of the new specialties and receive a matching service tender.
- A requester can create a service tender and view sealed bids; unselected providers cannot see competitor prices or private contact.
- The selected provider and requester receive correct contact details only after award.
- Invalid / duplicate / expired tenders and blocked peers follow the existing Jobs & Store rules.
- Website cards and bot categories reflect the same category constant.
- Analytics can attribute a landing-page visit, bot open, tender start, tender posted, bid received, award and completion confirmation without exposing private tender data.
- No platform fee is charged until a separate service settlement design is implemented and approved.
- Partner-gated cards stay clearly marked until partner verification exists.
