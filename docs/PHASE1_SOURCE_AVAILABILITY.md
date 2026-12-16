# Phase 1 – Official Career Source Availability (India)

Investigation date: 2026-12-16. Every result below came from a live request made from this machine
(robots.txt, careers landing page, and the candidate job endpoint). Nothing here is assumed from memory.
Counts are point-in-time.

> **Network caveat:** the probes ran from a single residential/mobile IP. Akamai and Cloudflare
> decisions can depend on IP reputation, so "blocked" results may differ on another network.
> The tracker will **not** try to get around any block (no CAPTCHA solving, no challenge solving,
> no fingerprint spoofing, no proxy rotation).

## Legend

| Status | Meaning |
|---|---|
| ✅ API | Official public JSON/RSS endpoint that powers the company's own careers site. Verified it returns India jobs. |
| ✅ HTML | No JSON source; server-rendered search pages or sitemap + job pages that robots.txt allows. Verified. |
| ⚠️ Rate-limited | Works, but the host sometimes sends a Cloudflare bot challenge. We treat that as "skip this run". |
| ⏳ Pending | Reachable, but a usable listing source is not confirmed yet. Will be re-investigated in Phase 7. |
| ❌ Unavailable | Access is blocked for automated clients (HTTP 403 or bot challenge) or the host is gone. Marked unavailable, with no scraper. |

## Summary

