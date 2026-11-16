"""
Writes prompts/playground.md: the exact prompts the app sends, captured by
running the real prompt builders with the model calls swapped out. Free: no
Gemini calls are made.

    python prompts/export.py
"""
import io
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ["FAKE_IMAGES"] = "0"
from PIL import Image

import checks
import imagegen
import stories

cap = []
def fake_draw(prompt, *images, aspect):
    cap.append({"prompt": prompt, "images": len(images), "aspect": aspect})
    b = io.BytesIO(); Image.new("RGB", (64, 64)).save(b, "PNG"); return b.getvalue()
class R: text = "{}"; usage_metadata = None; candidates = []
def fake_gen(model, contents, config):
    cap.append({"prompt": contents[0], "images": len(contents) - 1, "model": model}); return R()
imagegen._draw = fake_draw; imagegen._generate = fake_gen; imagegen.FAKE_IMAGES = False
img = io.BytesIO(); Image.new("RGB", (64, 64)).save(img, "PNG"); img = img.getvalue()
J, Rd = stories.JACK, stories.RED
out = {}
def grab(key, fn):
    cap.clear(); fn(); out[key] = dict(cap[-1])
grab("hero_jack", lambda: imagegen.make_hero(img, J))
grab("hero_red", lambda: imagegen.make_hero(img, Rd))
grab("bible_standin", lambda: imagegen.make_character(J, "hero"))
[grab(f"bible_jack_{c.key}", lambda c=c: imagegen.make_character(J, c.key, img)) for c in J.characters if c.key != "hero"]
refs = {c.key: img for c in J.characters}
for n in (1, 4, 5):
    grab(f"scene_jack_{n}", lambda: imagegen.make_scene(J, J.page(n), refs))
grab("scene_red_1", lambda: imagegen.make_scene(Rd, Rd.page(1), {c.key: img for c in Rd.characters}))
grab("place_jack_1", lambda: imagegen.place_hero(img, img, img, J, J.page(1)))
grab("place_jack_4_retry", lambda: imagegen.place_hero(img, img, img, J, J.page(4), ["it shows 4 beans, the story says 5"]))
try:
    grab("check_jack_4", lambda: imagegen.analyze(img, J, J.page(4), img))
except Exception:
    out["check_jack_4"] = dict(cap[-1])
out["name_check"] = {"prompt": checks.PROMPT, "images": 0}
out["cast"] = {"jack": {c.key: c.name for c in J.characters}, "red": {c.key: c.name for c in Rd.characters}}

d = out
# Red's stand-in too.
cap = []
imagegen._draw = lambda prompt, *im, aspect: (cap.append(prompt), b"")[1]
imagegen.make_character(stories.RED, "hero")
d["bible_red_standin"] = {"prompt": cap[-1], "images": 0, "aspect": "3:4"}
J, R = stories.JACK, stories.RED
def names(story, page):
    keys = (["hero"] if page.hero else []) + list(page.cast)
    return [f"the **{story.character(k).name.removeprefix('the ')}** picture (step 3)" if k != "hero" else "your **stand-in hero** picture (step 2)" for k in keys]

def block(title, key, attach, look, model="Nano Banana 2 Lite (`gemini-3.1-flash-lite-image`)"):
    item = d[key]
    lines = [f"### {title}", "", f"- **Model:** {model}"]
    if item.get("aspect"):
        lines.append(f"- **Aspect ratio:** {item['aspect']}")
    lines.append("- **Attach, in this order:** " + ("; ".join(f"{i+1}. {a}" for i, a in enumerate(attach)) if attach else "nothing"))
    lines.append(f"- **Check:** {look}")
    lines += ["", "```text", item["prompt"].strip(), "```", ""]
    return "\n".join(lines)

