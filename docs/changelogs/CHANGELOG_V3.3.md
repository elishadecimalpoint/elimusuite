# ElimuSuite v3.3: Resource library and memberships

Upgrade: replace the code, then run `python manage.py migrate` and `python manage.py collectstatic --noinput`.
For a demo library on a **test** database: `python manage.py seed_library`.

## What it is
A revision and teaching resource library in the style of kcserevision.com, built into ElimuSuite. It has three audiences:

| Who | What they get |
|---|---|
| **Public visitors** | Browse everything. Download *Free* collections and free sample files. |
| **Paying members** (any teacher, parent or learner, no school needed) | Every member collection while their plan is active. They pay by M-Pesa STK push to **your** platform till or paybill. |
| **Schools** | A *school licence* gives all their staff, learners and parents member access. Schools can also upload **their own** collections, visible only to their school. |

## Public pages (`/resources/`)
* Header with search, *Log in* / *Get access* buttons, and menus for Exams, Notes, Guides / Mwongozo, Lesson Plans, Schemes of Work, Topicals, Mocks, Past Papers and More. Each menu lists the grades that actually have content.
* Home page: an offer box (from KSh 299), popular collections tiles, *Recently added / updated*, *Find your resource* cards (type → grade, with counts), a complete directory by school level with **previous years and archives**, a membership plans block, help and FAQ, and a WhatsApp button.
* Browse and search by type, grade / form, year, term and subject, with neat URLs, e.g. `/resources/level/G9/EXAM/`.
* Collection page: files grouped by subject, kind (paper / marking scheme / notes), size and downloads. Locked files show **Unlock**. Free samples are allowed, and there's a *Report a broken link* option.
* 15 resource types: exams, notes, lesson plans, schemes, topicals, mocks, assignments, past papers, guides, booklets, curriculum designs, records of work, SBA / assessment tools, PowerPoint notes, other. 21 levels from Playgroup to Grade 12 and Forms 1–4.

## Membership
* Plans: 24 hours KSh 299 · 1 month 599 · 6 months 949 · 1 year 1,499. All editable, and you can add more.
* Join: choose a plan, create an account, enter your phone, and pay by STK push. A live page waits for the PIN. Access starts the moment Safaricom confirms. Duplicate and short payments are rejected.
* **Renewal adds time** after the current expiry.
* Member account page: status, plan, expiry, history, recent downloads, change password, renew.
* **Recover login with phone number + M-Pesa code** (no email needed). Limited to 5 attempts.
* People with no school who sign in land in the library rather than an error page.

## Managing (`/resources/manage/`)
* **Platform owner (superuser)**: create shared collections and upload many files at once (file names become titles), or add links (e.g. Google Drive). Edit titles, subjects and kinds inline, and mark free samples. Set Free / Members, Popular and Published. Stats: members, licences, M-Pesa revenue, downloads.
* **Members, plans & M-Pesa** (`/resources/manage/members/`): members list with search and *End*; manual activation (for WhatsApp, cash or bank payments); payments log; school licences; plan editor; top downloads; library name, WhatsApp and email; the platform's own **Daraja credentials** (encrypted, separate from schools' fee M-Pesa).
* **Schools**: school administrators, principals and examination officers (`resources.manage`) can upload collections that only their school sees.
* Sidebar: *Resource library* for staff, *Revision resources* in the family portal, and *Library & members* for the platform owner.

## Security
* Files are never served from `/media/`. Every download goes through an access check and is logged.
* Uploads: PDF, Word, Excel, PowerPoint, images, ZIP; up to 50 MB each.
* The M-Pesa callback requires a secret token, and processing it twice changes nothing.

## Tests
15 new tests (112 in total, all passing).
