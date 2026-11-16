# Make it a real book: what I did

Live site: https://beanstalk.allotify.dev · Repo: https://github.com/A-Maltz/Beanstalk

## Print and ship

- **Printer: Lulu's print API, sandbox.** Lulu takes two PDFs by URL (an
  interior and a wraparound cover), prints, binds and mails one copy. Sandbox
  jobs are never printed or shipped. Code: `lulu.py` (API client) and
  `printing.py` (the order flow).
- **Product:** 11 × 8.5 in landscape, full color, standard quality,
  paperback, 80# coated paper, gloss cover (`1100X0850.FC.STD.PB.080CW444.GXX`).
  Lulu accepted it and sized its cover at 1612 × 630 pt (a 10 pt spine).
- **The person approves before anything is sent.** Step 1 shows the whole
  PDF on the page with a required "I've looked through every page … I approve
  this book for printing" box. Step 2 is the address and shipping speed.
  Step 3 shows Lulu's real price for that address and an **Order** button.
  The print files are made and sent to Lulu only when that button is pressed.
- **Money:** the total comes from the wallet (Stripe test mode), shows in the
  transaction history as "Printed copy ordered", and goes back automatically
  ("Printed copy refunded") if Lulu refuses the job or the order is canceled
  before production.
- Lulu downloads the files from `/print-files/<random token>/interior.pdf`
  and `cover.pdf`. The token is 32 random bytes per order; nothing else is
  reachable without signing in.

## It looks like a real book

| | PDF download | Printed copy |
|---|---|---|
| Front cover | "Jack and the Beanstalk, starring Maya" | front of the wraparound cover |
| Inside page | copyright notice, "Published by Beanstalk Books", the public-domain source of the tale, first-edition line | interior page 1 |
| Story | starts on the page right after the copyright page | interior pages 2-21, then "The End" |
| Back cover | About Me: name, age, favorite things, "All about me" | back of the wraparound cover |

A Lulu paperback needs at least 32 interior pages. The story fills 22, so
the last 10 are "Draw your own adventure" pages rather than blanks.

## Checking what's typed

`checks.py`, run before the photo uploads and again on the server:

1. **Local rules (free, instant):** the name may only be letters, spaces,
   hyphens and apostrophes, at most 3 words, and can't contain words like
   "poop", "dumb" or "kid". Profanity and slurs are refused in every field,
   including when spaced out ("f.u.c.k") or written in l33t ("sh1t").
2. **A model check** (Gemini 3.1 Flash-Lite, a fraction of a cent): is the
   name plausibly a real child's name from any culture, and is everything
   else fit for a young children's book? It also refuses private data such
   as a home address or phone number.

Results from real runs: Maya, Xiomara, Siobhán and Oliver pass. Refused:
"Poopy McFart", "Dumb Kid", "Stinker Butthead", "Hugh Jass", "xzzzq", an
About Me with an address and phone number, and "wants to punch his sister in
the face". "Loves zombies, scared of the dark" passes. When something is
refused, the form says why and keeps the chosen photo.

## Price

**Model:** the 20-page PDF stays $0.99. A printed copy is a fixed
**$19.99 for the book, plus shipping and tax at exactly Lulu's cost** for
the address and speed chosen. Shipping varies about 6× between the cheapest
and fastest option, so one flat price would either overcharge most people
or lose money on express orders.

**What one printed copy costs us** (Lulu sandbox quote, Albany NY, standard
mail, Nov 16 2026):

| Cost | Amount |
|---|---|
| Printing (Lulu, 32 pages) | $4.19 |
| Shipping (Lulu, standard mail) | $5.69 |
| Tax (charged by Lulu) | $0.86 |
| Generating the book (Gemini) | $0.90 (measured: $0.82 and $1.01 for two real books, Nov 16) |
| Card fees (Stripe 2.9% + $0.30 on $26.54) | $1.07 |
| **Total cost** | **$12.71** |

**What the customer pays:** $19.99 + $5.69 shipping + $0.86 tax =
**$26.54**, plus the $0.99 for making the book.

**Margin:** $27.53 − $12.71 = **$14.82 per printed book (54%)**. The print
order alone ($26.54 against Lulu's $11.49 and $1.07 in card fees) clears
$13.98; the $0.99 for making the book covers the ~$0.90 it costs to generate.
The thin part is the digital book on its own: at $0.99 it roughly breaks
even, and a book that needs many redraws (one test book hit $1.41) loses a
little. The printed book is where the money is.

Faster shipping costs the customer more but leaves the margin the same,
because shipping is passed through at cost. Lulu's quotes for the same NY
address were $5.69 standard mail, $13.74 ground home delivery, $14.74
priority mail, $20.74 expedited and $35.74 express.

## Still not right

See `to-do.md`. The biggest: print pages are cropped about 2% at the sides
because the screen book is 4:3 and the paperback is 11 × 8.5, and the text
sits about 0.33 in from the trim, inside Lulu's recommended 0.5 in.