out = ["# Prompts to try by hand", "",
"These are the exact prompts the app sends, copied out of `imagegen.py` (regenerate this file with",
"`python prompts/export.py` after changing a prompt). Try them in a playground, change the wording until",
"the picture is right, then move the change back into the code.", "",
"## Where to run them", "",
"**Google AI Studio** (aistudio.google.com) runs the same models the app uses:", "",
"1. Open **Create prompt** (the chat playground).",
"2. In the model picker on the right, choose the model named in each prompt below.",
"3. For pictures, set the **aspect ratio** in the run settings to the one listed.",
"4. Attach images with the **+** button, in the order listed (\"image 1\" in a prompt means the first attachment).",
"5. Paste the prompt and run it. Keep each test in its own new chat, so earlier pictures don't leak in.", "",
"AI Studio says on screen whether a model runs free in the playground or needs your paid key. If it needs the",
"key, each picture costs the same as in the app (about 3.4 cents), so test one page at a time.", "",
"**OpenAI Playground** (the course's suggestion) works for the wording too: paste the same prompt into its",
"image tool. It's a different model, so treat it as a check on the words, not on the final look.", "",
"## Suggested order", "",
"Each step uses pictures from the steps before it. Save every picture you like.", "",
"1. **Your child as the hero**: needs a photo. This is the most important test: is it recognizably them?",
"2. **The stand-in hero**: the generic child the pre-drawn scenes are drawn with.",
"3. **The rest of the cast**: each one gets the stand-in attached, so the style matches.",
"4. **Scenes**: pages 1, 4 and 5 of Jack (the storyboard pages from the first homework), and Red page 1.",
"5. **Swap your child in**: the edit every book does, page by page.",
"6. **The checker**: what decides whether a page is redrawn and where the words may go.", "",
"## 1. Your child as the hero", "",
block("Jack's hero from a photo", "hero_jack", ["a clear, front-facing **photo of the child**"],
      "Would family recognize the face? Same hair and skin tone? Full body, plain gray background, no text?"),
block("Red Riding Hood's hero from a photo", "hero_red", ["the same **photo of the child**"],
      "Same child as the Jack version, now in the red cape?"),
"## 2. The stand-in heroes", "",
block("Jack stand-in", "bible_standin", [], "One child, full body, plain gray, the costume as described."),
block("Red stand-in", "bible_red_standin", [], "Same as above, red cape with the hood down."),
"## 3. The rest of the Jack cast", "",
"Every one of these attaches the **Jack stand-in** from step 2, so the whole cast shares one style.", ""]
for c in J.characters:
    if c.key != "hero":
        out.append(block(c.name[0].upper() + c.name[1:], f"bible_jack_{c.key}", ["the **Jack stand-in** picture"],
                         "Matches the stand-in's style? One character, full body, no text?"))
out += ["## 4. Scenes", ""]
for n, look in ((1, "Mother and the cow visible, the lower part calm enough for words, no text anywhere."),
                (4, "**Exactly five beans**, one each of red, blue, gold, purple and green. This page failed most often in development."),
                (5, "Dusk palette (darker than pages 1-4), beans in the air, Mother at the window.")):
    out.append(block(f"Jack page {n}: \u201c{J.page(n).text.replace('{name}', 'Jack').replace('{their}', 'his')}\u201d", f"scene_jack_{n}", names(J, J.page(n)), look))
out.append(block("Red page 1", "scene_red_1", names(R, R.page(1)), "Same style as the Jack scenes? The child twirling in the red cape."))
out += ["## 5. Swap your child in", "",
block("Jack page 1 with your child", "place_jack_1",
      ["the **Jack page 1** scene from step 4", "your child as **Jack's hero** (step 1)", "the **photo of the child**"],
      "Your child exactly once, in the stand-in's place and pose, and **nothing else changed**."),
block("A redraw: what a second try looks like", "place_jack_4_retry",
      ["the **Jack page 4** scene", "your child as **Jack's hero**", "the **photo of the child**"],
      "When a check fails, its problems are added to the prompt (the \"last attempt had these problems\" line)."),
"## 6. The checker", "",
"This decides whether a page is redrawn (up to 3 tries) and where the words may go: no text may overlap a box it returns.",
"In AI Studio, turn on **Structured output** (JSON) in the run settings.", "",
block("Checking Jack page 4", "check_jack_4", ["the **finished page 4** (step 5 version, or the step 4 scene)", "your child as **Jack's hero**"],
      "Does it find every face? Is the bean count right? Draw the boxes (0-1000 scale, [top, left, bottom, right]) on the picture "
      "if you want to see where words are allowed.", model="Gemini 3.1 Flash-Lite (`gemini-3.1-flash-lite`)"),
"## 7. The name and About Me check", "",
"Text only, no pictures. Fill in the four values and run it. Try a real name, an unusual real name, a joke name and an insult.", "",
"- **Model:** Gemini 3.1 Flash-Lite (`gemini-3.1-flash-lite`), structured output (JSON) on", "",
"```text", d["name_check"]["prompt"].replace("{name!r}", "'Maya'").replace("{age!r}", "'6'").replace("{favorites!r}", "'dinosaurs'").replace("{about!r}", "'Loves climbing trees.'"), "```", ""]
with open(Path(__file__).with_name("playground.md"), "w", encoding="utf-8", newline="\n") as f:
    f.write("\n".join(out))
print("wrote prompts/playground.md")
