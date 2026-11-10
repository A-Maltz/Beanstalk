# To do

What still needs work in this build (3 of 20 pages: storyboard, prompts, PDF,
Google sign-in, saved books, per-picture progress).

## Feedback (in progress)

- [ ] Run the real survey: 10 people on CloudResearch Connect
  (`feedback/survey.md` has the questions and the fee-waiver ticket text).
- [ ] Run the 10 AI personas on the same book: `python feedback/ai_feedback.py
  --pdf <book.pdf> --photo <photo.jpg>`.
- [ ] Compare the two sets (table in `feedback/survey.md`), publish the link.
- [ ] Use the feedback before calling any version final.

## Accounts and storage

- **Sign in with Google** (Authlib, OpenID Connect; only name + email are
  requested). Each user only sees their own books. The OAuth consent screen
  must be **published** (not "Testing"), or only listed test users can sign in.
- **Books are saved in Postgres** (`db.py`): user, About Me answers, style,
  photo, reference, and every page image (JPEG) with its text layout. Locally
  it's a SQLite file. Images in the database are fine for a class demo
  (about 1.5 MB per book), but at scale they belong in object storage (S3/R2)
  with only keys in the database.
- **The uploaded photo is kept** so pages can be redrawn later. Users can
  delete a book (and its photo) from the book page. There's no automatic
  expiry yet; decide on a retention period before real users.
- **Books per day are capped** (`BOOKS_PER_DAY`, default 5) so one account
  can't run up the Gemini bill. Redraws and edits aren't capped yet.
- **Logging:** one line per request plus generation timings on stdout
  (Render's Logs tab), and an `events` table (sign-ins, books started and
  finished, page errors, redraws, edits, downloads). There's no admin page to
  read the events table yet; query it directly.

## Image quality

- **Bean count is still wrong sometimes.** The prompt now names each bean
  once (one red, one blue, one gold, one purple, one green, "no others") and
  the page inspector counts the beans; a wrong count shows a warning on that
  page. Tried fixing it automatically with the edit endpoint ("remove every
  extra bean"): the test page still had 8 beans afterwards, so it isn't
  automatic - it would cost an extra image call for nothing.
- **Page 3 staging ignores "upstairs".** The mother throws from a ground-floor
  window, level with Jack in the doorway, and the beans float beside the wall
  instead of visibly falling into the garden. The prompt needs a clearer
  vertical composition (camera angle, "two-storey cottage").
- **Likeness is weak.** The first real test didn't look much like the person
  in the photo. Pages now get the original photo alongside the cartoon
  reference, and the prompt spells out which features to keep, but this
  hasn't been re-tested yet. "Large expressive eyes" in the 3D style pulls
  faces toward a generic cartoon, so likeness may differ by style.
- **Identity drift is untested beyond one run.** I haven't yet run the same
  photo 5+ times to see how often Jack's face changes between page 1 and
  page 3, especially at page 3's small size in the doorway, where the face
  has the fewest pixels.
- **Style is picked per book, but only 3D has been tested.** Watercolor, comic
  and anime prompts haven't been checked for text in the art or for keeping
  the text zones clear.
- **The mother and Milky-White can drift too.** They're held only by a fixed
  text description in `story.py` (CAST), not by a reference image. If the
  mother looks different on pages 1 and 3, generate a reference for her once
  and pass it alongside Jack's.
- **Text placement depends on a face finder.** After each image is drawn, a
  text model (gemini-3.8-flash) returns face boxes and the text moves to the
  band that's clear, or onto a panel if neither is. Tested on one real page
  only (it found both faces). If it misses a face, text can still land on
  it; if it fails, the page falls back to its planned band. It adds ~7 s per
  page, in parallel.
- **Pages are forced to exactly 4:3.** White/gray padding bars are trimmed and
  a heavily padded page is redrawn once; a page still far off 4:3 is shown
  whole over a blurred copy of itself. Sending the tall 3:4 reference first
  is probably what makes the model pad; worth testing a 4:3 reference.
- **"Jack" with a girl's photo.** The story text uses "his", and the prompts
  call the character Jack. Decide whether the name and pronouns should follow
  the uploader.

## Prompt development

- Prompts still need more rounds in the Playground with real photos: different
  ages, skin tones, glasses, long hair. So far they've been tested on one
  placeholder reference.
- Keep a log of each prompt version and what it fixed, so changes in `story.py`
  aren't guesswork.
  Example of why: asking for the reference to be "framed tightly so the head
  is large" (to get more face detail) made the model draw an oversized head,
  and every page copied it. Replaced with an explicit "natural proportions,
  normal-sized head" line; needs re-testing with a real photo.

## App

- **Generation runs as a background task** in the web process: the reference
  first, then the cover and pages in parallel threads, 1 s apart. The progress
  page polls every 1.5 s and shows one row per picture (waiting, drawing,
  checking, done, failed) with its thumbnail as soon as it's done. A drawing
  bar fills toward 85% over the usual time, since Gemini doesn't report
  progress within one image. A restart mid-book marks the unfinished pages
  as failed (Redraw fixes them). At 20 pages this should move to a real job
  queue, and the parallel calls will hit rate limits: cap concurrency.
- **Redraw and edit still run inside the request** (10-20 s with a spinner).
  They should use the same background job and progress rows.
- **Render's free plan sleeps** after 15 minutes idle; the first visit after
  that takes ~30-60 s to wake. Saved books are unaffected.
- **Retries are basic.** Rate-limit and server-busy errors are retried up to
  3 times (waiting 4 s, then 8 s), and calls start 1 s apart. That hasn't been
  tested against a real rate limit; on the free tier a busy minute may still
  outlast the retries. Safety blocks still need a manual "Redraw page".
- **Model churn.** gemini-2.5-flash already refuses new API keys, and
  Google lists gemini-2.5-flash-image (the image model this app uses) as
  shut down from Oct 2, 2026 - it still answered on Oct 26, but needs moving
  to gemini-3.1-flash-image or the cheaper gemini-3.1-flash-lite-image. Model names are
  constants at the top of `imagegen.py`.
- Edits are capped at 200 characters and there's no undo: an edit that makes
  the page worse can only be fixed by redrawing the page.

## Toward 20 pages

- Page 4 (beanstalk at dawn) is already sketched in `story.py`. Raising
  `BUILD_PAGES` builds it, but the page-3 garden and page-4 garden should
  match. Consider passing page 3's image as a second reference for page 4.
- PDF has no page numbers yet.
- **The PDF is built on request** from the saved pages and cached in memory
  (last 4 books) until a page changes. The first download after a restart
  still waits on Render's slow free CPU.
- **The cover is designed, not generated** (sky, hills, a drawn beanstalk,
  the title, and the character reference in a frame), so a book is 4 image
  calls instead of 5. It looks plainer than an illustrated cover; see whether
  survey respondents mention it. `COVER` in `story.py` is kept in case an
  illustrated cover comes back as a paid extra.
