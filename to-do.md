# To do

Where the build is: two 20-page stories on one template, Google sign-in,
books and PDFs stored in Postgres, a Stripe (test mode) wallet, per-book cost
tracking, a quality loop, and text placement that is measured, not hoped for.

## Blocking right now

- [x] **Real scenes drawn** (Nov 16): both bibles and all 40 scenes are in the
  live database. 30 came from `pregen.py`; 10 that had flat bands, stitched
  strips or blurred side bars were redrawn by hand in AI Studio and loaded
  with `scenepack.py import` (same checks as the app).
- [x] **Real books, timed, with a photo not used in development** (Nov 16):
  `samples/JackAndTheBeanstalk.pdf` and `samples/LittleRedRidingHood.pdf`.
  Run locally against the live database: Red 69 s, of which 12 s was
  binding, nearly all of it moving 10 MB between my laptop and Neon. On
  Render (same AWS region as Neon) that step is about a second, which puts
  the book at ~55 s. **Still to confirm on the live site** (the
  `book_ready` event records the seconds).
- [ ] **Run the storybook-review skill** (needs Claude in Chrome connected),
  append each run to `review-log.md`, fix the top item, repeat.

### Found while making the real books (Nov 16)

- The likeness check failed 14 of 20 good pages for "hair style" or "age":
  the checker reads cartoon proportions and a small figure as a different
  child. Only hair color and skin tone fail a page now; the rest still rank
  the three tries. Jack went from 94 s / $1.41 to Red's 69 s / $0.82-1.01.
- The swap used to keep the stand-in's hair and face. The hero is now
  described in words once per book (`describe_child`) and the edit prompt
  spells out what must change; the checker compares feature by feature.
- One hero picture came back with a strip of forest pasted down one side,
  and the hero is the cover and About Me portrait. Its side edges are now
  measured (plain gray: 8-16; that one: 53) and it is drawn again if busy.
- Binding the PDF took 4.5 s, 4 of them reportlab ASCII85-encoding images in
  pure Python. Turned off: 0.3 s, and the file is smaller.
- A page no longer starts a new try after 22 s (was 28 s until Dec 1) if it already has a picture
  (`PAGE_BUDGET_SECONDS`), so three slow tries can't push a book past a
  minute.
- Style drifted between pages: some read as 3D animated, others as painted
  storybook. Fixed (Dec 1): the style is now only "modern 3D animated
  feature", both character bibles were redrawn from it, and all 40 scenes
  were redrawn by hand in AI Studio against those sheets and loaded with
  `scenepack.py import`. The checker's false alarms (a hood hiding the hair,
  a hero it didn't see, a bean count) were checked by eye and loaded with
  `--force --only`.
- [x] Jack page 5 showed 6 beans flying out the window; redrawn with 5 and
  loaded (Dec 1).

### First book in the 3D style (Dec 1)

`samples/JackAndTheBeanstalk.pdf` (Max, he/him), made locally against the live database:
76 s and $1.05 (60 calls). Hero 16 s, pages 47 s, binding 12 s (nearly all
of it laptop-to-Neon transfer; ~1 s on Render).
- Pages 2, 6 and 12 were redrawn for a "flat band" that is really a strong
  straight edge in their approved scenes. A page now inherits its scene's
  band verdict unless it scores clearly worse (`_inherited_band`); on this
  book that removes all three false failures and keeps page 16's real one.
- Second tries started as late as 27 s; the page budget is now 22 s.
- [ ] The hero picture has blurred bands at its top and bottom edges
  (AI Studio-style smear). It shows on the cover and About Me. The side
  check doesn't see it; top/bottom need their own check.
- [x] `samples/LittleRedRidingHood.pdf` remade in the 3D style (Dec 2): 65 s
  locally (10 s of it binding over the laptop link), $0.83 of the $0.90 cap.
  Both samples star Max (he/him), the boy in the test photo; they are the
  books used for the survey and the AI personas.