| # | Company | Status | Official source (verified) | India jobs seen | Platform |
|---|---|---|---|---|---|
| 1 | Accenture | ✅ API ⚠️ | `accenture.wd103.myworkdayjobs.com` → `POST /wday/cxs/accenture/AccentureCareers/jobs` | 2,000 (cap) for "India" | Workday |
| 2 | TCS | ❌ | `tcs.com` returns Akamai 403 (robots.txt too); `ibegin.tcs.com` no longer resolves in DNS | – | – |
| 3 | Infosys | ❌ | `career.infosys.com` returns Akamai 403 (robots.txt too) | – | – |
| 4 | Wipro | ✅ HTML | `careers.wipro.com/sitemap.xml` (job URLs + lastmod) → job detail pages | sitemap 1.2 MB | SuccessFactors CSB |
| 5 | Capgemini | ✅ API | `cg-jobstream-api.azurewebsites.net/api/job-search?country_code=in-en` (linked from capgemini.com/in-en) | 888 | Custom |
| 6 | Cognizant | ✅ API | RSS/XML feed `careers.cognizant.com/india-en/jobs/xml/?rss=true` (robots: `Allow: /`) | 1,969 in feed (filter by country) | Radancy |
| 7 | HCLTech | ✅ HTML | `careers.hcltech.com/sitemap.xml` → job pages (robots allows; `www.hcltech.com` job paths are disallowed, so we don't use them) | TBD | SuccessFactors CSB |
| 8 | Tech Mahindra | ⏳ | `careers.techmahindra.com` (no robots.txt). The listing loads client-side through ASP.NET; the data endpoint isn't identified yet | – | Custom ASP.NET |
| 9 | LTIMindtree (now "LTM") | ✅ HTML | `careers.ltm.com/search/?locationsearch=India` (25 rows/page, server-rendered) | TBD | SuccessFactors CSB |
| 10 | Mphasis | ❌ (recheck) | `mphasis.ripplehire.com` serves a JavaScript bot interstitial to scripted clients | – | RippleHire |
| 11 | Genpact | ✅ API ⚠️ | `genpact.wd108.myworkdayjobs.com` → `/wday/cxs/genpact/External_Careers/jobs` | 1,658 | Workday |
| 12 | IBM | ✅ API | `www-api.ibm.com/search/api/v2` (backend of ibm.com/careers/search); full JD at `careers.ibm.com/careers/JobDetail?jobId=` | 4,959 global (country field present) | Custom search |
| 13 | DXC Technology | ✅ API | `jobsapi-internal.m-cloud.io/api/job?Organization=2492` (backend of careers.dxc.com) | 1,382 global (filter `primary_country=IN`) | m-cloud / Workday ATS |
| 14 | Deloitte | ✅ HTML | India: `southasiacareers.deloitte.com/sitemap.xml` (CSB). USI: `usijobs.deloitte.com/en_US/careersUSI/SearchJobs` (Avature, server-rendered) | TBD | CSB + Avature |
| 15 | EY | ✅ HTML | `careers.ey.com/ey/search/?q=&locationsearch=India` (25 rows/page) | TBD | SuccessFactors CSB |
| 16 | PwC | ❌ (recheck) | `pwc.in` returns Akamai 403. Workday `pwc.wd3` (`Global_Experienced_Careers` / `Global_Campus_Careers`) sent a Cloudflare challenge on every attempt | – | Workday |
| 17 | KPMG India | ✅ API | Oracle Recruiting Cloud `ejgk.fa.em2.oraclecloud.com` sites `CX_3` (584) and `CX_3001` (25), linked from kpmg.com/in careers | 609 | Oracle Recruiting Cloud |
| 18 | Microsoft | ✅ API | `apply.careers.microsoft.com/api/pcsx/search` + `/api/pcsx/position_details` (robots explicitly `Allow: /api/pcsx`) | 195 | Eightfold |
| 19 | Amazon | ✅ API | `www.amazon.jobs/en/search.json?normalized_country_code[]=IND` | 1,989 | Custom |
| 20 | Google | ✅ HTML | `google.com/about/careers/applications/jobs/results?location=India` (20 jobs/page in embedded `AF_initDataCallback` data). Fragile parser | TBD | Custom |
| 21 | Oracle | ✅ API | `eeho.fa.us2.oraclecloud.com/hcmRestApi/resources/latest/recruitingCEJobRequisitions` site `CX_45001`, India `locationId=300000000106947` | 466 | Oracle Recruiting Cloud |
| 22 | Adobe | ✅ API ⚠️ | Workday `adobe.wd5` `/wday/cxs/adobe/external_experienced/jobs` (Phenom `careers.adobe.com` as fallback, 59 hits) | 63 | Workday + Phenom |
| 23 | Cisco | ✅ HTML | Phenom `careers.cisco.com/global/en/search-results?keywords=India` (embedded JSON) + allowed sitemaps | 369 | Phenom |
| 24 | SAP | ⏳ | `jobs.sap.com` is a Next.js front end. robots.txt disallows `?q=`, `?keyword=`, `?search=` and `?query=`; the sitemap has no job URLs; the SmartRecruiters public API returned 0 for `SAP` | – | Unknown (SmartRecruiters?) |
| 25 | Intel | ✅ API ⚠️ | Workday `intel.wd1` `/wday/cxs/intel/External/jobs` (`jobs.intel.com` returns Akamai 403) | 113 | Workday |

**Totals:** 19 usable now (12 API, 7 HTML) · 2 pending (Tech Mahindra, SAP) · 4 unavailable or needing a recheck (TCS, Infosys, Mphasis, PwC).

## Fields available per source (verified)

| Source | Job ID | Title | Location | Description | Experience | Education | Emp. type | Posted date | Apply URL |
|---|---|---|---|---|---|---|---|---|---|
| Workday CXS (list + `/job/{path}` detail) | `bulletFields`/`jobReqId` | ✓ | `locationsText` (+ detail) | detail | from JD text | from JD text | `timeType` (detail) | relative ("Posted 3 Days Ago") + `startDate` in detail | `externalPath` |
| Oracle Recruiting Cloud | `Id` | ✓ | `PrimaryLocation`, `secondaryLocations` | `ShortDescriptionStr`, `ExternalQualificationsStr`, `ExternalResponsibilitiesStr` | text | `StudyLevel` | `JobType`, `WorkerType`, `JobSchedule` | `PostedDate`, `PostingEndDate` (deadline) | built from Id |
| Microsoft pcsx | `displayJobId` | ✓ | `locations`, `standardizedLocations` | `jobDescription` (detail) | text | text | `efcustomTextEmploymentType` | `postedTs` | `publicUrl` |
| Amazon | `id_icims` | ✓ | `city`, `state`, `country_code` | `description`, `basic_qualifications`, `preferred_qualifications` | text | text | `job_schedule_type`, `is_intern`, `university_job` | `posted_date`, `updated_time` | `job_path` |
| Capgemini | `ref` | ✓ | `location` | `description` | `experience_level` | `education_level` | `contract_type` | `updated_at`, `indexed_at` | `apply_job_url` |
| Cognizant RSS | `requisitionid` | ✓ | `city`, `state`, `country` | `description` | text | text | `jobtype`, `remotetype` | `date`, `lastactivitydate` | `url` |
| IBM | from `url` (`jobId`) | ✓ | `field_keyword_19` (city), `_05` (country), `_17` (hybrid/remote) | snippet (full JD on detail page) | `field_keyword_18` (Entry/Professional) | detail | detail | not in list (detail) | `url` |
| DXC m-cloud | `ref` | ✓ | `primary_city/state/country` | ✓ | text | text | ✓ | ✓ | ✓ |
| SuccessFactors CSB (EY, LTM, Wipro, HCLTech, Deloitte SA) | numeric id in URL | ✓ | ✓ | job page | text | text | page | page / sitemap `lastmod` | job page |

"text" means the value has to be extracted from the job description. Where it isn't stated, the field is stored as NULL and never guessed.

## Key constraints discovered

1. **Workday (Accenture, Genpact, Adobe, Intel, PwC) uses Cloudflare bot management.** After a few requests from one IP it serves a challenge page (HTTP 429 with `_cf_chl`). Intel went from challenged to working within minutes. Design: 1 request every few seconds per Workday host, exponential backoff, and on a challenge we stop that company for this run, log `blocked`, and try again next run.
2. **Akamai 403 to non-browser clients:** TCS, Infosys, pwc.in, jobs.intel.com. Opening these in headless Playwright to get past a 403 would be circumventing an access control, so we won't. Intel is covered through its own Workday tenant instead.
3. **robots.txt rules that affect design:**
   - Accenture disallows `*/careers/jobsearch?`. Use Workday instead.
   - SAP disallows search query parameters.
   - www.hcltech.com disallows `/jobs/*/*`. Use careers.hcltech.com instead.
   - SuccessFactors sites disallow `/services/`, so Wipro and HCLTech go through the sitemap.
4. **Several sources return global jobs** (Cognizant feed, IBM, DXC). India filtering must happen in our engine, not just in the request.
5. **"Undocumented but official" endpoints** (Workday CXS, Eightfold pcsx, Capgemini jobstream, m-cloud, IBM search) are the same calls the companies' own careers pages make from the browser. robots.txt allows them, but they can change without notice, so each adapter needs a health check and fixture tests.

## Implementation plan (Phases 2–11)

**Architecture: platform adapters + company registry.** Most companies share an ATS, so a few
adapters cover most of them. Adding a company means adding one config entry, with no changes to app logic.

| Adapter | Companies |
|---|---|
| `WorkdayAdapter` | Accenture, Genpact, Adobe, Intel, (PwC if it unblocks) |
| `OracleRecruitingAdapter` | Oracle, KPMG |
| `SuccessFactorsCSBAdapter` (search mode / sitemap mode) | EY, LTIMindtree, Wipro, HCLTech, Deloitte South Asia |
| `PhenomAdapter` | Cisco (Adobe fallback) |
| Bespoke | Amazon, Microsoft, Capgemini, Cognizant (RSS), IBM, DXC (m-cloud), Google, Deloitte USI (Avature) |
| `UnavailableAdapter` (reports status only, never claims data) | TCS, Infosys, Mphasis, PwC, Tech Mahindra*, SAP* (*until Phase 7) |

`companies/` keeps one module per company as the requested structure asks. Each one is a thin config
(adapter + params) or a bespoke scraper. A shared HTTP client handles robots.txt checks,
per-host rate limits, timeouts, retry with backoff, and challenge detection.

**Adjusted Phase 3 order** (TCS and Infosys are unavailable): Accenture (Workday), Wipro (CSB sitemap),
Capgemini (API), Cognizant (RSS), plus status-only entries for TCS and Infosys. Each one gets a recorded fixture
and parser tests that don't need the live sites.

Phases 4–11 follow the original spec (SQLite + SQLAlchemy with versioned migrations, normalizer,
India filter, experience classifier, change detection + history, the remaining adapters, the
APScheduler 6-hour job with a run lock, Streamlit dashboard, Telegram/Email notifications with dedup, tests, docs).
