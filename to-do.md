# To do

Where the build is: two 20-page stories on one template, Google sign-in,
books and PDFs stored in Postgres, a Stripe (test mode) wallet, per-book cost
tracking, a quality loop, and text placement that is measured, not hoped for.

## Blocking right now

- [ ] **Draw the real scenes**: `python pregen.py` (both stories' character
  bibles and all 40 scenes, into the live database). Estimated ~$2-3 once.
  Until then the live site shows both stories as "coming soon".
- [ ] **First real book, timed.** The 60-second target is only proven in test
  mode (13 s with fake 1.5 s pictures). Real pictures take ~10-20 s each; all
  20 pages run at once, so the real number depends on Gemini's rate limit. If
  it limits, lower `MAX_PARALLEL_IMAGES` and measure again.
- [ ] **Run the storybook-review skill** (needs the skill text and Claude in
  Chrome connected), append each run to `review-log.md`, fix the top item, repeat.
- [ ] Test with a photo I haven't been developing with. Make one PDF per story.

## Printed books (Lulu sandbox)

- [ ] **Lulu sandbox keys** aren't set yet, so the print flow runs in its
  offline test mode (estimated prices, fake job id). Needs `LULU_CLIENT_KEY`
  and `LULU_CLIENT_SECRET` from developers.sandbox.lulu.com in `.env` and on
  Render, then one real sandbox order.
- [ ] The product (`1100X0850.FC.STD.PB.080CW444.GXX`, 11 x 8.5 in color
  paperback) is unverified against Lulu: their cost call will reject it if
  that combination doesn't exist.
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

- Estimated cost per book is **about $0.80-1.10**, against a $0.99 price. A
  book is 1 hero picture + up to 20 page edits (fewer on Red: pages 8, 9, 10
  and 16 have no hero and are used as pre-drawn) + one analysis per picture,
  and every failed check adds another picture. At ~$0.039 per picture, retries
  decide whether we make money. The costs page shows the real average once
  real books exist.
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
- Redraws and edits aren't charged or capped yet.