- The hero's blurred top/bottom strip is in the model's own output (the
  picture came back the right shape, so it isn't our padding).

## Printed books (Lulu sandbox)

- [x] Lulu sandbox keys are set locally and on Render; the product
  (`1100X0850.FC.STD.PB.080CW444.GXX`) is accepted and quoted (Albany NY,
  mail: $4.19 print + $5.69 ship + $0.86 tax).
- [ ] One real sandbox order placed from the live site.
- Paperback needs at least 32 interior pages; the story fills 22 (copyright,
  20 pages, The End), so 10 "Draw your own adventure" pages pad it. A
  24-page hardcover or a saddle-stitched book would need no padding but costs
  more.
- The screen book is 4:3; the print trim is 11 x 8.5 in (1.29:1). Full-page
  art is cropped about 2% at each side for print, and text keeps ~0.33 in
  from the trim, less than Lulu's recommended 0.5 in safety margin.
- Lulu fetches the print files from `/print-files/<token>/`; locally it
  can't reach them, so real orders only work from the deployed site.
- No webhook from Lulu: status is re-read when the order page is opened.

## Cost vs. price (the honest problem)

- Measured cost per book (Nov 16): **$0.82 and $1.01** for Red, $1.41 for
  Jack before the likeness check was loosened; against a $0.99 price. A
  book is 1 hero picture + up to 20 page edits (fewer on Red: pages 8, 9, 10
  and 16 have no hero and are used as pre-drawn) + one analysis per picture,
  and every failed check adds another picture. At ~$0.039 per picture, retries
  decide whether we make money. The costs page shows the real average once
  real books exist.
- **Hard cap per book (Dec 2): $0.90** (`BOOK_BUDGET_USD`), redraws and edits
  included. The floor (hero + one draw and check per hero page; Jack $0.78,
  Red $0.63) is reserved up front at the highest per-call cost seen; a retry,
  a second hero or a redraw only runs if it still fits, otherwise the page
  keeps its best picture. Tested in fake mode with 90% forced failures:
  $0.886 against $0.90, every page done. Dec 1's book cost $1.05 before this.
- Ways down, in order of size: fewer retries on pages where the hero is small
  (the check is strict); a cheaper analysis model; drawing at a lower
  resolution; caching the hero across books from the same photo.
- Rates in `pricing.py` were checked against Google's pricing page on Nov 16:
  $0.0336 per Flash Lite picture. The checker (Gemini 3.8 Flash) costs
  $0.75 / $3.75 per million tokens until Dec 31, then doubles. Its thinking
  tokens weren't being counted until Nov 16; they are now.
- Gemini 3.1 Flash-Lite as the checker would cost about a fifth as much; it
  needs testing on real pages first, because a checker that misses a face
  puts text over it.

## Money

- Funding is Stripe Checkout; a deposit counts only after Stripe says it's
  paid (on return, or re-checked the next time the wallet opens, so no webhook
  is needed). Card refunds are requested (held off the balance) and then
  processed through Stripe's Refunds API; tested end to end in test mode.
- A book's $0.99 is refunded to the balance automatically if the hero can't
  be drawn or the server restarts mid-book, and once on request.
- No webhook: a payment completed after its checkout session expires would be
  missed. Add `checkout.session.completed` handling before real money.
- The Stripe key lives only in `.env` / Render. A local pre-commit hook
  refuses any commit containing a Stripe secret key.

## The book

- Jack's opening follows the first homework's storyboard: "nothing left to
  sell but Milky-White" (p1), "Five magic beans, said the old man. For one
  cow." (p4), "Beans! Mother cried. And out the window they went." (p5, at
  dusk, darker palette). The storyboard's 3 pages are spread over 5 here.
- Prompts were developed by iterating with a model and by checking output
  (`imagegen.py`), not in the OpenAI Playground: the app uses Gemini, not
  OpenAI's image model.

- **Template** (`template.py`): 20 slots, three layouts. Full-page art (11
  pages), split art/text (5), framed art with a text band (4). Both stories
  use the same slots, so the rhythm and the art shapes match.
- **Text placement** (`layout.py`): on full pages every position in the
  slot's allowed zones (top, middle, bottom; wide, left or right) is tested
  against the faces, focus objects and hero found on the finished picture. Any
  overlap rules a spot out. If nothing is clear, the art is shrunk (never
  cropped) to leave a band for the text. The web reader and the PDF draw from
  the same stored plan.
- It's only as good as the analysis: a face the checker misses can still get
  text over it. Check real pages by eye and log misses.
- **Pre-drawn scenes** use a stand-in child that each book replaces. If an
  edit leaves the stand-in in, or adds a second child, the check catches it
  ("the hero appears 2 times") and redraws.
- **Pronouns**: he/she/they are supported; story text never uses a pronoun as
  the subject of a verb, so all three read correctly.
- Bean counts on Jack pages 4-5 were the hardest thing to get right before;
  re-check them on the pre-drawn scenes.

## Speed

- Pages load from stored thumbnails and stored PDFs; nothing is built on
  request. Render's free plan sleeps after 15 minutes idle; the first visit
  after that took 34 s on Nov 16. `.github/workflows/keep-awake.yml` pings
  `/healthz` every 10 minutes, but GitHub can delay scheduled runs, so a
  paid instance is the only sure fix.

## Feedback (from the last assignment)

- [ ] Run the real survey: 10 people on CloudResearch Connect
  (`feedback/survey.md` has the questions and the fee-waiver ticket text).
- [ ] Run the 10 AI personas on the same book: `python feedback/ai_feedback.py
  --pdf <book.pdf> --photo <photo.jpg>`.
- [ ] Compare the two sets and publish the link.

## Storage and limits

- Images and PDFs are stored in Postgres (Neon free tier, 0.5 GB). A
  book is ~6-10 MB with its PDF, so roughly 50 books fit. Past a class demo,
  images belong in object storage with only keys in the database.
- No retention period yet for uploaded photos; users can delete a book (and
  its photo) themselves.
- Redraws and edits aren't charged; they come out of the book's $0.90 cap.
