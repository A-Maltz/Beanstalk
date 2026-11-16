# Prompts to try by hand

These are the exact prompts the app sends, copied out of `imagegen.py` (regenerate this file with
`python prompts/export.py` after changing a prompt). Try them in a playground, change the wording until
the picture is right, then move the change back into the code.

## Where to run them

**Google AI Studio** (aistudio.google.com) runs the same models the app uses:

1. Open **Create prompt** (the chat playground).
2. In the model picker on the right, choose the model named in each prompt below.
3. For pictures, set the **aspect ratio** in the run settings to the one listed.
4. Attach images with the **+** button, in the order listed ("image 1" in a prompt means the first attachment).
5. Paste the prompt and run it. Keep each test in its own new chat, so earlier pictures don't leak in.

AI Studio says on screen whether a model runs free in the playground or needs your paid key. If it needs the
key, each picture costs the same as in the app (about 3.4 cents), so test one page at a time.

**OpenAI Playground** (the course's suggestion) works for the wording too: paste the same prompt into its
image tool. It's a different model, so treat it as a check on the words, not on the final look.

## Suggested order

Each step uses pictures from the steps before it. Save every picture you like.

1. **Your child as the hero**: needs a photo. This is the most important test: is it recognizably them?
2. **The stand-in hero**: the generic child the pre-drawn scenes are drawn with.
3. **The rest of the cast**: each one gets the stand-in attached, so the style matches.
4. **Scenes**: pages 1, 4 and 5 of Jack (the storyboard pages from the first homework), and Red page 1.
5. **Swap your child in**: the edit every book does, page by page.
6. **The checker**: what decides whether a page is redrawn and where the words may go.

## 1. Your child as the hero

### Jack's hero from a photo

- **Model:** Nano Banana 2 Lite (`gemini-3.1-flash-lite-image`)
- **Aspect ratio:** 3:4
- **Attach, in this order:** 1. a clear, front-facing **photo of the child**
- **Check:** Would family recognize the face? Same hair and skin tone? Full body, plain gray background, no text?

```text
Create a character reference image of the child in this photo as the hero of a Jack and the Beanstalk picture book.
Art style: Modern 3D animated feature: rounded forms, large expressive eyes, soft rim light. Soft global illumination, rich but soft colors, detailed painterly backgrounds.
Identity: Keep the child's real facial identity so family would instantly recognize them: the same face shape and jawline, eye shape, spacing and color, eyebrow shape, nose shape and width, lip shape, ears, hairline, exact hairstyle and hair color, skin tone, and any glasses, freckles or moles. Stylize the rendering, not the features: do not swap in a generic cartoon face, and do not beautify, slim, or change their age.
Clothes: a rust-red linen tunic, brown trousers, a rope belt and worn leather boots.
Pose: full body from head to feet, standing, facing the viewer, arms relaxed, a friendly natural smile, evenly front-lit, on a plain light-gray background. Use natural, true-to-life body proportions for their age, with a normal-sized head in proportion to the body. Render the face crisply, in high detail.
Do not draw any text, letters, words, numbers, captions, signs, logos, speech bubbles or watermarks anywhere in the image.
```

### Red Riding Hood's hero from a photo

- **Model:** Nano Banana 2 Lite (`gemini-3.1-flash-lite-image`)
- **Aspect ratio:** 3:4
- **Attach, in this order:** 1. the same **photo of the child**
- **Check:** Same child as the Jack version, now in the red cape?

```text
Create a character reference image of the child in this photo as the hero of a Little Red Riding Hood picture book.
Art style: Modern 3D animated feature: rounded forms, large expressive eyes, soft rim light. Soft global illumination, rich but soft colors, detailed painterly backgrounds.
Identity: Keep the child's real facial identity so family would instantly recognize them: the same face shape and jawline, eye shape, spacing and color, eyebrow shape, nose shape and width, lip shape, ears, hairline, exact hairstyle and hair color, skin tone, and any glasses, freckles or moles. Stylize the rendering, not the features: do not swap in a generic cartoon face, and do not beautify, slim, or change their age.
Clothes: a bright red hooded cape over a simple cream dress-tunic, brown boots.
Pose: full body from head to feet, standing, facing the viewer, arms relaxed, a friendly natural smile, evenly front-lit, on a plain light-gray background. Use natural, true-to-life body proportions for their age, with a normal-sized head in proportion to the body. Render the face crisply, in high detail.
Do not draw any text, letters, words, numbers, captions, signs, logos, speech bubbles or watermarks anywhere in the image.
```

## 2. The stand-in heroes

### Jack stand-in

- **Model:** Nano Banana 2 Lite (`gemini-3.1-flash-lite-image`)
- **Aspect ratio:** 3:4
- **Attach, in this order:** nothing
- **Check:** One child, full body, plain gray, the costume as described.

```text
Character design sheet for a Jack and the Beanstalk picture book: a friendly 7-year-old child with short tousled brown hair, wearing a rust-red linen tunic, brown trousers, a rope belt and worn leather boots.
Art style: Modern 3D animated feature: rounded forms, large expressive eyes, soft rim light. Soft global illumination, rich but soft colors, detailed painterly backgrounds.
Pose: full body from head to feet, standing, three-quarter view, friendly, evenly lit, on a plain light-gray background. One character only. Use natural, true-to-life body proportions for their age, with a normal-sized head in proportion to the body.
Do not draw any text, letters, words, numbers, captions, signs, logos, speech bubbles or watermarks anywhere in the image.
```

### Red stand-in

- **Model:** Nano Banana 2 Lite (`gemini-3.1-flash-lite-image`)
- **Aspect ratio:** 3:4
- **Attach, in this order:** nothing
- **Check:** Same as above, red cape with the hood down.

```text
Character design sheet for a Little Red Riding Hood picture book: a friendly 7-year-old child with short brown hair, wearing a bright red hooded cape (hood down) over a cream tunic and brown boots.
Art style: Modern 3D animated feature: rounded forms, large expressive eyes, soft rim light. Soft global illumination, rich but soft colors, detailed painterly backgrounds.
Pose: full body from head to feet, standing, three-quarter view, friendly, evenly lit, on a plain light-gray background. One character only. Use natural, true-to-life body proportions for their age, with a normal-sized head in proportion to the body.
Do not draw any text, letters, words, numbers, captions, signs, logos, speech bubbles or watermarks anywhere in the image.
```

## 3. The rest of the Jack cast

Every one of these attaches the **Jack stand-in** from step 2, so the whole cast shares one style.

### Mother

- **Model:** Nano Banana 2 Lite (`gemini-3.1-flash-lite-image`)
- **Aspect ratio:** 3:4
- **Attach, in this order:** 1. the **Jack stand-in** picture
- **Check:** Matches the stand-in's style? One character, full body, no text?

```text
Character design sheet for a Jack and the Beanstalk picture book: a kind, tired-looking woman in her thirties, hair in a loose bun, wearing a patched sage-green dress and a cream apron.
Art style: Modern 3D animated feature: rounded forms, large expressive eyes, soft rim light. Soft global illumination, rich but soft colors, detailed painterly backgrounds.
Pose: full body from head to feet, standing, three-quarter view, friendly, evenly lit, on a plain light-gray background. One character only. Use natural, true-to-life body proportions for their age, with a normal-sized head in proportion to the body.
Do not draw any text, letters, words, numbers, captions, signs, logos, speech bubbles or watermarks anywhere in the image.
Match the art style of the attached picture exactly.
```

### Milky-White

- **Model:** Nano Banana 2 Lite (`gemini-3.1-flash-lite-image`)
- **Aspect ratio:** 3:4
- **Attach, in this order:** 1. the **Jack stand-in** picture
- **Check:** Matches the stand-in's style? One character, full body, no text?

```text
Character design sheet for a Jack and the Beanstalk picture book: a thin, gentle white dairy cow with one brown patch over her left eye and a frayed rope halter.
Art style: Modern 3D animated feature: rounded forms, large expressive eyes, soft rim light. Soft global illumination, rich but soft colors, detailed painterly backgrounds.
Pose: full body from head to feet, standing, three-quarter view, friendly, evenly lit, on a plain light-gray background. One character only. Use natural, true-to-life body proportions for their age, with a normal-sized head in proportion to the body.
Do not draw any text, letters, words, numbers, captions, signs, logos, speech bubbles or watermarks anywhere in the image.
Match the art style of the attached picture exactly.
```

### The old man

- **Model:** Nano Banana 2 Lite (`gemini-3.1-flash-lite-image`)
- **Aspect ratio:** 3:4
- **Attach, in this order:** 1. the **Jack stand-in** picture
- **Check:** Matches the stand-in's style? One character, full body, no text?

```text
Character design sheet for a Jack and the Beanstalk picture book: a small, twinkly-eyed old man with a long white beard, a battered brown hat and a patched purple cloak.
Art style: Modern 3D animated feature: rounded forms, large expressive eyes, soft rim light. Soft global illumination, rich but soft colors, detailed painterly backgrounds.
Pose: full body from head to feet, standing, three-quarter view, friendly, evenly lit, on a plain light-gray background. One character only. Use natural, true-to-life body proportions for their age, with a normal-sized head in proportion to the body.
Do not draw any text, letters, words, numbers, captions, signs, logos, speech bubbles or watermarks anywhere in the image.
Match the art style of the attached picture exactly.
```

### The giant

- **Model:** Nano Banana 2 Lite (`gemini-3.1-flash-lite-image`)
- **Aspect ratio:** 3:4
- **Attach, in this order:** 1. the **Jack stand-in** picture
- **Check:** Matches the stand-in's style? One character, full body, no text?

```text
Character design sheet for a Jack and the Beanstalk picture book: an enormous, lumbering giant with a bushy red beard, a big round nose, a leather vest and huge boots; grumpy and silly rather than frightening.
Art style: Modern 3D animated feature: rounded forms, large expressive eyes, soft rim light. Soft global illumination, rich but soft colors, detailed painterly backgrounds.
Pose: full body from head to feet, standing, three-quarter view, friendly, evenly lit, on a plain light-gray background. One character only. Use natural, true-to-life body proportions for their age, with a normal-sized head in proportion to the body.
Do not draw any text, letters, words, numbers, captions, signs, logos, speech bubbles or watermarks anywhere in the image.
Match the art style of the attached picture exactly.
```

### The giant's wife

- **Model:** Nano Banana 2 Lite (`gemini-3.1-flash-lite-image`)
- **Aspect ratio:** 3:4
- **Attach, in this order:** 1. the **Jack stand-in** picture
- **Check:** Matches the stand-in's style? One character, full body, no text?

```text
Character design sheet for a Jack and the Beanstalk picture book: a very tall, kind-faced giantess with grey hair in a bun, a blue dress and a white apron.
Art style: Modern 3D animated feature: rounded forms, large expressive eyes, soft rim light. Soft global illumination, rich but soft colors, detailed painterly backgrounds.
Pose: full body from head to feet, standing, three-quarter view, friendly, evenly lit, on a plain light-gray background. One character only. Use natural, true-to-life body proportions for their age, with a normal-sized head in proportion to the body.
Do not draw any text, letters, words, numbers, captions, signs, logos, speech bubbles or watermarks anywhere in the image.
Match the art style of the attached picture exactly.
```

### The hen

- **Model:** Nano Banana 2 Lite (`gemini-3.1-flash-lite-image`)
- **Aspect ratio:** 3:4
- **Attach, in this order:** 1. the **Jack stand-in** picture
- **Check:** Matches the stand-in's style? One character, full body, no text?

```text
Character design sheet for a Jack and the Beanstalk picture book: a plump, glossy brown hen with a red comb.
Art style: Modern 3D animated feature: rounded forms, large expressive eyes, soft rim light. Soft global illumination, rich but soft colors, detailed painterly backgrounds.
Pose: full body from head to feet, standing, three-quarter view, friendly, evenly lit, on a plain light-gray background. One character only. Use natural, true-to-life body proportions for their age, with a normal-sized head in proportion to the body.
Do not draw any text, letters, words, numbers, captions, signs, logos, speech bubbles or watermarks anywhere in the image.
Match the art style of the attached picture exactly.
```

### The golden harp

- **Model:** Nano Banana 2 Lite (`gemini-3.1-flash-lite-image`)
- **Aspect ratio:** 3:4
- **Attach, in this order:** 1. the **Jack stand-in** picture
- **Check:** Matches the stand-in's style? One character, full body, no text?

```text
Character design sheet for a Jack and the Beanstalk picture book: a small golden harp carved with a woman's smiling face at the top.
Art style: Modern 3D animated feature: rounded forms, large expressive eyes, soft rim light. Soft global illumination, rich but soft colors, detailed painterly backgrounds.
Pose: full body from head to feet, standing, three-quarter view, friendly, evenly lit, on a plain light-gray background. One character only. Use natural, true-to-life body proportions for their age, with a normal-sized head in proportion to the body.
Do not draw any text, letters, words, numbers, captions, signs, logos, speech bubbles or watermarks anywhere in the image.
Match the art style of the attached picture exactly.
```

## 4. Scenes

### Jack page 1: “Long ago, Jack and his mother had nothing left to sell but Milky-White.”

- **Model:** Nano Banana 2 Lite (`gemini-3.1-flash-lite-image`)
- **Aspect ratio:** 4:3
- **Attach, in this order:** 1. your **stand-in hero** picture (step 2); 2. the **Mother** picture (step 3); 3. the **Milky-White** picture (step 3)
- **Check:** Mother and the cow visible, the lower part calm enough for words, no text anywhere.

```text
Illustration for page 1 of a children's picture book of Jack and the Beanstalk.
Art style: Modern 3D animated feature: rounded forms, large expressive eyes, soft rim light. Soft global illumination, rich but soft colors, detailed painterly backgrounds.
Scene: A small, worn thatched cottage at the edge of a field. The hero and Mother stand by the door; Milky-White the cow stands by the fence.
The hero (the child in image 1, wearing a rust-red linen tunic, brown trousers, a rope belt and worn leather boots): standing beside Mother, looking up at her, a little worried. The hero appears exactly once.
Other characters (draw each exactly as in their image, once):
- Mother: a kind, tired-looking woman in her thirties, hair in a loose bun, wearing a patched sage-green dress and a cream apron
- Milky-White: a thin, gentle white dairy cow with one brown patch over her left eye and a frayed rope halter
Image 1 shows the hero (stand-in).
Image 2 shows Mother.
Image 3 shows Milky-White.
Light and palette: Soft grey morning light, muted greens and browns.
Composition: Keep the characters' faces out of the bottom third; let it be a calm, softly detailed part of the same scene (ground, floor or grass) that continues naturally into the rest. Make sure these are clearly visible: the hero's face, Mother's face, the cow.
Fill the entire wide 4:3 landscape frame edge to edge with one continuous scene: no borders, frames, white or gray margins, letterboxing or split panels, and no flat empty band of color or separate strip at the top or bottom (the words are placed later, over calm parts of the scene itself).
Use natural, true-to-life body proportions for their age, with a normal-sized head in proportion to the body.
Do not draw any text, letters, words, numbers, captions, signs, logos, speech bubbles or watermarks anywhere in the image.
```

### Jack page 4: “"Five magic beans," said the old man. "For one cow."”

- **Model:** Nano Banana 2 Lite (`gemini-3.1-flash-lite-image`)
- **Aspect ratio:** 16:9
- **Attach, in this order:** 1. your **stand-in hero** picture (step 2); 2. the **old man** picture (step 3)
- **Check:** **Exactly five beans**, one each of red, blue, gold, purple and green. This page failed most often in development.

```text
Illustration for page 4 of a children's picture book of Jack and the Beanstalk.
Art style: Modern 3D animated feature: rounded forms, large expressive eyes, soft rim light. Soft global illumination, rich but soft colors, detailed painterly backgrounds.
Scene: Close view on the road. The old man holds out his open palm with exactly five beans and no others: one red, one blue, one gold, one purple and one green, shiny and clearly separate. The hero leans in to look.
The hero (the child in image 1, wearing a rust-red linen tunic, brown trousers, a rope belt and worn leather boots): leaning in, eyes wide at the beans. The hero appears exactly once.
Other characters (draw each exactly as in their image, once):
- the old man: a small, twinkly-eyed old man with a long white beard, a battered brown hat and a patched purple cloak
Image 1 shows the hero (stand-in).
Image 2 shows the old man.
Light and palette: Bright sun, sparkle on the beans.
Composition: Fill the whole frame with the scene; the story text goes on a separate panel. Make sure these are clearly visible: the five beans, the old man's hand.
Fill the entire wide 16:9 panoramic frame edge to edge with one continuous scene: no borders, frames, white or gray margins, letterboxing or split panels, and no flat empty band of color or separate strip at the top or bottom (the words are placed later, over calm parts of the scene itself).
Use natural, true-to-life body proportions for their age, with a normal-sized head in proportion to the body.
Do not draw any text, letters, words, numbers, captions, signs, logos, speech bubbles or watermarks anywhere in the image.
```

### Jack page 5: “Jack ran home with the beans. "Beans!" Mother cried. And out the window they went.”

- **Model:** Nano Banana 2 Lite (`gemini-3.1-flash-lite-image`)
- **Aspect ratio:** 4:3
- **Attach, in this order:** 1. your **stand-in hero** picture (step 2); 2. the **Mother** picture (step 3)
- **Check:** Dusk palette (darker than pages 1-4), beans in the air, Mother at the window.

```text
Illustration for page 5 of a children's picture book of Jack and the Beanstalk.
Art style: Modern 3D animated feature: rounded forms, large expressive eyes, soft rim light. Soft global illumination, rich but soft colors, detailed painterly backgrounds.
Scene: Outside the cottage at dusk. Mother, angry, throws exactly five beans and no others: one red, one blue, one gold, one purple and one green out of the window; they arc through the air into the garden. The hero stands below, sheepish.
The hero (the child in image 1, wearing a rust-red linen tunic, brown trousers, a rope belt and worn leather boots): standing in the garden looking up, sheepish. The hero appears exactly once.
Other characters (draw each exactly as in their image, once):
- Mother: a kind, tired-looking woman in her thirties, hair in a loose bun, wearing a patched sage-green dress and a cream apron
Image 1 shows the hero (stand-in).
Image 2 shows Mother.
Light and palette: Dusk: deep blue-violet sky, warm orange window glow.
Composition: Keep the characters' faces out of the bottom third; let it be a calm, softly detailed part of the same scene (ground, floor or grass) that continues naturally into the rest. Make sure these are clearly visible: the beans in the air, Mother at the window.
Fill the entire wide 4:3 landscape frame edge to edge with one continuous scene: no borders, frames, white or gray margins, letterboxing or split panels, and no flat empty band of color or separate strip at the top or bottom (the words are placed later, over calm parts of the scene itself).
Use natural, true-to-life body proportions for their age, with a normal-sized head in proportion to the body.
Do not draw any text, letters, words, numbers, captions, signs, logos, speech bubbles or watermarks anywhere in the image.
```

### Red page 1

- **Model:** Nano Banana 2 Lite (`gemini-3.1-flash-lite-image`)
- **Aspect ratio:** 4:3
- **Attach, in this order:** 1. your **stand-in hero** picture (step 2)
- **Check:** Same style as the Jack scenes? The child twirling in the red cape.

```text
Illustration for page 1 of a children's picture book of Little Red Riding Hood.
Art style: Modern 3D animated feature: rounded forms, large expressive eyes, soft rim light. Soft global illumination, rich but soft colors, detailed painterly backgrounds.
Scene: A cozy village cottage at the edge of a forest, flowers by the door. The hero twirls in the red cape on the path.
The hero (the child in image 1, wearing a bright red hooded cape over a simple cream dress-tunic, brown boots): twirling happily in the red cape. The hero appears exactly once.
Image 1 shows the hero (stand-in).
Light and palette: Bright spring morning.
Composition: Keep the characters' faces out of the bottom third; let it be a calm, softly detailed part of the same scene (ground, floor or grass) that continues naturally into the rest. Make sure these are clearly visible: the hero's face, the red cape.
Fill the entire wide 4:3 landscape frame edge to edge with one continuous scene: no borders, frames, white or gray margins, letterboxing or split panels, and no flat empty band of color or separate strip at the top or bottom (the words are placed later, over calm parts of the scene itself).
Use natural, true-to-life body proportions for their age, with a normal-sized head in proportion to the body.
Do not draw any text, letters, words, numbers, captions, signs, logos, speech bubbles or watermarks anywhere in the image.
```

## 5. Swap your child in

### Jack page 1 with your child

- **Model:** Nano Banana 2 Lite (`gemini-3.1-flash-lite-image`)
- **Aspect ratio:** 4:3
- **Attach, in this order:** 1. the **Jack page 1** scene from step 4; 2. your child as **Jack's hero** (step 1); 3. the **photo of the child**
- **Check:** Your child exactly once, in the stand-in's place and pose, and **nothing else changed**.

```text
Image 1 is a finished page from a children's picture book. The child in it, wearing a rust-red linen tunic, brown trousers, a rope belt and worn leather boots, is only a placeholder (a friendly 7-year-old child with short tousled brown hair, wearing a rust-red linen tunic, brown trousers, a rope belt and worn leather boots). Replace that child completely with the child in image 2, the character reference. Image 3 is a real photo of that same child: use it for the face.
The placeholder's face, hair and features must not remain.
Keep the pose, position, size in the frame, action and expression (standing beside Mother, looking up at her, a little worried), and keep the costume.
Change nothing else: every other character, the background, composition, camera, lighting and colors stay exactly as they are. The hero appears exactly once.
Keep the child's real facial identity so family would instantly recognize them: the same face shape and jawline, eye shape, spacing and color, eyebrow shape, nose shape and width, lip shape, ears, hairline, exact hairstyle and hair color, skin tone, and any glasses, freckles or moles. Stylize the rendering, not the features: do not swap in a generic cartoon face, and do not beautify, slim, or change their age. Use natural, true-to-life body proportions for their age, with a normal-sized head in proportion to the body.
Art style: Modern 3D animated feature: rounded forms, large expressive eyes, soft rim light. Soft global illumination, rich but soft colors, detailed painterly backgrounds.
Fill the entire wide 4:3 landscape frame edge to edge with one continuous scene: no borders, frames, white or gray margins, letterboxing or split panels, and no flat empty band of color or separate strip at the top or bottom (the words are placed later, over calm parts of the scene itself).
Do not draw any text, letters, words, numbers, captions, signs, logos, speech bubbles or watermarks anywhere in the image.
```

### A redraw: what a second try looks like

- **Model:** Nano Banana 2 Lite (`gemini-3.1-flash-lite-image`)
- **Aspect ratio:** 16:9
- **Attach, in this order:** 1. the **Jack page 4** scene; 2. your child as **Jack's hero**; 3. the **photo of the child**
- **Check:** When a check fails, its problems are added to the prompt (the "last attempt had these problems" line).

```text
Image 1 is a finished page from a children's picture book. The child in it, wearing a rust-red linen tunic, brown trousers, a rope belt and worn leather boots, is only a placeholder (a friendly 7-year-old child with short tousled brown hair, wearing a rust-red linen tunic, brown trousers, a rope belt and worn leather boots). Replace that child completely with the child in image 2, the character reference. Image 3 is a real photo of that same child: use it for the face.
The placeholder's face, hair and features must not remain.
Keep the pose, position, size in the frame, action and expression (leaning in, eyes wide at the beans), and keep the costume.
Change nothing else: every other character, the background, composition, camera, lighting and colors stay exactly as they are. The hero appears exactly once.
Keep the child's real facial identity so family would instantly recognize them: the same face shape and jawline, eye shape, spacing and color, eyebrow shape, nose shape and width, lip shape, ears, hairline, exact hairstyle and hair color, skin tone, and any glasses, freckles or moles. Stylize the rendering, not the features: do not swap in a generic cartoon face, and do not beautify, slim, or change their age. Use natural, true-to-life body proportions for their age, with a normal-sized head in proportion to the body.
Art style: Modern 3D animated feature: rounded forms, large expressive eyes, soft rim light. Soft global illumination, rich but soft colors, detailed painterly backgrounds.
The last attempt had these problems; avoid them: it shows 4 beans, the story says 5
Fill the entire wide 16:9 panoramic frame edge to edge with one continuous scene: no borders, frames, white or gray margins, letterboxing or split panels, and no flat empty band of color or separate strip at the top or bottom (the words are placed later, over calm parts of the scene itself).
Do not draw any text, letters, words, numbers, captions, signs, logos, speech bubbles or watermarks anywhere in the image.
```

## 6. The checker

This decides whether a page is redrawn (up to 3 tries) and where the words may go: no text may overlap a box it returns.
In AI Studio, turn on **Structured output** (JSON) in the run settings.

### Checking Jack page 4

- **Model:** Gemini 3.1 Flash-Lite (`gemini-3.1-flash-lite`)
- **Attach, in this order:** 1. the **finished page 4** (step 5 version, or the step 4 scene); 2. your child as **Jack's hero**
- **Check:** Does it find every face? Is the bean count right? Draw the boxes (0-1000 scale, [top, left, bottom, right]) on the picture if you want to see where words are allowed.

```text
You are checking an illustration for a children's picture book. Return JSON:
- "faces": every face or head of a person or animal, including small ones and heads seen from behind.
- "focus": for each of these, a box around it if it is visible:
  - the five beans
  - the old man's hand
- "hero": a box around every child wearing a rust-red linen tunic, brown trousers, a rope belt and worn leather boots.
- "match": compare that child with the child in the second image, judged strictly, each "same" or "different": {"hair_color", "hair_style", "skin_tone", "apparent_age", "face_shape"}. Ignore the change of art style. null if there is no such child.
- "lettering": any written letters, words, numbers or signs drawn in the picture.
- "count": how many beans are visible (count each one separately).
- "defects": short descriptions of clearly visible mistakes only: extra or missing limbs or fingers, a malformed or melted face, the same character drawn twice, a character cut in half. [] if none.
Each box is {"box_2d": [ymin, xmin, ymax, xmax]} on a 0-1000 scale. Use [] when there are none.
```

## 7. The name and About Me check

Text only, no pictures. Fill in the four values and run it. Try a real name, an unusual real name, a joke name and an insult.

- **Model:** Gemini 3.1 Flash-Lite (`gemini-3.1-flash-lite`), structured output (JSON) on

```text
You check what a parent typed for a personalized children's picture book before it is printed.

Name: 'Maya'
Age: '6'
Favorite things: 'dinosaurs'
All about me: 'Loves climbing trees.'

Answer in JSON:
- "name_ok": true if the name could plausibly be a real child's first name or nickname from any culture (uncommon, made-up-sounding and non-English names are fine). false if it is an insult, a slur, an epithet, a rude or bathroom joke, a sexual or violent word, a brand or celebrity used as a joke, or plainly not a name ("Dumb Kid", "Poopy McFart", "Your Mom").
- "name_reason": if false, a short reason a parent would understand.
- "details_ok": true if every other field is fine to print in a book for young children. false for profanity, insults about anyone, sexual content, violence or threats, hate, drugs, or personal data that shouldn't be printed (a home address, phone number, school name with class, or password).
- "details_reason": if false, which field and why, briefly.
Empty fields are fine: everything except the name is optional. Be fair: ordinary kid things ("loves zombies", "scared of the dark", "hates broccoli") are fine.
```
